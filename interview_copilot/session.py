"""Ein laufendes Interview: Transkript, Fallbild und Fragen, laufend auf Platte gesichert."""

from __future__ import annotations

import json
import pathlib
import re
from dataclasses import asdict, dataclass
from datetime import datetime


@dataclass(frozen=True)
class Line:
    nr: int
    zeit: str  # mm:ss seit Beginn
    sprecher: str
    text: str

    def render(self) -> str:
        return f"[{self.nr}] {self.zeit} {self.sprecher}: {self.text}"


def clock(seconds: float) -> str:
    minutes, rest = divmod(max(0, int(seconds)), 60)
    return f"{minutes:02d}:{rest:02d}"


class Session:
    def __init__(self, root: pathlib.Path, label: str, started: datetime, note: str):
        self.label = label.strip() or "Interview"
        self.started = started
        self.lines: list[Line] = []
        self.case_map: dict | None = None
        self.questions: list[list[dict]] = []
        safe = re.sub(r"[^\w-]+", "-", self.label).strip("-") or "Interview"
        self.folder = root / f"{started:%Y-%m-%d_%H%M%S}_{safe}"
        self.folder.mkdir(parents=True)
        self._append("transkript.md", f"# {self.label}, {started:%d.%m.%Y %H:%M}\n\n{note}\n\n")

    def _append(self, name: str, text: str) -> None:
        with (self.folder / name).open("a", encoding="utf-8") as file:
            file.write(text)

    def add_line(self, seconds: float, speaker: str, text: str) -> Line:
        line = Line(len(self.lines) + 1, clock(seconds), speaker, text)
        self.lines.append(line)
        self._append("transkript.md", line.render() + "\n\n")
        return line

    def set_case_map(self, case_map: dict) -> None:
        self.case_map = case_map
        (self.folder / "fallbild.json").write_text(
            json.dumps(case_map, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def add_questions(self, seconds: float, questions: list[dict]) -> None:
        self.questions.append(questions)
        rows = "".join(f"- {q['frage']} ({q['art']}: {q['grund']})\n" for q in questions)
        self._append("fragen.md", f"## {clock(seconds)}\n{rows}\n")

    def words_from(self, speaker: str, after_line: int) -> int:
        return sum(len(l.text.split()) for l in self.lines[after_line:] if l.sprecher == speaker)

    def snapshot(self) -> dict:
        return {
            "kuerzel": self.label,
            "beginn": self.started.timestamp() * 1000,
            "ordner": str(self.folder),
            "zeilen": [asdict(line) for line in self.lines],
            "fallbild": self.case_map,
            "fragen": self.questions,
        }
