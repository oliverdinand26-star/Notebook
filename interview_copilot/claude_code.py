"""Fragt Claude ueber Claude Code, angemeldet mit dem eigenen Claude-Abo.

Es darf nie etwas ueber das Abo hinaus kosten. Dafuer sorgen drei Sperren:

1. API-Schluessel aus der Umgebung oder ``.env`` werden nicht weitergegeben. Claude Code wuerde sie
   sonst dem Abo vorziehen.
2. Meldet Claude Code trotzdem einen Schluessel oder nennt es kein Abo-Limit, ist Schluss.
3. Sind im Konto Zusatzguthaben aktiv, pausiert das Tool kurz vor dem Abo-Limit.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import shutil
import subprocess
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime

TIMEOUT = 90
WARN_AT = 0.8
STOP_AT = 0.95  # nur, wenn danach Zusatzguthaben belastet wuerden

_FLAGS = [
    "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
    # Nur antworten: keine Werkzeuge, keine eigenen Anpassungen, nichts vom Gespraech auf der Platte.
    "--tools", "", "--strict-mcp-config", "--safe-mode", "--no-session-persistence",
    # Niedrig, weil im Gespraech jede Sekunde zaehlt.
    "--effort", "low",
]
_NOT_SUBSCRIPTION = (
    "Claude Code würde nicht über dein Abo abrechnen, deshalb frage ich Claude nicht. "
    "Bitte „claude auth login“ ausführen, mit dem Konto deines Abos anmelden und neu starten."
)


class AssistantError(Exception):
    """Fehler mit einer Meldung, die so in der Oberflaeche stehen kann."""


def find_claude() -> str | None:
    found = shutil.which("claude")
    if found and found.lower().endswith((".cmd", ".bat")):
        # npm legt unter Windows nur ein Startskript in den Pfad, das lange Argumente zerlegt.
        found = pathlib.Path(found).parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
    # Direkt nach der Installation fehlt der Ordner oft noch im Pfad.
    native = pathlib.Path.home() / ".local/bin" / ("claude.exe" if os.name == "nt" else "claude")
    return next((str(path) for path in (found, native) if path and pathlib.Path(path).is_file()), None)


def _environment() -> dict[str, str]:
    paid = ("ANTHROPIC_", "CLAUDE_CODE_USE_")
    kept = {name: value for name, value in os.environ.items() if not name.upper().startswith(paid)}
    return kept | {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}


def _clock(timestamp: float) -> str:
    moment = datetime.fromtimestamp(timestamp)
    return moment.strftime("%H:%M" if moment.date() == datetime.now().date() else "%d.%m. %H:%M")


class ClaudeCode:
    def __init__(self, command: list[str], directory: pathlib.Path, model: str = "opus"):
        self._command = command
        self._directory = directory  # leerer Arbeitsordner, damit kein Projekt mitgelesen wird
        self._directory.mkdir(parents=True, exist_ok=True)
        self._system = directory / "auftrag.txt"
        self.model = model
        self.on_notice: Callable[[str | None], None] = lambda _text: None
        self._refused = False
        self._paused_until = 0.0

    def set_system(self, text: str) -> None:
        self._system.write_text(text, encoding="utf-8")

    async def check(self) -> None:
        """Prueft vor dem Interview, ob Claude Code mit dem Abo angemeldet ist."""

        process = await self._run("auth", "status")
        try:
            async with asyncio.timeout(30):
                output, _ = await process.communicate()
            status = json.loads(output)
        except (TimeoutError, ValueError) as exc:
            raise AssistantError("Claude Code startet nicht richtig. Bitte „claude update“ ausführen.") from exc
        finally:
            await _end(process)
        if not status.get("loggedIn"):
            raise AssistantError("Claude Code ist nicht angemeldet. Bitte „claude auth login“ ausführen und neu starten.")
        if status.get("apiKeySource") or status.get("apiProvider") != "firstParty":
            raise AssistantError(_NOT_SUBSCRIPTION)

    async def ask(self, content: list[dict], schema: dict) -> dict:
        if self._refused:
            raise AssistantError(_NOT_SUBSCRIPTION)
        if time.time() < self._paused_until:
            raise AssistantError(self._pause_text())
        process = await self._run(
            "-p", "--model", self.model, "--system-prompt-file", str(self._system),
            "--json-schema", json.dumps(schema), *_FLAGS,
        )
        message = {"type": "user", "message": {"role": "user", "content": content}}
        try:
            async with asyncio.timeout(TIMEOUT):
                with suppress(ConnectionError):  # den Grund nennt dann die Ausgabe
                    process.stdin.write(json.dumps(message).encode() + b"\n")
                    await process.stdin.drain()
                    process.stdin.close()
                return await self._read(process)
        except TimeoutError as exc:
            raise AssistantError("Claude antwortet nicht. Besteht eine Internetverbindung?") from exc
        finally:
            await _end(process)

    async def _run(self, *arguments: str) -> asyncio.subprocess.Process:
        try:
            return await asyncio.create_subprocess_exec(
                *self._command, *arguments, cwd=self._directory, env=_environment(), limit=2**24,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            raise AssistantError(f"Claude Code lässt sich nicht starten: {exc}") from exc

    async def _read(self, process) -> dict:
        limits, other = None, ""
        async for raw in process.stdout:
            try:
                event = json.loads(raw)
            except ValueError:
                other = raw.decode(errors="replace").strip() or other
                continue
            match event.get("type"):
                case "system" if event.get("subtype") == "init" and event.get("apiKeySource") != "none":
                    raise self._refuse()
                case "rate_limit_event":
                    limits = event.get("rate_limit_info") or {}
                    self._note_limits(limits)
                case "result":
                    return self._result(event, limits)
        if "unknown option" in other:
            raise AssistantError("Claude Code ist zu alt. Bitte „claude update“ ausführen.")
        raise AssistantError(f"Claude Code hat abgebrochen. {other}".strip())

    def _result(self, event: dict, limits: dict | None) -> dict:
        if event.get("is_error"):
            if (limits or {}).get("status") == "rejected":
                raise AssistantError(f"Dein Abo-Limit ist erreicht. Weiter geht es ab {_clock(limits['resetsAt'])}.")
            raise AssistantError(f"Claude Code meldet: {event.get('result') or event.get('subtype')}")
        if not (limits or {}).get("rateLimitType"):
            raise self._refuse()
        answer = event.get("structured_output")
        if not isinstance(answer, dict):
            raise AssistantError("Die Antwort von Claude war unvollständig. Bitte noch einmal drücken.")
        return answer

    def _refuse(self) -> AssistantError:
        self._refused = True
        return AssistantError(_NOT_SUBSCRIPTION)

    def _note_limits(self, limits: dict) -> None:
        windows = [w for w in (limits.get("unifiedWindows") or {}).values() if w.get("utilization") is not None]
        fullest = max(windows, key=lambda w: w["utilization"], default={"utilization": 0})
        used, resets = fullest["utilization"], fullest.get("resetsAt") or limits.get("resetsAt") or time.time() + 3600
        costs_extra = str(limits.get("overageStatus")).startswith("allowed")
        if limits.get("isUsingOverage") or (costs_extra and used >= STOP_AT):
            self._paused_until = resets
            self.on_notice(self._pause_text())
        elif used >= WARN_AT:
            self.on_notice(f"Abo-Limit zu {used:.0%} verbraucht, neu ab {_clock(resets)}.")
        else:
            self.on_notice(None)

    def _pause_text(self) -> str:
        return (f"Dein Abo-Limit ist fast erreicht. Claude pausiert bis {_clock(self._paused_until)}, "
                "damit keine Zusatzkosten entstehen.")


async def _end(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()
        await process.wait()
