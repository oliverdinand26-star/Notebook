"""Tests ohne Tongeraete, Sprachmodell und Claude-Anmeldung: ``python -m pytest tests``."""

import asyncio
import io
import json
import sys
import time
import zipfile

import pytest
from aiohttp.test_utils import TestClient, TestServer, unused_port

from interview_copilot.assistant import Assistant, build_content, map_schema
from interview_copilot.audio import ME, OTHER
from interview_copilot.claude_code import AssistantError, ClaudeCode, find_claude
from interview_copilot.config import PACKAGE_DIR, Study, load_study
from interview_copilot.demo import CannedAssistant
from interview_copilot.guide import read_guide
from interview_copilot.server import Copilot, build_app
from interview_copilot.session import Line

STUDY = Study(thema="Test", pflichtinfos=["Was macht der Agent?"], etiketten=["liest"])
DEMO = json.loads((PACKAGE_DIR / "demo.json").read_text(encoding="utf-8"))


def lines(count):
    return [Line(n, "00:01", OTHER, f"Aussage {n}") for n in range(1, count + 1)]


# --- Leitfaden und Studienprofil ---

def docx(*paragraphs):
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", f"<w:document {ns}><w:body>{body}</w:body></w:document>")
    return buffer.getvalue()


def test_guide_reads_word_and_text():
    assert read_guide("L.docx", docx("Einstieg", "", "Wie läuft es ab?")) == "Einstieg\nWie läuft es ab?"
    assert read_guide("l.md", "\ufeff# Teil 1\n\n- Frage".encode()) == "# Teil 1\n- Frage"


@pytest.mark.parametrize("name, raw", [("x.pdf", b"%PDF"), ("x.docx", b"kein zip"), ("x.txt", b"  \n")])
def test_guide_rejects_unreadable_files(name, raw):
    with pytest.raises(ValueError):
        read_guide(name, raw)


def test_study_template_is_copied_and_typos_are_reported(tmp_path):
    assert load_study(tmp_path).akteure == ["Mensch", "KI-Agent", "System"]
    (tmp_path / "studie.toml").write_text('\ufeffthema = "A"\nforschungfragen = []', encoding="utf-8")
    with pytest.raises(ValueError, match="forschungfragen"):
        load_study(tmp_path)


# --- Prompt ---

def test_finished_blocks_never_change_so_the_cache_holds():
    def cached_part(content):
        end = next(i for i, block in enumerate(content) if "cache_control" in block)
        return [block["text"] for block in content[: end + 1]]

    early = cached_part(build_content(lines(24), {}, None, "Aufgabe"))
    later = cached_part(build_content(lines(37), {OTHER: "und dann"}, {"faelle": []}, "andere Aufgabe"))
    assert len(early) == 2 and later[:2] == early and len(later) == 3


def test_running_sentence_and_case_map_reach_the_prompt():
    last = build_content(lines(3), {OTHER: "und dann", ME: ""}, {"faelle": ["f1"]}, "Aufgabe")[-1]["text"]
    assert "[läuft noch] Gegenüber: und dann" in last and "[läuft noch] Ich" not in last and "f1" in last


# --- Claude-Anbindung gegen ein nachgebautes Claude Code ---

FAKE = """
import json, os, pathlib, sys
here = pathlib.Path(__file__).parent
seen = {"args": sys.argv[1:], "env": dict(os.environ), "cwd": os.getcwd()}
if sys.argv[1:] != ["auth", "status"]:
    seen["message"] = json.loads(sys.stdin.buffer.readline())
    seen["system"] = pathlib.Path(sys.argv[sys.argv.index("--system-prompt-file") + 1]).read_text("utf-8")
with (here / "aufrufe.jsonl").open("a") as log:
    log.write(json.dumps(seen) + "\\n")
print((here / "ausgabe.txt").read_text("utf-8"), flush=True)
"""
INIT = {"type": "system", "subtype": "init", "apiKeySource": "none"}
FRAGEN = [{"frage": f"Wie läuft Schritt {n} ab?", "art": "Verständnis", "grund": "unklar"} for n in (1, 2, 3)]
FERTIG = {"type": "result", "is_error": False, "structured_output": {"fragen": FRAGEN}}


def limits(used=0.1, **more):
    window = {"utilization": used, "resetsAt": time.time() + 600}
    return {"type": "rate_limit_event", "rate_limit_info": {
        "status": "allowed", "rateLimitType": "five_hour", "overageStatus": "rejected", "isUsingOverage": False,
        "resetsAt": time.time() + 600, "unifiedWindows": {"five_hour": window}, **more}}


class Fake:
    """Ein Programm, das sich wie ``claude`` verhaelt und mitschreibt, womit es aufgerufen wurde."""

    def __init__(self, folder):
        self.folder = folder
        (folder / "claude.py").write_text(FAKE, encoding="utf-8")
        self.claude = ClaudeCode([sys.executable, str(folder / "claude.py")], folder / "leer")
        self.notices = []
        self.claude.on_notice = self.notices.append

    def says(self, *events):
        text = "\n".join(e if isinstance(e, str) else json.dumps(e) for e in events)
        (self.folder / "ausgabe.txt").write_text(text, encoding="utf-8")

    def ask(self):
        return asyncio.run(Assistant(self.claude, STUDY, "Leitfadentext").questions(lines(12), {}, None))

    @property
    def calls(self):
        log = self.folder / "aufrufe.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


@pytest.fixture
def fake(tmp_path):
    return Fake(tmp_path)


def test_questions_arrive_with_all_the_context_sent(fake):
    fake.says(INIT, limits(), FERTIG)
    assert fake.ask() == FRAGEN[:2]
    call = fake.calls[0]
    assert "Leitfadentext" in call["system"] and "Aussage 12" in json.dumps(call["message"], ensure_ascii=False)
    assert call["args"][call["args"].index("--model") + 1] == "opus"
    assert call["args"][call["args"].index("--tools") + 1] == "" and "--no-session-persistence" in call["args"]
    assert fake.notices == [None]


def test_api_keys_never_reach_claude_code(fake, monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK"):
        monkeypatch.setenv(name, "geheim")
    fake.says(INIT, limits(), FERTIG)
    fake.ask()
    assert "geheim" not in fake.calls[0]["env"].values()


@pytest.mark.parametrize("events", [
    [{**INIT, "apiKeySource": "/login managed key"}, limits(), FERTIG],
    [INIT, FERTIG],  # kein Abo-Limit genannt, also vermutlich kein Abo
])
def test_anything_but_the_subscription_is_refused_for_good(fake, events):
    fake.says(*events)
    with pytest.raises(AssistantError, match="nicht über dein Abo"):
        fake.ask()
    fake.says(INIT, limits(), FERTIG)
    with pytest.raises(AssistantError, match="nicht über dein Abo"):
        fake.ask()
    assert len(fake.calls) == 1


@pytest.mark.parametrize("limit", [limits(0.96, overageStatus="allowed"), limits(1.0, isUsingOverage=True)])
def test_pauses_before_extra_usage_is_billed(fake, limit):
    fake.says(INIT, limit, FERTIG)
    assert fake.ask() == FRAGEN[:2]
    assert "pausiert bis" in fake.notices[-1]
    with pytest.raises(AssistantError, match="Zusatzkosten"):
        fake.ask()
    assert len(fake.calls) == 1


def test_without_extra_usage_the_limit_may_be_used_up(fake):
    fake.says(INIT, limits(0.97), FERTIG)
    assert fake.ask() == fake.ask() == FRAGEN[:2]
    assert "97%" in fake.notices[-1]


@pytest.mark.parametrize("events, message", [
    ([INIT, limits(status="rejected"), {"type": "result", "is_error": True, "result": "limit"}], "Abo-Limit ist erreicht"),
    ([INIT, {"type": "result", "is_error": True, "result": "Overloaded"}], "Overloaded"),
    ([INIT, limits(), {"type": "result", "is_error": False}], "unvollständig"),
    (["error: unknown option '--safe-mode'"], "claude update"),
    (["Absturz"], "abgebrochen. Absturz"),
])
def test_failures_become_readable_messages(fake, events, message):
    fake.says(*events)
    with pytest.raises(AssistantError, match=message):
        fake.ask()


@pytest.mark.parametrize("status, message", [
    ({"loggedIn": False}, "nicht angemeldet"),
    ({"loggedIn": True, "apiProvider": "firstParty", "apiKeySource": "/login managed key"}, "nicht über dein Abo"),
    ({"loggedIn": True, "apiProvider": "bedrock"}, "nicht über dein Abo"),
    ({"loggedIn": True, "apiProvider": "firstParty"}, None),
])
def test_sign_in_is_checked_before_the_interview(fake, status, message):
    fake.says(json.dumps(status))
    if message:
        with pytest.raises(AssistantError, match=message):
            asyncio.run(fake.claude.check())
    else:
        asyncio.run(fake.claude.check())


def test_missing_program_is_reported(tmp_path):
    with pytest.raises(AssistantError, match="nicht starten"):
        asyncio.run(ClaudeCode([str(tmp_path / "fehlt")], tmp_path / "leer").check())


def test_program_behind_the_npm_script_is_found(tmp_path, monkeypatch):
    program = tmp_path / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
    program.parent.mkdir(parents=True)
    program.touch()
    monkeypatch.setattr("shutil.which", lambda _name: str(tmp_path / "claude.CMD"))
    assert find_claude() == str(program)


def test_every_schema_object_is_closed():
    def check(node):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False and node["required"] == list(node["properties"])
        for child in [*node.get("properties", {}).values(), *([node["items"]] if "items" in node else [])]:
            check(child)

    check(map_schema(STUDY))
    case = map_schema(STUDY)["properties"]["faelle"]["items"]
    assert list(case["properties"])[-1] == "schritte"


# --- Server ---

def with_server(tmp_path, use, assistant=None):
    async def run():
        port = unused_port()
        demo = {**DEMO, "zeilen": DEMO["zeilen"][:1]}
        copilot = Copilot(tmp_path, lambda _guide: assistant or CannedAssistant(DEMO), demo=demo)
        async with TestClient(TestServer(build_app(copilot, port), port=port)) as client:
            await use(client, copilot, port)

    asyncio.run(run())


async def receive(socket, typ):
    while (message := await socket.receive_json(timeout=5))["typ"] != typ:
        pass
    return message


def test_foreign_websites_are_locked_out(tmp_path):
    async def use(client, _copilot, port):
        assert (await client.get("/")).status == 200
        assert (await client.get("/ws", headers={"Origin": "https://example.com"})).status == 403
        assert (await client.get("/", headers={"Host": f"boese.example:{port}"})).status == 403

    with_server(tmp_path, use)


def test_interview_needs_consent_then_runs_and_is_saved(tmp_path):
    async def use(client, copilot, _port):
        socket = await client.ws_connect("/ws")
        await socket.send_json({"typ": "start", "kuerzel": "I/07"})
        await socket.send_json({"typ": "start", "kuerzel": "I/07", "zustimmung": True})
        await receive(socket, "zeile")
        assert copilot.session.label == "I/07"
        await socket.send_json({"typ": "frage"})
        questions = (await receive(socket, "frage"))["fragen"]
        await socket.send_json({"typ": "stopp"})
        await receive(socket, "fall")  # letztes Prozessbild kommt noch nach dem Beenden
        folder = copilot.session.folder
        assert folder.name.endswith("_I-07") and folder.parent == tmp_path / "sitzungen"
        assert "[1] " in (folder / "transkript.md").read_text(encoding="utf-8")
        assert questions[0]["frage"] in (folder / "fragen.md").read_text(encoding="utf-8")
        assert json.loads((folder / "fallbild.json").read_text(encoding="utf-8"))["aktiver_fall"] == "f1"
        await socket.send_json({"typ": "neu"})
        assert (await receive(socket, "zustand"))["sitzung"] is None

    with_server(tmp_path, use)


def test_transcript_continues_when_claude_fails(tmp_path):
    class Broken:
        async def questions(self, *_args):
            raise AssistantError("Keine Verbindung zu Claude.")

        case_map = questions

    async def use(client, copilot, _port):
        socket = await client.ws_connect("/ws")
        await socket.send_json({"typ": "start", "kuerzel": "", "zustimmung": True})
        await receive(socket, "zeile")
        await socket.send_json({"typ": "frage"})
        assert "Verbindung" in (await receive(socket, "fragefehler"))["text"]
        assert copilot.running and len(copilot.session.lines) == 1

    with_server(tmp_path, use, Broken())
