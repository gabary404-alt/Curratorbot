"""Offline checks for recognition, retries and local configuration."""

import base64
import json

import httpx
import pytest

from currator import config
from currator.brain import GeminiBrain
from currator.config import Settings
from currator.rehearsal import quick_reply, rehearsal_reply
from currator.speech import UpstreamFailure, currator_voice, transcribe_automatic


def test_public_stt_split_greeting_does_not_hide_the_question():
    recognized = "Muri aho neza witwa nde?"
    assert "Nshuti" in rehearsal_reply(recognized, "rw")
    assert quick_reply(recognized, "auto") == quick_reply("Witwa nde?", "rw")
    assert quick_reply("Muri aho neza, Kigali ni iki?", "auto") is None


def test_development_key_is_local_only(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED")
    folder = tmp_path / "CurratorBot"
    folder.mkdir()
    (folder / ".env").write_text("GEMINI_API_KEY=local-test-value\n", encoding="utf-8-sig")
    assert config.development_key() == "local-test-value"
    assert "local-test-value" not in repr(Settings(gemini_api_key=config.development_key()))
    monkeypatch.setattr(config, "HOSTED", True)
    assert not config.development_key()
    monkeypatch.setattr(config, "HOSTED", False)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    assert not config.development_key()


@pytest.mark.asyncio
@pytest.mark.parametrize("hint", [False, True])
async def test_empty_rw_detection_still_consults_pindo_once(hint, wav_clip):
    calls = []

    def handler(req):
        calls.append(req.url.host)
        if req.url.host == "api.pindo.io":
            return httpx.Response(200, json={"text": "Witwa nde?"})
        verdict = json.dumps({"text": " ", "language": "rw", "unclear": False})
        candidate = {"content": {"parts": [{"text": verdict}]}}
        return httpx.Response(200, json={"candidates": [candidate]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await transcribe_automatic(
            wav_clip, "audio/wav", "audio/wav", Settings(gemini_api_key="test"), client,
            prefer_rw=hint,
        )
    assert result == ("Witwa nde?", True, "rw")
    assert calls.count("api.pindo.io") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("first", [503, 429, 403])
async def test_voice_retry_budget(first, wav_clip):
    calls = []

    def handler(req):
        calls.append(req.url.path)
        if len(calls) == 1:
            return httpx.Response(first)
        clip = {"type": "audio", "data": base64.b64encode(wav_clip).decode()}
        return httpx.Response(200, json={"steps": [{"type": "model_output", "content": [clip]}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        voice = currator_voice("Nitwa Nshuti.", Settings(gemini_api_key="test"), client)
        if first == 503:
            assert (await voice).startswith("data:audio/wav;base64,")
            assert len(calls) == 2
        else:
            with pytest.raises(UpstreamFailure):
                await voice
            assert len(calls) == 1


@pytest.mark.asyncio
async def test_alternate_model_403_does_not_misdiagnose_primary_key():
    statuses = iter([503, 403])
    transport = httpx.MockTransport(lambda _: httpx.Response(next(statuses)))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(UpstreamFailure, match="temporarily unavailable"):
            await GeminiBrain(Settings(gemini_api_key="test"), client).answer("Kigali", "rw", [])
