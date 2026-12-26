# paper_to_zotero

Wissenschaftliche Paper automatisch zusammenfassen und in **Zotero** ablegen — mit der
Zusammenfassung als angehängte Notiz und dem PDF als Anhang.

Ablauf pro Paper:

```
PDF ──▶ Claude API ──▶ Metadaten + strukturierte Zusammenfassung
                          │
                          ▼
                    Zotero Web-API
                      ├─ Eintrag (journalArticle) anlegen
                      ├─ PDF als Anhang hochladen
                      └─ Zusammenfassung als Notiz anhängen
```

Dies ist die vollautomatische Variante des ursprünglich mit NotebookLM angedachten
Workflows: Statt das PDF manuell in NotebookLM hochzuladen und die Zusammenfassung zu
kopieren, erzeugt die **Claude API** die Zusammenfassung direkt aus dem PDF. Der Zotero-Teil
läuft über die offizielle Web-API (via [`pyzotero`](https://github.com/urschrei/pyzotero)),
funktioniert also unabhängig davon, ob die Zotero-Desktop-App gerade läuft.

## Voraussetzungen

- Python 3.10+
- Ein **Claude-API-Key** (Anthropic Console → https://console.anthropic.com/settings/keys)
- Ein **Zotero-API-Key** mit Schreibrechten und deine **Library-ID**

## Installation

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Konfiguration

Kopiere `.env.example` nach `.env` und trage deine Werte ein:

```bash
cp .env.example .env
```

| Variable              | Woher                                                                              |
| --------------------- | ---------------------------------------------------------------------------------- |
| `ANTHROPIC_API_KEY`   | https://console.anthropic.com/settings/keys                                        |
| `ZOTERO_API_KEY`      | https://www.zotero.org/settings/keys/new — Häkchen bei *Allow write access* setzen |
| `ZOTERO_LIBRARY_ID`   | https://www.zotero.org/settings/keys — „Your userID for use in API calls is …"     |
| `ZOTERO_LIBRARY_TYPE` | `user` (persönliche Bibliothek) oder `group` (Gruppen-Bibliothek)                  |

Die `.env`-Datei ist über `.gitignore` ausgeschlossen und wird nie eingecheckt.

## Benutzung

```bash
# Ein Paper zusammenfassen und in Zotero ablegen (Zusammenfassung auf Deutsch):
python -m paper_to_zotero paper.pdf

# Englische Zusammenfassung, in eine bestimmte Collection einsortieren:
python -m paper_to_zotero paper.pdf --language en --collection ABCD1234

# Nur zusammenfassen und als JSON ausgeben, ohne in Zotero zu schreiben:
python -m paper_to_zotero paper.pdf --dry-run
```

Den Collection-Key findest du in Zotero: Rechtsklick auf eine Collection → oder in der
Web-Bibliothek in der URL (`.../collections/<KEY>`).

### Optionen

| Option         | Bedeutung                                                     |
| -------------- | ------------------------------------------------------------- |
| `--language`   | Sprache der Zusammenfassung (`de`, `en`, …). Standard: `de`.  |
| `--collection` | Zotero-Collection-Key, in den der Eintrag gelegt wird.       |
| `--model`      | Claude-Modell. Standard: `claude-opus-4-8`.                   |
| `--dry-run`    | Nur zusammenfassen und ausgeben, nichts in Zotero schreiben. |

## Als Bibliothek verwenden

```python
from paper_to_zotero import summarize_pdf, add_to_zotero

summary = summarize_pdf("paper.pdf", language="de")
key = add_to_zotero(
    summary, "paper.pdf",
    library_id="1234567", library_type="user", api_key="...",
)
print("Zotero-Item:", key)
```

## Aufbau

| Datei                          | Zweck                                                        |
| ------------------------------ | ----------------------------------------------------------- |
| `paper_to_zotero/summarize.py` | PDF → Claude → validierte `PaperSummary` (Pydantic-Schema). |
| `paper_to_zotero/zotero_sink.py` | `PaperSummary` → Zotero-Eintrag + PDF-Anhang + Notiz.     |
| `paper_to_zotero/cli.py`       | Kommandozeilen-Einstieg, `.env`-Loader, Orchestrierung.     |

## Hinweise & Grenzen

- **PDF-Größe:** Die Claude API akzeptiert bis zu 32 MB pro Request (~600 Seiten). Größere
  Dateien werden mit einer Fehlermeldung abgelehnt.
- **Metadaten** werden vom Modell aus dem PDF extrahiert. Bei ungewöhnlich formatierten
  Papern lohnt sich ein kurzer Blick in Zotero und ggf. eine manuelle Korrektur.
- **Kosten:** Pro Paper fällt ein Claude-API-Aufruf an (Eingabe = PDF-Text, Ausgabe =
  Zusammenfassung). Die Zotero-API ist kostenlos.

---

Ebenfalls in diesem Repo: [`interview_copilot`](interview_copilot/README.md), eine Live-Hilfe für
Forschungsinterviews mit Transkript, Prozessbild und Fragevorschlägen.
