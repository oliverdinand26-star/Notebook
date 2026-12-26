"""Lokaler Webserver: verbindet Ton, Transkription, Claude und die Oberflaeche."""

from __future__ import annotations

import asyncio
import json
import pathlib
import time
from dataclasses import asdict
from datetime import datetime

import numpy as np
from aiohttp import WSMsgType, web

from . import hotkey
from .assistant import Assistant
from .audio import OTHER, LiveSource, list_devices
from .claude_code import AssistantError
from .config import PACKAGE_DIR
from .guide import read_guide
from .session import Session
from .transcribe import Segment, Transcriber

# Prozessbild erst auffrischen, wenn genug Neues gesagt wurde und das letzte Mal etwas her ist.
MAP_MIN_WORDS = 60
MAP_MIN_SECONDS = 45
LEVEL_EVERY = 0.2


class Copilot:
    """Zustand der App. Alle Methoden laufen im Event-Loop, ausser wo anders vermerkt."""

    def __init__(self, directory: pathlib.Path, make_assistant, make_transcriber=None, demo=None, wav=None,
                 problem: str | None = None):
        self.directory = directory
        self._make_assistant = make_assistant  # guide -> Assistant
        self._make_transcriber = make_transcriber or Transcriber
        self._demo = demo
        self._wav = wav
        self._problem = problem  # warum Claude nicht antworten wird
        self._loop = asyncio.get_running_loop()
        self._sockets: set[web.WebSocketResponse] = set()
        self.session: Session | None = None
        self.running = False
        self._source = None
        self._transcriber = None
        self._assistant: Assistant | None = None
        self._partials: dict[str, str] = {}
        self._begin = 0.0
        self._question_task: asyncio.Task | None = None
        self._map_task: asyncio.Task | None = None
        self._map_line = 0  # bis zu dieser Zeile ist das Prozessbild aktuell
        self._map_time = 0.0
        self._map_asked = False
        self._levels: dict[str, float] = {}
        self._level_sent = 0.0

    # --- Verbindung zur Oberflaeche ---

    def send(self, typ: str, **data) -> None:
        message = json.dumps({"typ": typ, **data}, ensure_ascii=False)
        for socket in list(self._sockets):
            if not socket.closed:
                asyncio.ensure_future(self._deliver(socket, message))

    async def _deliver(self, socket: web.WebSocketResponse, message: str) -> None:
        try:
            await socket.send_str(message)
        except ConnectionError:
            self._sockets.discard(socket)

    async def close_sockets(self) -> None:
        for socket in list(self._sockets):
            await socket.close()

    def state(self) -> dict:
        return {
            "typ": "zustand",
            "laeuft": self.running,
            "demo": self._demo is not None,
            "datei": self._wav is not None,
            "problem": self._problem,
            "leitfaden": self.guide_name(),
            "sitzung": self.session.snapshot() if self.session else None,
        }

    def guide_name(self) -> str | None:
        name = self.directory / "leitfaden.name.txt"
        return name.read_text(encoding="utf-8") if name.exists() else None

    def save_guide(self, filename: str, raw: bytes) -> str:
        text = read_guide(filename, raw)
        (self.directory / "leitfaden.txt").write_text(text, encoding="utf-8")
        (self.directory / "leitfaden.name.txt").write_text(filename, encoding="utf-8")
        return filename

    def _guide(self) -> str:
        path = self.directory / "leitfaden.txt"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    # --- Ablauf ---

    async def start(self, label: str, microphone: str, speaker: str) -> None:
        if self.running:
            return
        self._assistant = self._make_assistant(self._guide())
        note = ("Erfundenes Demo-Gespräch." if self._demo is not None
                else "Zustimmung zu Transkription und KI-Auswertung vor Beginn bestätigt.")
        session = Session(self.directory / "sitzungen", label, datetime.now(), note)
        self._partials, self._map_line, self._map_time, self._map_asked = {}, 0, 0.0, False
        self._begin = time.monotonic()
        self.running = True
        if self._demo is not None:
            self.session = session
            self._source = asyncio.create_task(self._play_demo())
        else:
            loop = self._loop
            # Laden dauert ein bis zwei Sekunden; der Event-Loop bleibt dabei frei.
            try:
                self._transcriber = await asyncio.to_thread(
                    self._make_transcriber,
                    self.directory / "modelle",
                    lambda segment: loop.call_soon_threadsafe(self._on_segment, segment),
                    lambda who, text: loop.call_soon_threadsafe(self._on_partial, who, text),
                )
            except Exception as exc:  # noqa: BLE001 - onnxruntime wirft eigene Fehlertypen
                self.running = False
                self.send("startfehler", text=f"Das Sprachmodell lässt sich nicht laden: {exc}")
                return
            self.session = session
            self._transcriber.start()
            self._begin = time.monotonic()
            if self._wav:
                self._source = self._wav(self._on_audio, lambda: loop.call_soon_threadsafe(self._stop_soon))
            else:
                self._source = LiveSource(
                    microphone, speaker, self._on_audio,
                    lambda who, error: loop.call_soon_threadsafe(self._on_audio_error, who, error),
                )
            self._source.start()
        self.send(**self.state())

    def reset(self) -> None:
        """Zurueck zur Startseite fuer das naechste Interview."""

        if self.running:
            return
        for task in (self._question_task, self._map_task):
            if task:
                task.cancel()
        self.session = None
        self.send(**self.state())

    def _stop_soon(self) -> None:
        asyncio.ensure_future(self.stop())

    async def stop(self) -> None:
        if not self.running:
            return
        self.running = False
        if isinstance(self._source, asyncio.Task):
            self._source.cancel()
        else:
            await asyncio.to_thread(self._source.stop)
            await asyncio.to_thread(self._transcriber.stop)
        if self.session.lines and self._map_line < len(self.session.lines):
            self._start_map()
        self.send("ende", ordner=str(self.session.folder))

    async def _play_demo(self) -> None:
        for entry in self._demo["zeilen"]:
            words = entry["text"].split()
            for count in range(4, len(words), 4):
                self._on_partial(entry["sprecher"], " ".join(words[:count]))
                await asyncio.sleep(0.45)
            self._on_segment(Segment(entry["sprecher"], entry["text"], len(words) / 9))
            await asyncio.sleep(0.8)

    # --- Ton und Transkript ---

    def _on_audio(self, speaker: str, samples: np.ndarray) -> None:
        """Laeuft in den Aufnahme-Threads."""

        self._transcriber.feed(speaker, samples)
        level = float(np.sqrt(np.mean(np.square(samples)))) if len(samples) else 0.0
        self._loop.call_soon_threadsafe(self._on_level, speaker, level)

    def _on_level(self, speaker: str, level: float) -> None:
        self._levels[speaker] = max(level, self._levels.get(speaker, 0.0))
        if time.monotonic() - self._level_sent >= LEVEL_EVERY:
            self.send("pegel", werte={who: round(value, 4) for who, value in self._levels.items()})
            self._levels = {}
            self._level_sent = time.monotonic()

    def _on_audio_error(self, speaker: str, error: str | None) -> None:
        text = f"Kein Ton von „{speaker}“: {error}. Neuer Versuch läuft." if error else None
        self.send("hinweis", quelle=f"ton-{speaker}", text=text)

    def _on_partial(self, speaker: str, text: str) -> None:
        self._partials[speaker] = text
        self.send("vorschau", sprecher=speaker, text=text)

    def _on_segment(self, segment: Segment) -> None:
        elapsed = time.monotonic() - self._begin
        self._partials[segment.speaker] = ""
        line = self.session.add_line(elapsed - segment.age, segment.speaker, segment.text)
        self.send("zeile", zeile=asdict(line))
        due = time.monotonic() - self._map_time >= MAP_MIN_SECONDS
        if due and self.session.words_from(OTHER, self._map_line) >= MAP_MIN_WORDS:
            self._start_map()

    # --- Claude ---

    def ask_question(self) -> None:
        """Neuer Druck ersetzt eine noch laufende Anfrage, damit immer der letzte Stand zaehlt."""

        if not self.session or not self.session.lines:
            self.send("fragefehler", text="Es gibt noch kein Transkript.")
            return
        if self._question_task and not self._question_task.done():
            self._question_task.cancel()
        self.send("frage_laeuft")
        self._question_task = asyncio.create_task(self._question())

    async def _question(self) -> None:
        session = self.session
        try:
            questions = await self._assistant.questions(list(session.lines), dict(self._partials), session.case_map)
        except AssistantError as exc:
            self.send("fragefehler", text=str(exc))
            return
        session.add_questions(time.monotonic() - self._begin, questions)
        self.send("frage", fragen=questions)

    def refresh_map(self) -> None:
        if not self.session or not self.session.lines:
            return
        if self._map_task and not self._map_task.done():
            self._map_asked = True  # direkt im Anschluss noch einmal
        else:
            self._start_map()

    def _start_map(self) -> None:
        if self._map_task and not self._map_task.done():
            return
        self._map_task = asyncio.create_task(self._map())

    async def _map(self) -> None:
        session, upto = self.session, len(self.session.lines)
        self._map_time = time.monotonic()
        self._map_asked = False
        self.send("fall_laeuft")
        try:
            case_map = await self._assistant.case_map(list(session.lines), dict(self._partials), session.case_map)
        except AssistantError as exc:
            self.send("fallfehler", text=str(exc))
            return
        self._map_line = upto
        session.set_case_map(case_map)
        self.send("fall", fallbild=case_map)
        if self._map_asked:
            self._loop.call_soon(self.refresh_map)

    # --- HTTP ---

    async def websocket(self, request: web.Request) -> web.WebSocketResponse:
        socket = web.WebSocketResponse(heartbeat=20)
        await socket.prepare(request)
        self._sockets.add(socket)
        await socket.send_str(json.dumps(self.state(), ensure_ascii=False))
        try:
            async for message in socket:
                if message.type is WSMsgType.TEXT:
                    await self._handle(json.loads(message.data))
        finally:
            self._sockets.discard(socket)
        return socket

    async def _handle(self, message: dict) -> None:
        match message.get("typ"):
            case "start" if message.get("zustimmung") is True:
                await self.start(message.get("kuerzel", ""), message.get("mikrofon", ""), message.get("ausgabe", ""))
            case "stopp":
                await self.stop()
            case "neu":
                self.reset()
            case "frage":
                self.ask_question()
            case "fall":
                self.refresh_map()


def local_only(port: int):
    """Laesst nur Aufrufe der eigenen Seite zu, damit keine fremde Website mitlesen kann."""

    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    @web.middleware
    async def middleware(request: web.Request, handler):
        origin = request.headers.get("Origin")
        if request.host not in hosts or (origin and origin not in {f"http://{host}" for host in hosts}):
            raise web.HTTPForbidden()
        response = await handler(request)
        if not response.prepared:
            response.headers["Cache-Control"] = "no-store"
        return response

    return middleware


def build_app(copilot: Copilot, port: int) -> web.Application:
    app = web.Application(middlewares=[local_only(port)], client_max_size=20 * 1024 * 1024)
    static = PACKAGE_DIR / "static"

    async def index(_request):
        return web.FileResponse(static / "index.html")

    async def devices(_request):
        try:
            return web.json_response(await asyncio.to_thread(list_devices))
        except Exception as exc:  # noqa: BLE001 - ohne Tonsystem wirft soundcard schon beim Import
            return web.json_response({"fehler": f"Tongeräte nicht lesbar: {exc}"}, status=500)

    async def guide(request):
        upload = (await request.post())["datei"]
        try:
            return web.json_response({"name": copilot.save_guide(upload.filename, upload.file.read())})
        except ValueError as exc:
            return web.json_response({"fehler": str(exc)}, status=400)

    async def close(_app):
        await copilot.stop()
        await copilot.close_sockets()

    app.router.add_get("/", index)
    app.router.add_get("/ws", copilot.websocket)
    app.router.add_get("/geraete", devices)
    app.router.add_post("/leitfaden", guide)
    app.router.add_static("/static", static)
    app.on_shutdown.append(close)
    return app


def register_hotkeys(copilot: Copilot) -> None:
    loop = asyncio.get_running_loop()
    hotkey.listen(
        {
            "F": lambda: loop.call_soon_threadsafe(copilot.ask_question),
            "V": lambda: loop.call_soon_threadsafe(copilot.refresh_map),
        },
        lambda text: loop.call_soon_threadsafe(lambda: copilot.send("hinweis", quelle="tasten", text=text)),
    )
