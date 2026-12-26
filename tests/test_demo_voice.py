"""Presentation audio is exact-match, bounded, synthetic and available during outages."""
import base64

import httpx
import pytest
from fastapi.testclient import TestClient

from currator import main
from currator.audio import pcm_parts
from currator.config import Settings
from currator.demo_voice import DEMO_CLIPS

# Changes to these sentences require a matching new synthetic clip.
LINES = {
    "rw": [
        "Muraho neza! Nitwa Nshuti.",
        "Imurikagurisha ribera mu cyumba cya mbere ibumoso.",
        "Baza umukozi uri aho bakirira abantu. Arakuyobora.",
    ],
    "en": [
        "From reception, turn left. The exhibition is in the first room.",
        "Ask the person at the reception desk. They can show you the way.",
    ],
}


@pytest.mark.parametrize("mode", ["live", "rehearsal"])
def test_prepared_lines_need_no_speech_provider(monkeypatch, mode):
    monkeypatch.setattr(main, "settings", Settings(
        mode=mode, gemini_api_key="synthetic" if mode == "live" else "",
    ))

    async def offline(*args, **kwargs):
        pytest.fail("A provider was contacted for fixed presentation audio")

    monkeypatch.setattr(httpx.AsyncClient, "send", offline)
    with TestClient(main.app) as client:
        status = client.get("/api/status").json()
        for lang, lines in LINES.items():
            assert set(status["prepared_speech"][lang]) == set(lines)
            for text in lines:
                r = client.post("/api/speech/synthesize", json={
                    "language": lang, "text": text, "use_prepared_voice": True,
                    "allow_pindo_voice": True,
                })
                assert r.status_code == 200
                assert r.json()["provider"] == "prepared"
                clip = r.json()["audio_url"]
                assert clip == DEMO_CLIPS[lang][text]
                data = base64.b64decode(clip.split(",")[1], validate=True)
                params, frames = pcm_parts(data)
                assert params == (1, 2, 24000)
                assert 1 < len(frames) / 48000 < 8


def test_prepared_voice_does_not_match_partial_text_wrong_language_or_mock(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(mode="rehearsal"))
    with TestClient(main.app) as client:
        for lang, text in (("rw", LINES["rw"][0] + " More."), ("en", LINES["rw"][0])):
            r = client.post("/api/speech/synthesize", json={
                "text": text, "language": lang, "use_prepared_voice": True,
            })
            assert r.json()["audio_url"] is None
        monkeypatch.setattr(main, "settings", Settings(mode="mock"))
        assert client.get("/api/status").json()["prepared_speech"] == {}
        r = client.post("/api/speech/synthesize", json={
            "text": LINES["rw"][0], "language": "rw", "use_prepared_voice": True,
        })
        assert r.json()["provider"] == "mock"
        assert r.json()["audio_url"] is None
