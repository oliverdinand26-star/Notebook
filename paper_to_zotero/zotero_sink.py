"""Eine :class:`PaperSummary` als Zotero-Eintrag mit PDF-Anhang und Notiz ablegen."""

from __future__ import annotations

import html
import pathlib

from pyzotero import zotero

from .summarize import PaperSummary

# Abschnittsueberschriften der Notiz je Sprache. Unbekannte Sprachen fallen auf Englisch.
_LABELS = {
    "de": {
        "summary_of": "Zusammenfassung",
        "abstract": "Überblick",
        "background": "Hintergrund",
        "methods": "Methoden",
        "key_findings": "Wichtigste Ergebnisse",
        "conclusions": "Schlussfolgerungen",
        "limitations": "Einschränkungen",
        "generated": "Automatisch erstellt aus dem PDF mit der Claude API.",
    },
    "en": {
        "summary_of": "Summary",
        "abstract": "Overview",
        "background": "Background",
        "methods": "Methods",
        "key_findings": "Key findings",
        "conclusions": "Conclusions",
        "limitations": "Limitations",
        "generated": "Generated from the PDF with the Claude API.",
    },
}


def _labels(language: str) -> dict[str, str]:
    return _LABELS.get(language.lower(), _LABELS["en"])


def _split_name(full: str) -> dict[str, str]:
    """'Jane Q. Doe' -> zweifeldiger Zotero-Creator; ohne Leerzeichen einfeldig."""
    full = full.strip()
    if " " in full:
        first, _, last = full.rpartition(" ")
        return {"creatorType": "author", "firstName": first, "lastName": last}
    return {"creatorType": "author", "lastName": full}


def _paragraph(label: str, text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    return f"<h2>{html.escape(label)}</h2><p>{html.escape(text)}</p>"


def build_note_html(summary: PaperSummary, language: str = "de") -> str:
    """Baut den HTML-Body der Zotero-Notiz aus den Zusammenfassungsfeldern."""
    lab = _labels(language)
    parts: list[str] = [
        f"<h1>{html.escape(lab['summary_of'])}: {html.escape(summary.title)}</h1>",
        _paragraph(lab["abstract"], summary.abstract),
        _paragraph(lab["background"], summary.background),
        _paragraph(lab["methods"], summary.methods),
    ]

    findings = [f.strip() for f in summary.key_findings if f.strip()]
    if findings:
        items = "".join(f"<li>{html.escape(f)}</li>" for f in findings)
        parts.append(f"<h2>{html.escape(lab['key_findings'])}</h2><ul>{items}</ul>")

    parts.append(_paragraph(lab["conclusions"], summary.conclusions))
    parts.append(_paragraph(lab["limitations"], summary.limitations))
    parts.append(f"<p><em>{html.escape(lab['generated'])}</em></p>")

    return "".join(p for p in parts if p)


def _build_item(zot: zotero.Zotero, summary: PaperSummary) -> dict:
    """Fuellt eine journalArticle-Vorlage aus den bibliografischen Feldern."""
    item = zot.item_template("journalArticle")
    item["title"] = summary.title
    item["creators"] = [_split_name(a) for a in summary.authors if a.strip()]
    if summary.year.strip():
        item["date"] = summary.year.strip()
    if summary.journal.strip():
        item["publicationTitle"] = summary.journal.strip()
    if summary.doi.strip():
        item["DOI"] = summary.doi.strip()
    if summary.abstract.strip():
        item["abstractNote"] = summary.abstract.strip()
    return item


def _created_key(response: dict) -> str:
    """Extrahiert den Item-Key aus einer create_items-Antwort oder wirft einen Fehler."""
    successful = response.get("successful") or {}
    if successful:
        return next(iter(successful.values()))["key"]
    failed = response.get("failed") or {}
    raise RuntimeError(f"Zotero lehnte die Erstellung ab: {failed or response}")


def add_to_zotero(
    summary: PaperSummary,
    pdf_path: str | pathlib.Path,
    *,
    library_id: str,
    library_type: str,
    api_key: str,
    language: str = "de",
    collection: str | None = None,
    zot: zotero.Zotero | None = None,
) -> str:
    """Legt Eintrag + PDF-Anhang + Notiz an und gibt den Item-Key zurueck."""
    zot = zot or zotero.Zotero(library_id, library_type, api_key)

    item = _build_item(zot, summary)
    if collection:
        item["collections"] = [collection]

    parent_key = _created_key(zot.create_items([item]))

    # PDF als Anhang hochladen (mehrstufiger Upload wird von pyzotero erledigt).
    zot.attachment_simple([str(pdf_path)], parent_key)

    # Zusammenfassung als Kind-Notiz anhaengen.
    note = zot.item_template("note")
    note["note"] = build_note_html(summary, language)
    note["parentItem"] = parent_key
    _created_key(zot.create_items([note]))

    return parent_key
