"""Tests ohne Tongeraete, Sprachmodell und API-Schluessel: ``python -m pytest tests``."""

import asyncio
import io
import json
import zipfile

import anthropic
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, unused_port

from interview_copilot.assistant import (
    Assistant, AssistantError, build_content, choose_model, map_schema,
)
from interview_copilot.audio import ME, OTHER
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


# --- Claude-Anbindung gegen einen nachgebauten API-Server ---

def sse(answer, stop_reason="end_turn"):
    message = {"id": "m", "type": "message", "role": "assistant", "model": "test", "content": [],
               "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
    events = [{"type": "message_start", "message": message},
              {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}]
    events += [{"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": answer[i:i + 15]}}
               for i in range(0, len(answer), 15)]
    events += [{"type": "content_block_stop", "index": 0},
               {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                "usage": {"output_tokens": 5}},
               {"type": "message_stop"}]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


def with_api(handler, use):
    """Startet einen API-Ersatz und ruft ``use(client, requests)`` auf."""

    async def run():
        requests = []

        async def catch(request):
            requests.append((request, await request.json() if request.can_read_body else None))
            return handler(request)

        app = web.Application()
        app.router.add_route("*", "/{path:.*}", catch)
        async with TestServer(app) as server:
            async with anthropic.AsyncAnthropic(
                api_key="test", base_url=str(server.make_url("")).rstrip("/"), max_retries=0
            ) as client:
                return await use(client, requests)

    return asyncio.run(run())


def test_questions_stream_in_and_arrive_complete():
    wanted = [{"frage": f"Wie läuft Schritt {n} ab?", "art": "Verständnis", "grund": "unklar"} for n in (1, 2, 3)]
    partials = []

    async def use(client, requests):
        assistant = Assistant(client, "modell-x", STUDY, "Leitfadentext")
        result = await assistant.questions(lines(3), {}, None, partials.append)
        return result, requests[0]

    result, (request, body) = with_api(
        lambda _r: web.Response(text=sse(json.dumps({"fragen": wanted})), content_type="text/event-stream"), use)
    assert result == wanted[:2]
    assert len(partials) > 2 and wanted[0]["frage"].startswith(partials[0][0]["frage"])
    assert body["model"] == "modell-x" and body["stream"] is True and body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in request.headers["anthropic-beta"]
    assert body["output_config"]["effort"] == "low" and "Leitfadentext" in body["system"][0]["text"]


@pytest.mark.parametrize("response, message", [
    (lambda _r: web.Response(text=sse("", "refusal"), content_type="text/event-stream"), "refusal"),
    (lambda _r: web.Response(text=sse('{"fragen": [{"fra', "end_turn"), content_type="text/event-stream"), "unvollständig"),
    (lambda _r: web.json_response({"type": "error", "error": {"type": "authentication_error", "message": "x"}}, status=401), "Schlüssel"),
    (lambda _r: web.json_response({"type": "error", "error": {"type": "rate_limit_error", "message": "x"}}, status=429), "ausgelastet"),
])
def test_failures_become_readable_messages(response, message):
    async def use(client, _requests):
        with pytest.raises(AssistantError, match=message):
            await Assistant(client, "m", STUDY, "").questions(lines(1), {}, None, lambda _p: None)

    with_api(response, use)


def test_missing_key_is_named(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", "/nirgendwo")
    with pytest.raises(AssistantError, match="ANTHROPIC_API_KEY"):
        asyncio.run(choose_model(anthropic.AsyncAnthropic(base_url="http://127.0.0.1:9")))


def test_newest_opus_is_chosen(monkeypatch):
    monkeypatch.delenv("CLAUDE_MODEL", raising=False)
    models = [("claude-opus-alt", "2025-01-01"), ("claude-opus-neu", "2026-05-01"), ("claude-andere", "2026-09-01")]
    data = [{"type": "model", "id": i, "display_name": i, "created_at": f"{d}T00:00:00Z"} for i, d in models]
    page = {"data": data, "has_more": False, "first_id": models[0][0], "last_id": models[-1][0]}
    assert with_api(lambda _r: web.json_response(page), lambda c, _r: choose_model(c)) == "claude-opus-neu"


def test_every_schema_object_is_closed():
    def check(node):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False and node["required"] == list(node["properties"])
        for child in [*node.get("properties", {}).values(), *([node["items"]] if "items" in node else [])]:
            check(child)

    check(map_schema(STUDY))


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
