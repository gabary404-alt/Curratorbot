"""Public, synthetic presentation lines. Never cache a visitor's speech here."""
from __future__ import annotations

import base64
from pathlib import Path

from .audio import valid_recording
from .rehearsal import REPLIES, VENUE


def _load_clips() -> dict[str, dict[str, str]]:
    folder = Path(__file__).with_name("demo_audio")
    clips = {"rw": {}, "en": {}}
    for lang in clips:
        phrases = {"room": VENUE[lang]["exhibition"], "help": VENUE[lang]["help"]}
        if lang == "rw":
            phrases["name"] = REPLIES["rw"]["name"]
        for label, text in phrases.items():
            try:
                raw = (folder / f"{label}-{lang}.wav").read_bytes()
            except OSError:
                continue  # Missing assets must not take down the online voices.
            if valid_recording(raw, "audio/wav"):
                clips[lang][text] = "data:audio/wav;base64," + base64.b64encode(raw).decode()
    return clips


DEMO_CLIPS = _load_clips()
