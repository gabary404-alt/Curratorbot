import base64
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from currator import main
from currator.config import Settings


@pytest.fixture
def app_client(monkeypatch):
    def start(handler, *, hosted=False, **overrides):
        defaults = {
            "mode": "live", "gemini_api_key": "fake-gemini-key", "pindo_token": "",
            "demo_password": "", "vosk_model_path": "", "robot_transport": "mock",
            "enable_motion": False,
        }
        monkeypatch.setattr(main, "HOSTED", hosted)
        monkeypatch.setattr(main, "settings", Settings(**(defaults | overrides)))
        async_client = httpx.AsyncClient
        monkeypatch.setattr(
            httpx, "AsyncClient",
            lambda **options: async_client(transport=httpx.MockTransport(handler), **options),
        )
        return TestClient(main.app)

    return start


def test_automatic_transcription_falls_back_to_pindo(app_client, wav_clip):
    providers = []

    def handler(request):
        providers.append(request.url.host)
        if request.url.host == "generativelanguage.googleapis.com":
            return httpx.Response(503)
        assert request.url.host == "api.pindo.io"
        return httpx.Response(200, json={"data": {"text": "Witwa nde?"}})

    with app_client(handler) as client:
        response = client.post("/api/speech/transcribe?language=auto", files={
            "audio": ("clip.wav", wav_clip, "audio/wav"),
        })
    assert response.status_code == 200, response.text
    assert response.json()["text"] == "Witwa nde?"
    assert response.json()["detected_language"] == "rw"
    assert set(providers) == {"generativelanguage.googleapis.com", "api.pindo.io"}


def test_manual_kinyarwanda_transcription_falls_back_to_structured_gemini(app_client, wav_clip):
    providers = []

    def handler(request):
        providers.append(request.url.host)
        if request.url.host == "api.pindo.io":
            return httpx.Response(503)
        assert request.url.host == "generativelanguage.googleapis.com"
        body = json.loads(request.content)
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        result = json.dumps({"text": "Witwa nde?", "language": "rw", "unclear": False})
        candidate = {"content": {"parts": [{"text": result}]}}
        return httpx.Response(200, json={"candidates": [candidate]})

    with app_client(handler) as client:
        response = client.post("/api/speech/transcribe?language=rw", files={
            "audio": ("clip.wav", wav_clip, "audio/wav"),
        })
    assert response.status_code == 200, response.text
    assert response.json()["text"] == "Witwa nde?"
    assert not response.json()["needs_confirmation"]
    assert providers == ["api.pindo.io", "generativelanguage.googleapis.com"]


def unexpected_provider(request):
    pytest.fail(f"Unexpected provider call to {request.url.host}{request.url.path}")


@pytest.mark.parametrize(("mode", "languages"), [
    ("rehearsal", ["rw"]), ("live", ["auto", "rw", "en"]),
])
def test_optional_vosk_failure_does_not_stop_startup(monkeypatch, app_client, mode, languages):
    def unavailable(path):
        assert path == "untested-model"
        raise RuntimeError("Vosk unavailable")

    monkeypatch.setattr(main, "LocalEnglishSpeech", unavailable)
    with app_client(unexpected_provider, mode=mode, vosk_model_path="untested-model") as client:
        response = client.get("/api/status")
        assert response.status_code == 200
        assert response.json()["speech_input"] == languages
        assert main.app.state.english is None


@pytest.mark.parametrize("path", ["/api/chat", "/api/speech/synthesize"])
def test_hosted_keyed_rehearsal_requires_configured_password(app_client, path):
    with app_client(unexpected_provider, mode="rehearsal", hosted=True) as client:
        response = client.post(path, json={"text": "Witwa nde?", "language": "rw"})
    assert response.status_code == 503
    assert "password" in response.json()["detail"].lower()


def test_hosted_keyed_rehearsal_accepts_only_correct_password(app_client, wav_clip):
    password = "synthetic-demo-secret"
    provider_calls = []

    def handler(request):
        provider_calls.append(request.url.path)
        assert request.url.path == "/v1beta/interactions"
        return httpx.Response(200, json={"steps": [{"type": "model_output", "content": [{
            "type": "audio", "data": base64.b64encode(wav_clip).decode("ascii"),
        }]}]})

    with app_client(handler, mode="rehearsal", hosted=True, demo_password=password) as client:
        for path in ("/api/chat", "/api/speech/synthesize"):
            body = {"text": "Witwa nde?", "language": "rw"}
            assert client.post(path, json=body).status_code == 401
            assert client.post(path, json=body, auth=("currator", "wrong")).status_code == 401
            assert client.post(path, json=body, auth=("currator", password)).status_code == 200
    assert provider_calls == ["/v1beta/interactions"]


@pytest.mark.parametrize("language", ["rw", "en", "auto"])
def test_malformed_audio_is_not_forwarded(app_client, language):
    with app_client(unexpected_provider) as client:
        response = client.post(f"/api/speech/transcribe?language={language}", files={
            "audio": ("clip.wav", b"not a WAV file", "audio/wav"),
        })
    assert response.status_code == 422, response.text


def test_silent_mislabeled_and_truncated_inputs_stay_local(app_client, wav_clip):
    with app_client(unexpected_provider) as client:
        for mime, data in [
            ("audio/wav", wav_clip[:44] + bytes(len(wav_clip) - 44)),
            ("audio/wav", wav_clip[:-1]),
            ("audio/webm", wav_clip),
            ("audio/ogg", b"OggS" + bytes(120)),
            ("audio/mp3", b"ID3" + bytes(120)),
            ("audio/flac", b"fLaC" + bytes(120)),
            ("audio/mp4", b"ftyp" + bytes(120)),
        ]:
            result = client.post("/api/speech/transcribe?language=auto", files={
                "audio": ("input", data, mime),
            })
            assert result.status_code == 422, mime
