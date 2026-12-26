import base64
import json
from contextlib import asynccontextmanager

import httpx
import pytest

from currator import main
from currator.config import Settings
from currator.models import ChatResponse
from currator.speech import PindoSpeech, UpstreamFailure

PINDO_URL = "https://api.pindo.io/ai/tts/rw/public"
MEDIA_URL = "https://pindo-ai-api-generated.s3.af-south-1.amazonaws.com/voice.wav"


@pytest.fixture
def voice_session(monkeypatch, wav_clip):
    @asynccontextmanager
    async def session(*, mode="live", key="synthetic-key", location=MEDIA_URL, media=wav_clip):
        calls = []

        def upstream(request):
            calls.append(request)
            if request.url.host == "generativelanguage.googleapis.com":
                assert request.method == "POST" and request.url.path == "/v1beta/interactions"
                return httpx.Response(403)
            if str(request.url) == PINDO_URL:
                assert request.method == "POST" and "authorization" not in request.headers
                return httpx.Response(200, json={"data": {"generated_audio_url": location}})
            assert str(request.url) == MEDIA_URL and request.method == "GET"
            assert "authorization" not in request.headers
            assert "x-goog-api-key" not in request.headers
            return httpx.Response(200, content=media)

        settings = Settings(mode=mode, gemini_api_key=key, pindo_token="", enable_motion=False,
                            robot_transport="mock")
        monkeypatch.setattr(main, "settings", settings)
        monkeypatch.setattr(main, "HOSTED", False)
        monkeypatch.setattr(main.app.state, "greeting_audio", {}, raising=False)
        monkeypatch.setattr(main.app.state, "greeting_locks", {}, raising=False)
        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as providers,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                              base_url="http://testserver") as client,
        ):
            monkeypatch.setattr(main.app.state, "client", providers, raising=False)
            yield client, calls

    return session


@pytest.mark.asyncio
@pytest.mark.parametrize(("language", "allowed", "pindo"), [
    ("rw", True, True), ("rw", False, False), ("en", True, False),
])
async def test_corrupt_clip_recovery_honors_language_and_permission(
    voice_session, language, allowed, pindo,
):
    async with voice_session() as (client, calls):
        response = await client.post("/api/speech/synthesize", json={
            "text": "Muraho!", "language": language, "allow_pindo_voice": allowed,
            "prefer_pindo_voice": True,
        })
    if pindo:
        assert response.json()["provider"] == "pindo"
        assert [str(req.url) for req in calls] == [PINDO_URL, MEDIA_URL]
    else:
        assert response.status_code == 503
        assert [req.url.host for req in calls] == ["generativelanguage.googleapis.com"]


@pytest.mark.asyncio
async def test_opted_in_kinyarwanda_synthesis_falls_back_to_public_pindo(voice_session, wav_clip):
    async with voice_session() as (client, calls):
        response = await client.post("/api/speech/synthesize", json={
            "text": "Muraho!", "language": "rw", "allow_pindo_voice": True,
        })
    assert response.status_code == 200
    audio = "data:audio/wav;base64," + base64.b64encode(wav_clip).decode("ascii")
    assert response.json() == {"audio_url": audio, "provider": "pindo", "simulated": False}
    assert [request.url.host for request in calls] == [
        "generativelanguage.googleapis.com", "api.pindo.io", httpx.URL(MEDIA_URL).host,
    ]
    assert json.loads(calls[1].content) == {"text": "Muraho!", "speech_rate": 0.96}


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "options", "status", "calls_expected"), [
    ("live", {"language": "rw"}, 503, 1),
    ("live", {"language": "en", "allow_pindo_voice": True}, 503, 1),
    ("mock", {"language": "rw", "allow_pindo_voice": True}, 200, 0),
])
async def test_pindo_is_not_used_outside_opted_in_kinyarwanda(
    voice_session, mode, options, status, calls_expected,
):
    async with voice_session(mode=mode) as (client, calls):
        response = await client.post("/api/speech/synthesize", json={"text": "Muraho!", **options})
    assert response.status_code == status
    assert [request.url.host for request in calls] == [
        "generativelanguage.googleapis.com",
    ] * calls_expected
    if mode == "mock":
        assert response.json() == {"audio_url": None, "provider": "mock", "simulated": True}


@pytest.mark.asyncio
@pytest.mark.parametrize(("location", "error", "requests"), [
    ("https://unapproved.example/voice.wav", "No valid Pindo audio location", [PINDO_URL]),
    (MEDIA_URL, "Pindo voice is unavailable", [PINDO_URL, MEDIA_URL]),
])
async def test_pindo_voice_rejects_unsafe_location_and_invalid_media(
    voice_session, location, error, requests,
):
    async with voice_session(key="", location=location, media=b"invalid audio") as (_, calls):
        with pytest.raises(UpstreamFailure, match=error):
            await PindoSpeech(main.settings, main.app.state.client).voice("Muraho!")
    assert [str(request.url) for request in calls] == requests


@pytest.mark.asyncio
async def test_long_chat_voice_requires_segmentation_for_pindo(voice_session, monkeypatch):
    first = "Muraho neza, reka dusubize iki kibazo dutuje."
    remaining = "Dufite byinshi byo kuganiraho muri iki kiganiro. " * 20
    reply = first + " " + remaining.strip()

    async def answer_chat(*_):
        return ChatResponse(reply=reply, language="rw")

    monkeypatch.setattr(main, "answer_chat", answer_chat)
    async with voice_session(mode="rehearsal", key="") as (client, calls):
        body = {"text": "Mbwira byinshi", "language": "rw", "include_audio": True}
        default = await client.post("/api/chat", json=body)
        assert default.status_code == 200
        assert default.json()["audio_url"] is None and default.json()["audio_error"] is None

        opted_in = {**body, "allow_pindo_voice": True}
        full = await client.post("/api/chat", json=opted_in)
        assert full.status_code == 200 and full.json()["reply"] == reply
        assert full.json()["audio_url"] is None and full.json()["audio_error"]
        assert not calls

        segmented = await client.post("/api/chat", json={**opted_in, "segmented_audio": True})
    assert segmented.status_code == 200
    result = segmented.json()
    assert result["voice_provider"] == "pindo" and result["audio_url"].startswith("data:audio/wav;")
    assert result["remaining_speech"] == remaining.strip()
    assert [str(request.url) for request in calls] == [PINDO_URL, MEDIA_URL]
    assert json.loads(calls[0].content)["text"] == first
