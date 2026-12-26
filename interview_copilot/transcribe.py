"""Lokale Spracherkennung: Sprechpausen finden, Abschnitte transkribieren.

Laeuft komplett auf dem eigenen Rechner (CPU). Das Modell erkennt Deutsch,
Englisch und weitere europaeische Sprachen ohne Umschalten.
"""

from __future__ import annotations

import pathlib
import queue
import shutil
import tarfile
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import sherpa_onnx

from .audio import SAMPLE_RATE

_RELEASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models"
_ASR = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
_VAD = "silero_vad.onnx"
_WINDOW = 512  # feste Fenstergroesse des Pausenerkenners

# Die Pausenerkennung setzt oft erst nach dem ersten Wort an, deshalb etwas Ton davor mitnehmen.
_LEAD_IN = int(0.3 * SAMPLE_RATE)
_HISTORY = 20 * SAMPLE_RATE  # laenger als der laengste Abschnitt

PARTIAL_EVERY = 1.5  # Sekunden zwischen zwei Vorschauen eines laufenden Satzes


def ensure_models(directory: pathlib.Path, report: Callable[[str], None] = print) -> None:
    """Laedt die Modelle beim ersten Start (einmalig rund 490 MB)."""

    directory.mkdir(parents=True, exist_ok=True)
    if not (directory / _VAD).exists():
        _download(f"{_RELEASE}/{_VAD}", directory / _VAD, report)
    if not (directory / _ASR).exists():
        archive = directory / f"{_ASR}.tar.bz2"
        _download(f"{_RELEASE}/{archive.name}", archive, report)
        report("Entpacke das Sprachmodell (dauert ein bis zwei Minuten) ...")
        unpacked = directory / "entpacken"
        shutil.rmtree(unpacked, ignore_errors=True)
        with tarfile.open(archive) as tar:
            tar.extractall(unpacked, filter="data")
        # Erst nach vollstaendigem Entpacken an den Zielort, damit ein Abbruch nichts Halbes hinterlaesst.
        (unpacked / _ASR).rename(directory / _ASR)
        shutil.rmtree(unpacked, ignore_errors=True)
        archive.unlink()


def _download(url: str, target: pathlib.Path, report: Callable[[str], None]) -> None:
    partial = target.with_name(target.name + ".teil")
    with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as file:
        total = int(response.headers.get("Content-Length") or 0)
        done, next_report = 0, 0
        while chunk := response.read(1 << 20):
            file.write(chunk)
            done += len(chunk)
            if total and done * 10 // total >= next_report:
                report(f"Lade {target.name}: {done * 100 // total} %")
                next_report = done * 10 // total + 1
    if total and done != total:
        raise OSError(f"Download von {target.name} wurde unterbrochen. Bitte neu starten.")
    partial.rename(target)


@dataclass(frozen=True)
class Segment:
    speaker: str
    text: str
    age: float  # Sekunden zwischen Sprechbeginn und jetzt


class _Channel:
    """Pausenerkennung fuer eine Person."""

    def __init__(self, speaker: str, vad_model: pathlib.Path):
        self.speaker = speaker
        self._vad = sherpa_onnx.VoiceActivityDetector(
            sherpa_onnx.VadModelConfig(
                silero_vad=sherpa_onnx.SileroVadModelConfig(
                    model=str(vad_model),
                    min_silence_duration=0.6,
                    max_speech_duration=14,
                ),
                sample_rate=SAMPLE_RATE,
            ),
            buffer_size_in_seconds=60,
        )
        self._rest = np.zeros(0, np.float32)
        self._recent = np.zeros(0, np.float32)
        self._fed = 0
        self._last_end = 0

    def accept(self, samples: np.ndarray) -> None:
        data = np.concatenate([self._rest, samples.astype(np.float32, copy=False)])
        usable = len(data) - len(data) % _WINDOW
        for start in range(0, usable, _WINDOW):
            self._vad.accept_waveform(data[start : start + _WINDOW])
        self._fed += usable
        self._rest = data[usable:]
        self._recent = np.concatenate([self._recent, data[:usable]])[-_HISTORY:]

    def finish(self) -> None:
        self._vad.flush()

    def finished(self):
        """Abgeschlossene Abschnitte als (Samples, Alter in Sekunden)."""

        while not self._vad.empty():
            segment = self._vad.front
            samples, start = np.array(segment.samples, np.float32), segment.start
            self._vad.pop()
            lead_in = self._before(start)
            self._last_end = start + len(samples)
            yield np.concatenate([lead_in, samples]), (self._fed - start) / SAMPLE_RATE

    def _before(self, start: int) -> np.ndarray:
        """Ton kurz vor ``start``, aber nie aus dem vorigen Abschnitt (sonst doppelte Woerter)."""

        begin = max(start - _LEAD_IN, self._last_end, self._fed - len(self._recent))
        offset = self._fed - len(self._recent)
        return self._recent[begin - offset : start - offset] if begin < start else self._recent[:0]

    def running(self) -> np.ndarray | None:
        """Der gerade gesprochene, noch nicht abgeschlossene Abschnitt."""

        if not self._vad.is_speech_detected():
            return None
        samples = np.array(self._vad.current_segment.samples, np.float32)
        return samples if len(samples) > 0.8 * SAMPLE_RATE else None


class Transcriber:
    """Nimmt Ton aus beliebigen Threads an und meldet fertige und laufende Saetze."""

    def __init__(
        self,
        models: pathlib.Path,
        on_final: Callable[[Segment], None],
        on_partial: Callable[[str, str], None],
        threads: int = 2,
    ):
        self._models = models
        self._on_final = on_final
        self._on_partial = on_partial
        asr = models / _ASR
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(asr / "encoder.int8.onnx"),
            decoder=str(asr / "decoder.int8.onnx"),
            joiner=str(asr / "joiner.int8.onnx"),
            tokens=str(asr / "tokens.txt"),
            num_threads=threads,
            model_type="nemo_transducer",
        )
        self._queue: queue.Queue[tuple[str, np.ndarray] | None] = queue.Queue()
        self._channels: dict[str, _Channel] = {}
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def feed(self, speaker: str, samples: np.ndarray) -> None:
        self._queue.put((speaker, samples))

    def stop(self, timeout: float = 20) -> None:
        """Verarbeitet, was noch wartet, und beendet den Thread."""

        self._queue.put(None)
        self._thread.join(timeout)

    def _decode(self, samples: np.ndarray) -> str:
        stream = self._recognizer.create_stream()
        stream.accept_waveform(SAMPLE_RATE, samples)
        self._recognizer.decode_stream(stream)
        return stream.result.text.strip()

    def _emit_finished(self, channel: _Channel) -> None:
        for samples, age in channel.finished():
            self._on_partial(channel.speaker, "")
            if text := self._decode(samples):
                self._on_final(Segment(channel.speaker, text, age))

    def _run(self) -> None:
        last_partial = 0.0
        while (item := self._queue.get()) is not None:
            speaker, samples = item
            if speaker not in self._channels:
                self._channels[speaker] = _Channel(speaker, self._models / _VAD)
            channel = self._channels[speaker]
            channel.accept(samples)
            self._emit_finished(channel)
            # Vorschau nur, wenn der Rechner nicht hinterherhinkt.
            if self._queue.qsize() <= 2 and time.monotonic() - last_partial >= PARTIAL_EVERY:
                for running in self._channels.values():
                    if (audio := running.running()) is not None:
                        self._on_partial(running.speaker, self._decode(audio))
                last_partial = time.monotonic()
        for channel in self._channels.values():
            channel.finish()
            self._emit_finished(channel)
