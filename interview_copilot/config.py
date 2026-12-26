"""Ordner, `.env` und Studienprofil.

Alles, was mit einer konkreten Studie zu tun hat, liegt im Datenordner im
Benutzerverzeichnis und nicht im (oeffentlichen) Code-Repo.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import tomllib
from dataclasses import dataclass, field

PACKAGE_DIR = pathlib.Path(__file__).parent


def load_env_file(path: pathlib.Path) -> None:
    """Liest KEY=VALUE-Zeilen; bereits gesetzte Umgebungsvariablen gewinnen."""

    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def data_dir() -> pathlib.Path:
    path = pathlib.Path(os.environ.get("INTERVIEW_COPILOT_DIR") or pathlib.Path.home() / "InterviewCopilot")
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass(frozen=True)
class Study:
    """Was Claude ueber die Studie wissen muss (aus ``studie.toml``)."""

    thema: str
    forschungsfragen: list[str] = field(default_factory=list)
    fokus: list[str] = field(default_factory=list)
    pflichtinfos: list[str] = field(default_factory=list)
    akteure: list[str] = field(default_factory=lambda: ["Mensch", "KI-Agent", "System"])
    etiketten: list[str] = field(default_factory=list)


def load_study(directory: pathlib.Path) -> Study:
    """Laedt ``studie.toml``; beim ersten Start wird die Vorlage dorthin kopiert."""

    path = directory / "studie.toml"
    if not path.exists():
        shutil.copy(PACKAGE_DIR / "studie.beispiel.toml", path)
    # utf-8-sig, weil der Windows-Editor gern ein BOM voranstellt.
    values = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    unknown = set(values) - set(Study.__dataclass_fields__)
    if unknown:
        raise ValueError(f"Unbekannte Einträge in {path}: {', '.join(sorted(unknown))}")
    return Study(**values)
