"""Interviewleitfaden (Word, Markdown oder Text) als reinen Text einlesen."""

from __future__ import annotations

import io
import pathlib
import zipfile
from xml.etree import ElementTree

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def read_guide(filename: str, raw: bytes) -> str:
    suffix = pathlib.PurePath(filename).suffix.lower()
    if suffix == ".docx":
        text = _docx_text(raw)
    elif suffix in {".txt", ".md"}:
        text = raw.decode("utf-8-sig", errors="replace")
    else:
        raise ValueError("Bitte den Leitfaden als .docx, .md oder .txt wählen.")
    text = "\n".join(line.rstrip() for line in text.splitlines() if line.strip())
    if not text:
        raise ValueError("In der Datei steht kein lesbarer Text.")
    return text


def _docx_text(raw: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise ValueError("Die Word-Datei lässt sich nicht lesen.") from exc
    lines = []
    # iter() erreicht auch Absaetze in Tabellenzellen.
    for paragraph in root.iter(f"{_W}p"):
        parts = []
        for node in paragraph.iter():
            if node.tag == f"{_W}t":
                parts.append(node.text or "")
            elif node.tag in {f"{_W}tab", f"{_W}br"}:
                parts.append(" ")
        lines.append("".join(parts))
    return "\n".join(lines)
