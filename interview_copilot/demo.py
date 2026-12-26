"""Vorgefertigte Antworten fuer ``--demo``: zeigt die Oberflaeche ohne API-Schluessel."""

from __future__ import annotations

import asyncio


class CannedAssistant:
    def __init__(self, demo: dict):
        self._stages = demo["stufen"]

    def _stage(self, lines) -> dict:
        reached = [stage for stage in self._stages if stage["ab_zeile"] <= len(lines)]
        return (reached or self._stages[:1])[-1]

    async def questions(self, lines, running, case_map, on_partial) -> list[dict]:
        await asyncio.sleep(0.6)
        return self._stage(lines)["fragen"]

    async def case_map(self, lines, running, case_map) -> dict:
        await asyncio.sleep(0.6)
        return self._stage(lines)["fallbild"]
