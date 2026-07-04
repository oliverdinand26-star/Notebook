"""Ein PDF mit der Claude API zu Metadaten + strukturierter Zusammenfassung verarbeiten."""

from __future__ import annotations

import base64
import pathlib

import anthropic
from pydantic import BaseModel, Field

# Opus 4.8 ist das Standardmodell. Ueber die CLI (--model) aenderbar.
DEFAULT_MODEL = "claude-opus-4-8"

# 32 MB Request-Limit der API; PDF wird base64-kodiert (~+33 %), daher hier
# konservativ auf 24 MB Rohgroesse begrenzt.
_MAX_PDF_BYTES = 24 * 1024 * 1024


class PaperSummary(BaseModel):
    """Von Claude aus dem Paper extrahierte Felder."""

    title: str = Field(description="Vollstaendiger Titel des Papers")
    authors: list[str] = Field(description="Autor:innen, jeweils 'Vorname Nachname'")
    year: str = Field(description="Erscheinungsjahr, z. B. '2024'. Leer, wenn unbekannt.")
    journal: str = Field(description="Journal / Konferenz / Verlag. Leer, wenn unbekannt.")
    doi: str = Field(description="DOI ohne URL-Praefix, z. B. '10.1000/xyz'. Leer, wenn keine.")

    abstract: str = Field(description="Ein Absatz, der das Paper in eigenen Worten zusammenfasst.")
    background: str = Field(description="Hintergrund / Fragestellung / Motivation.")
    methods: str = Field(description="Verwendete Methoden, Daten und Vorgehen.")
    key_findings: list[str] = Field(description="Die wichtigsten Ergebnisse als kurze Stichpunkte.")
    conclusions: str = Field(description="Schlussfolgerungen und Bedeutung der Arbeit.")
    limitations: str = Field(description="Einschraenkungen / offene Fragen. Leer, wenn keine genannt.")


_LANGUAGE_NAMES = {
    "de": "Deutsch",
    "en": "English",
    "fr": "Francais",
    "es": "Espanol",
}


def _language_name(code: str) -> str:
    return _LANGUAGE_NAMES.get(code.lower(), code)


def summarize_pdf(
    pdf_path: str | pathlib.Path,
    *,
    language: str = "de",
    model: str = DEFAULT_MODEL,
    client: anthropic.Anthropic | None = None,
) -> PaperSummary:
    """Liest ein PDF und gibt eine validierte :class:`PaperSummary` zurueck.

    Der Fliesstext (abstract, background, ...) wird in ``language`` verfasst; die
    bibliografischen Felder (title, authors, doi) bleiben im Original.
    """

    path = pathlib.Path(pdf_path)
    if not path.is_file():
        raise FileNotFoundError(f"PDF nicht gefunden: {path}")

    raw = path.read_bytes()
    if len(raw) > _MAX_PDF_BYTES:
        raise ValueError(
            f"PDF ist {len(raw) / 1_048_576:.1f} MB gross; das API-Limit liegt bei 32 MB "
            "pro Request. Bitte die Datei verkleinern oder aufteilen."
        )

    pdf_b64 = base64.standard_b64encode(raw).decode("ascii")
    client = client or anthropic.Anthropic()
    lang = _language_name(language)

    prompt = (
        f"Du bist eine wissenschaftliche Assistenz. Analysiere das beigefuegte Paper "
        f"und fuelle das vorgegebene Schema aus.\n\n"
        f"- Verfasse alle Freitext-Felder (abstract, background, methods, key_findings, "
        f"conclusions, limitations) auf {lang}.\n"
        f"- Uebernimm bibliografische Felder (title, authors, journal, doi) unveraendert "
        f"aus dem Originaldokument; erfinde nichts.\n"
        f"- Ist ein Feld im Paper nicht auffindbar, lass es leer.\n"
        f"- Fasse praezise und sachlich zusammen, ohne Bewertung."
    )

    response = client.messages.parse(
        model=model,
        max_tokens=16000,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "document",
                        "source": {
                            "type": "base64",
                            "media_type": "application/pdf",
                            "data": pdf_b64,
                        },
                    },
                    {"type": "text", "text": prompt},
                ],
            }
        ],
        output_format=PaperSummary,
    )

    if response.parsed_output is None:
        reason = response.stop_reason
        raise RuntimeError(
            f"Claude konnte keine strukturierte Zusammenfassung liefern (stop_reason={reason})."
        )

    return response.parsed_output
