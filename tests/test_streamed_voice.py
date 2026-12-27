import base64
import json

import httpx
import pytest

from currator import speech
from currator.config import Settings

SETTINGS = Settings(gemini_api_key="test")
TEXT = "Muraho neza! How are you?"
PCM = b"\x00\x10" * 3200
COMPLETED = b'data: {"event_type":"interaction.completed"}\n\n'


def audio_event(pcm, **overrides):
    delta = {
        "type": "audio", "mime_type": "audio/l16", "sample_rate": 24000,
        "channels": 1, "data": base64.b64encode(pcm).decode(), **overrides,
    }
    event = {"event_type": "step.delta", "delta": delta}
    return f"data: {json.dumps(event)}\n\n".encode()


def event_response(**kwargs):
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, **kwargs)


@pytest.mark.asyncio
async def test_pcm_is_yielded_before_completion_and_keeps_every_frame():
    requested_completion = False
    leading_quiet = b"\x00\x00" * 32
    final_pcm = b"\x00\x20" * 17

    class EventStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield audio_event(leading_quiet)
            first_audio = audio_event(PCM)
            yield first_audio[:100]
            yield first_audio[100:]
            yield audio_event(final_pcm)
            nonlocal requested_completion
            requested_completion = True
            yield COMPLETED

    transport = httpx.MockTransport(lambda _: event_response(stream=EventStream()))
    async with httpx.AsyncClient(transport=transport) as client:
        frames = speech.stream_voice(TEXT, SETTINGS, client)
        first = await anext(frames)
        assert not requested_completion
        rest = [frame async for frame in frames]
    assert requested_completion
    assert first + b"".join(rest) == leading_quiet + PCM + final_pcm


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [
    b"data: {\n\n",
    audio_event(PCM, data="!") + COMPLETED,
    audio_event(PCM, sample_rate=16000) + COMPLETED,
    audio_event(PCM),
    audio_event(bytes(len(PCM))) + COMPLETED,
], ids=["malformed-json", "bad-base64", "wrong-rate", "truncated", "silent"])
async def test_invalid_event_stream_fails(body):
    transport = httpx.MockTransport(lambda _: event_response(content=body))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(speech.UpstreamFailure):
            async for _ in speech.stream_voice(TEXT, SETTINGS, client):
                pass


@pytest.mark.asyncio
async def test_stream_rejects_excess_cumulative_pcm(monkeypatch):
    monkeypatch.setattr(speech, "MAX_VOICE_BASE64", 16)
    body = audio_event(PCM[:8]) * 2 + COMPLETED
    transport = httpx.MockTransport(lambda _: event_response(content=body))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(speech.UpstreamFailure):
            await anext(speech.stream_voice(TEXT, SETTINGS, client))


@pytest.mark.asyncio
async def test_stream_quota_rejection_does_not_retry():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(429)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(speech.VoiceRateLimited):
            await anext(speech.stream_voice(TEXT, SETTINGS, client))
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_stream_rejection_uses_same_text_and_voice_for_wav(wav_clip):
    requests = []
    clip = base64.b64encode(wav_clip).decode()

    def handler(request):
        requests.append(json.loads(request.content))
        if requests[-1].get("stream"):
            return httpx.Response(400)
        return httpx.Response(200, json={"steps": [{
            "type": "model_output", "content": [{"type": "audio", "data": clip}],
        }]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        frames = [frame async for frame in speech.stream_voice(TEXT, SETTINGS, client)]
    assert frames == [f"data:audio/wav;base64,{clip}"]
    streamed, normal = requests
    assert streamed == {**normal, "stream": True}
    assert normal["generation_config"]["speech_config"] == [{"voice": "Zubenelgenubi"}]
    content = normal["input"][0]["content"][0]
    assert content["text"] == TEXT
    style = content["annotations"][0]["style"]
    assert "Speak casually" in style
    assert "chatting with one friend" in style
    assert "pronounce Kinyarwanda names and vowel sounds carefully" in style
    assert "native tones, vowel lengths and consonant clusters" in style
