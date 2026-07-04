"""Kommandozeilen-Einstieg: PDF -> Claude-Zusammenfassung -> Zotero.

Aufruf:
    python -m paper_to_zotero paper.pdf
    python -m paper_to_zotero paper.pdf --language en --collection ABCD1234
"""

from __future__ import annotations

import argparse
import os
import pathlib
import sys

from .summarize import DEFAULT_MODEL, summarize_pdf
from .zotero_sink import add_to_zotero


def _load_dotenv() -> None:
    """Minimaler .env-Loader (KEY=VALUE), damit keine Extra-Abhaengigkeit noetig ist.

    Bereits gesetzte Umgebungsvariablen werden nicht ueberschrieben.
    """
    env_path = pathlib.Path(".env")
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(
            f"Fehlende Umgebungsvariable {name}. "
            f"Siehe .env.example und lege eine .env-Datei an."
        )
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="paper_to_zotero",
        description="Wissenschaftliches PDF mit Claude zusammenfassen und in Zotero ablegen.",
    )
    parser.add_argument("pdf", help="Pfad zur PDF-Datei des Papers.")
    parser.add_argument(
        "--language",
        default="de",
        help="Sprache der Zusammenfassung (de, en, ...). Standard: de.",
    )
    parser.add_argument(
        "--collection",
        default=None,
        help="Optionaler Zotero-Collection-Key, in den der Eintrag gelegt wird.",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Claude-Modell. Standard: {DEFAULT_MODEL}.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Nur zusammenfassen und ausgeben, nichts in Zotero schreiben.",
    )
    args = parser.parse_args(argv)

    _load_dotenv()

    if not pathlib.Path(args.pdf).is_file():
        sys.exit(f"PDF nicht gefunden: {args.pdf}")

    # Claude-Key wird von der SDK selbst aus ANTHROPIC_API_KEY gelesen; hier nur pruefen.
    _require("ANTHROPIC_API_KEY")

    print(f"Fasse '{args.pdf}' mit {args.model} zusammen ...", file=sys.stderr)
    summary = summarize_pdf(args.pdf, language=args.language, model=args.model)
    print(f"  Titel: {summary.title}", file=sys.stderr)
    print(f"  Autor:innen: {', '.join(summary.authors) or '—'}", file=sys.stderr)

    if args.dry_run:
        print(summary.model_dump_json(indent=2))
        return 0

    api_key = _require("ZOTERO_API_KEY")
    library_id = _require("ZOTERO_LIBRARY_ID")
    library_type = os.environ.get("ZOTERO_LIBRARY_TYPE", "user").strip() or "user"

    print("Lege Eintrag, PDF-Anhang und Notiz in Zotero an ...", file=sys.stderr)
    key = add_to_zotero(
        summary,
        args.pdf,
        library_id=library_id,
        library_type=library_type,
        api_key=api_key,
        language=args.language,
        collection=args.collection,
    )
    print(f"Fertig. Zotero-Item-Key: {key}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
