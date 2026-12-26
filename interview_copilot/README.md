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
2. Claude Code installieren: in PowerShell `irm https://claude.ai/install.ps1 | iex`, dann ein neues
   Fenster öffnen, `claude auth login` ausführen und mit dem Konto des Claude-Abos anmelden.
3. `interview_copilot.bat` doppelklicken. Beim ersten Mal werden Pakete und das Sprachmodell
   geladen (rund 490 MB).

Erst einmal ansehen, ohne Claude und Ton: `interview_copilot.bat --demo`.
Mit echten Antworten von Claude auf das Demo-Gespräch: `interview_copilot.bat --demo-mit-claude`.

Von Hand: `pip install -r interview_copilot/requirements.txt`, dann `python -m interview_copilot`.

## Kosten

Fragen und Prozessbild laufen über das Claude-Abo und zählen auf dessen normales Nutzungslimit. Ein
API-Schlüssel wird weder gebraucht noch benutzt, auch wenn einer in der `.env` steht.

- Rechnet Claude Code nicht über ein Abo ab, fragt das Tool Claude nicht.
- Sind im Konto Zusatzguthaben aktiv, pausiert das Tool bei 95 % des Abo-Limits. Ganz sicher ist es,
  sie unter Claude → Einstellungen → Nutzung auszuschalten.
- Ab 80 % erscheint ein Hinweis. Ist das Limit erreicht, läuft das Transkript weiter, Fragen und
  Prozessbild gibt es wieder nach dem Zurücksetzen.
- `CLAUDE_MODEL=sonnet` in der `.env` verbraucht weniger vom Limit als das voreingestellte Opus.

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
zur Aufnahme reicht dafür nicht.

Bei Free, Pro, Max und Ultra entscheidet eine Einstellung, ob Anthropic mit den Texten trainieren darf.
Vor dem ersten Interview unter <https://claude.ai/settings/data-privacy-controls> ausschalten:
Dann speichert Anthropic sie 30 Tage, sonst bis zu 5 Jahre
([Quelle](https://code.claude.com/docs/en/data-usage)).

Namen und Firmen, die im Gespräch fallen, stehen unverändert im Transkript.

## Technik

- Sprachmodell: NVIDIA Parakeet TDT 0.6B v3 über `sherpa-onnx`, Deutsch und Englisch ohne Umschalten.
  Kurze Sätze mit Fachwörtern werden manchmal falsch erkannt.
- Claude: ein Aufruf von `claude -p` je Frage oder Prozessbild, ohne Werkzeuge und ohne
  gespeicherte Sitzung.
- Die Seite ist nur vom eigenen Rechner aus erreichbar.
- Tests: `pip install pytest`, dann `python -m pytest tests`.
