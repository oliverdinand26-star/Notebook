"""Tonquellen: Mikrofon (ich) und Systemton (Gegenueber) als getrennte Kanaele."""

from __future__ import annotations

import pathlib
import sys
import threading
import time
import wave
from collections.abc import Callable

import numpy as np

SAMPLE_RATE = 16_000
BLOCK = 1_600  # 0,1 s

ME = "Ich"
OTHER = "Gegenüber"

Sink = Callable[[str, np.ndarray], None]
OnError = Callable[[str, str | None], None]


def _init_com() -> None:
    """Windows-Audio braucht COM in jedem Thread; soundcard macht das nur beim Import."""

    if sys.platform == "win32":
        import ctypes

        ctypes.windll.ole32.CoInitializeEx(None, 0)


def list_devices() -> dict[str, list[dict]]:
    _init_com()
    import soundcard

    def describe(devices, default_id):
        return [{"id": str(d.id), "name": d.name, "standard": str(d.id).startswith(str(default_id))} for d in devices]

    # Der Systemton wird ueber das "Loopback"-Gegenstueck der Ausgabe aufgenommen. Dessen Kennung
    # ist unter Windows die der Ausgabe selbst, unter Linux haengt noch ".monitor" daran.
    loopbacks = [d for d in soundcard.all_microphones(include_loopback=True) if d.isloopback]
    return {
        "mikrofone": describe(soundcard.all_microphones(), soundcard.default_microphone().id),
        "ausgaben": describe(loopbacks, soundcard.default_speaker().id),
    }


class LiveSource:
    """Nimmt Mikrofon und Systemton parallel auf. Gespeichert wird kein Ton."""

    def __init__(self, microphone_id: str, speaker_id: str, sink: Sink, on_error: OnError):
        self._sink = sink
        self._on_error = on_error
        self._stop = threading.Event()
        self._threads = [
            threading.Thread(target=self._capture, args=(ME, microphone_id, False), daemon=True),
            threading.Thread(target=self._capture, args=(OTHER, speaker_id, True), daemon=True),
        ]

    def start(self) -> None:
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=3)

    def _capture(self, channel: str, device_id: str, loopback: bool) -> None:
        _init_com()
        import soundcard

        while not self._stop.is_set():
            try:
                device = soundcard.get_microphone(device_id, include_loopback=loopback)
                with device.recorder(samplerate=SAMPLE_RATE, blocksize=BLOCK) as recorder:
                    self._on_error(channel, None)
                    while not self._stop.is_set():
                        self._sink(channel, recorder.record(numframes=BLOCK).mean(axis=1))
            except Exception as exc:  # noqa: BLE001 - soundcard wirft je nach Geraet Verschiedenes
                # Z. B. Headset abgezogen: melden und weiter versuchen, das Interview laeuft ja.
                self._on_error(channel, str(exc) or type(exc).__name__)
                self._stop.wait(2)


class WavSource:
    """Spielt eine Stereo-WAV (links ich, rechts Gegenueber) in Echtzeit ein, zum Testen."""

    def __init__(self, path: pathlib.Path, sink: Sink, on_end: Callable[[], None]):
        self._audio = read_stereo_wav(path)
        self._sink = sink
        self._on_end = on_end
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._play, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=3)

    def _play(self) -> None:
        begin = time.monotonic()
        for offset in range(0, len(self._audio), BLOCK):
            block = self._audio[offset : offset + BLOCK]
            self._sink(ME, block[:, 0].copy())
            self._sink(OTHER, block[:, 1].copy())
            if self._stop.wait(max(0.0, begin + (offset + BLOCK) / SAMPLE_RATE - time.monotonic())):
                return
        self._on_end()


def read_stereo_wav(path: pathlib.Path) -> np.ndarray:
    with wave.open(str(path)) as file:
        if (file.getnchannels(), file.getsampwidth(), file.getframerate()) != (2, 2, SAMPLE_RATE):
            raise ValueError("Erwartet wird eine Stereo-WAV mit 16 kHz und 16 Bit.")
        raw = file.readframes(file.getnframes())
    return np.frombuffer(raw, "<i2").reshape(-1, 2).astype(np.float32) / 32768
