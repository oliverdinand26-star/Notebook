"""Start: ``python -m interview_copilot``."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import sys
import webbrowser

from aiohttp import web

from .assistant import Assistant, UnavailableAssistant
from .audio import WavSource
from .claude_code import AssistantError, ClaudeCode, find_claude
from .config import PACKAGE_DIR, data_dir, load_env_file, load_study
from .demo import CannedAssistant
from .server import Copilot, build_app, register_hotkeys
from .transcribe import ensure_models


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="interview_copilot", description=__doc__)
    parser.add_argument("--demo", action="store_true",
                        help="erfundenes Interview abspielen, ohne Ton und ohne Claude")
    parser.add_argument("--demo-mit-claude", action="store_true",
                        help="erfundenes Interview abspielen, Fragen und Prozessbild kommen von Claude")
    parser.add_argument("--datei", type=pathlib.Path,
                        help="Stereo-WAV (16 kHz, links ich, rechts Gegenüber) statt Live-Ton")
    parser.add_argument("--port", type=int, default=8737)
    parser.add_argument("--kein-browser", action="store_true", help="Seite nicht automatisch öffnen")
    return parser.parse_args(argv)


async def connect(directory: pathlib.Path) -> ClaudeCode:
    program = find_claude()
    if not program:
        raise AssistantError(
            "Claude Code ist nicht installiert. In PowerShell „irm https://claude.ai/install.ps1 | iex“ ausführen, "
            "danach „claude auth login“, dann neu starten."
        )
    claude = ClaudeCode([program], directory / "claude", os.environ.get("CLAUDE_MODEL", "").strip() or "opus")
    await claude.check()
    return claude


async def serve(args: argparse.Namespace) -> None:
    directory = data_dir()
    study = load_study(directory)
    demo = None
    if args.demo or args.demo_mit_claude:
        demo = json.loads((PACKAGE_DIR / "demo.json").read_text(encoding="utf-8"))
    else:
        ensure_models(directory / "modelle")

    claude, problem = None, None
    if args.demo:
        make_assistant = lambda _guide: CannedAssistant(demo)  # noqa: E731
    else:
        try:
            claude = await connect(directory)
        except AssistantError as exc:
            # Transkribieren geht auch ohne Claude.
            problem = str(exc)
            print(f"Achtung, nur Transkript: {problem}")
            make_assistant = lambda _guide: UnavailableAssistant(problem)  # noqa: E731
        else:
            print(f"Claude läuft über dein Abo (Modell: {claude.model}).")
            make_assistant = lambda guide: Assistant(claude, study, guide)  # noqa: E731

    wav = (lambda sink, on_end: WavSource(args.datei, sink, on_end)) if args.datei else None
    copilot = Copilot(directory, make_assistant, demo=demo, wav=wav, problem=problem)
    if claude:
        claude.on_notice = lambda text: copilot.send("hinweis", quelle="abo", text=text)
    runner = web.AppRunner(build_app(copilot, args.port))
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", args.port).start()
    register_hotkeys(copilot)
    url = f"http://127.0.0.1:{args.port}"
    print(f"Bereit: {url}  (Beenden mit Strg+C)\nDaten: {directory}")
    if not args.kein_browser:
        webbrowser.open(url)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    load_env_file(pathlib.Path(".env"))
    try:
        asyncio.run(serve(args))
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError) as exc:
        sys.exit(f"Start nicht möglich: {exc}")


if __name__ == "__main__":
    main()
