# interview_copilot

Hilft live in Online-Interviews: transkribiert beide Seiten, zeichnet den geschilderten Fall als
Prozessbild und schlägt auf Knopfdruck die nächste Frage vor.

```
Mikrofon ─┐                          ┌─▶ Transkript
          ├─▶ lokale Spracherkennung ┤
Systemton ┘   (auf dem eigenen PC)   └─▶ Claude ─▶ Prozessbild, Fragen
```

Der Ton bleibt auf dem Rechner und wird nicht gespeichert. An Claude geht nur Text: Transkript,
Leitfaden und Studienprofil.

## Start unter Windows

1. Python 3.11 oder neuer installieren (python.org).
2. `.env.example` nach `.env` kopieren und `ANTHROPIC_API_KEY` eintragen.
3. `interview_copilot.bat` doppelklicken. Beim ersten Mal werden Pakete und das Sprachmodell
   geladen (rund 490 MB).

Erst einmal ansehen, ohne API-Schlüssel und Ton: `interview_copilot.bat --demo`.
Mit echten Antworten von Claude auf das Demo-Gespräch: `interview_copilot.bat --demo-mit-claude`.

Von Hand: `pip install -r interview_copilot/requirements.txt`, dann `python -m interview_copilot`.
Statt des Schlüssels geht auch `ant auth login`
([Anleitung](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)).

## Im Interview

| Auslöser | Wirkung |
| --- | --- |
| Knopf „Nächste Frage“ oder `Strg+Alt+F` | zwei Fragen, die stärkste groß oben |
| Knopf „Bild auffrischen“ oder `Strg+Alt+V` | Prozessbild sofort erneuern |
| Klick auf einen Schritt | zeigt die Belegstelle im Transkript |

Die Tastenkürzel wirken unter Windows auch, wenn Zoom oder Teams im Vordergrund ist. Das
Prozessbild erneuert sich außerdem von selbst, sobald genug Neues gesagt wurde. Gestrichelte
Schritte sind Lücken: Das wurde noch nicht erklärt.

Ein Headset ist nötig. Über Lautsprecher landet das Gegenüber auch im Mikrofon.

## Eigene Studie

Alles Studienbezogene liegt außerhalb des Repos in `<Benutzerordner>/InterviewCopilot`:

| Datei | Inhalt |
| --- | --- |
| `studie.toml` | Thema, Forschungsfragen, Pflichtinfos, Etiketten. Entsteht beim ersten Start aus `studie.beispiel.toml`. |
| `leitfaden.txt` | Text des Leitfadens, der auf der Startseite gewählt wurde (Word, Markdown, Text) |
| `sitzungen/` | je Interview `transkript.md`, `fallbild.json`, `fragen.md` |

## Datenschutz

Die Einwilligung muss Transkription **und** KI-Auswertung in der Cloud nennen; eine Zustimmung nur
zur Aufnahme reicht dafür nicht. Je nach Modell speichert Anthropic Anfragen bis zu 30 Tage.
Namen und Firmen, die im Gespräch fallen, stehen unverändert im Transkript.

## Technik

- Sprachmodell: NVIDIA Parakeet TDT 0.6B v3 über `sherpa-onnx`, Deutsch und Englisch ohne Umschalten.
  Kurze Sätze mit Fachwörtern werden manchmal falsch erkannt.
- Claude: neuestes verfügbares Opus-Modell, mit `CLAUDE_MODEL` in der `.env` festlegbar. Lehnt es
  eine Anfrage ab, übernimmt automatisch ein anderes Claude-Modell.
- Die Seite ist nur vom eigenen Rechner aus erreichbar.
- Tests: `pip install pytest`, dann `python -m pytest tests`.
