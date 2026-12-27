"""Public, synthetic presentation lines. Never cache a visitor's speech here."""
from __future__ import annotations

import base64
from hashlib import sha256
from pathlib import Path

from .audio import valid_recording
from .rehearsal import LIVE_CAPABILITIES, REPLIES, VENUE


def _load_clips() -> dict[str, dict[str, str]]:
    folder = Path(__file__).with_name("demo_audio")
    clips = {"rw": {}, "en": {}}
    for lang in clips:
        phrases = {
            "name": REPLIES[lang]["name"], "hello": REPLIES[lang]["hello"],
            "room": VENUE[lang]["exhibition"], "help": VENUE[lang]["help"],
        }
        if lang == "rw":
            phrases["thanks"] = REPLIES[lang]["thanks"]
            phrases["can"] = LIVE_CAPABILITIES[lang]
        for label, text in phrases.items():
            try:
                raw = (folder / f"{label}-{lang}.wav").read_bytes()
            except OSError:
                continue  # Missing assets must not take down the online voices.
            if valid_recording(raw, "audio/wav"):
                clips[lang][text] = "data:audio/wav;base64," + base64.b64encode(raw).decode()
    return clips


DEMO_CLIPS = _load_clips()

# Only fixed public sentences get a cacheable URL. No visitor text or generated answers.
CLIP_URLS = {"rw": {}, "en": {}}
CLIP_BYTES: dict[str, bytes] = {}
for language, entries in DEMO_CLIPS.items():
    for sentence, uri in entries.items():
        data = base64.b64decode(uri.split(",", 1)[1], validate=True)
        code = sha256(data).hexdigest()[:24]
        CLIP_BYTES[code] = data
        CLIP_URLS[language][sentence] = f"/api/speech/prepared/{code}"
