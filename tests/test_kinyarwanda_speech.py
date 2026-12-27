import base64
import io
import wave

import httpx
import pytest

from currator.config import Settings
from currator.kinyarwanda import normalize_spoken_greeting, prepare_for_speech
from currator.speech import UpstreamFailure, currator_voice, transcribe_automatic


def test_split_greeting_is_repaired_without_rewriting_unrelated_speech():
    assert normalize_spoken_greeting("Muri aho neza witwa nde?") == "Muraho neza witwa nde?"
    assert normalize_spoken_greeting("Muri aho neza! Ukora iki?") == "Muraho neza! Ukora iki?"
    for phrase in ("Muri aho neza i Kigali?", "Muri aho?", "Niba muri aho neza", "Muraho."):
        assert normalize_spoken_greeting(phrase) == phrase


@pytest.mark.asyncio
async def test_single_voice_model_reads_both_languages(wav_clip):
    import json

    def handler(request):
        body = json.loads(request.content)
        assert request.url.path == "/v1beta/interactions"
        assert body["model"] == "gemini-3.8-flash-lite-tts"
        style = body["input"][0]["content"][0]["annotations"][0]["style"]
        assert "In English" in style and "friend chatting" in style
        assert "In Kinyarwanda" in style and "Read only the supplied words" in style
        assert body["generation_config"]["speech_config"] == [{"voice": "Zubenelgenubi"}]
        assert body["input"][0]["content"][0]["text"] in {"Muraho neza!", "Hi there!"}
        return httpx.Response(200, json={"steps": [{
            "type": "model_output",
            "content": [{"type": "audio", "data": base64.b64encode(wav_clip).decode()}],
        }]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        for text in ("Muraho neza!", "Hi there!"):
            assert (await currator_voice(text, Settings(gemini_api_key="test"), client)).startswith(
                "data:audio/wav;base64,"
            )


def test_speech_punctuation_preserves_elision_and_question_intonation():
    assert prepare_for_speech("Yego , ndabyumva; ni iby’u Rwanda. Urumva ??") == (
        "Yego, ndabyumva. ni iby'u Rwanda. Urumva?"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("detected", "pindo", "expected"),
    [
        ("rw", "Nagiye i Kigali.", ("Nagiye i Kigali.", False)),
        ("rw", "Sinagiye i Kigali.", ("Sinagiye i Kigali.", True)),
        ("rw", None, ("Nagiye i Kigali.", False)),
        ("mixed", None, ("Nagiye i Kigali.", False)),
        ("en", None, ("Nagiye i Kigali.", False)),
        ("other", None, ("Nagiye i Kigali.", True)),
    ],
)
async def test_auto_speech_uses_specialist_and_flags_disagreement(detected, pindo, expected):
    hits = []

    def handler(request):
        hits.append(request.url.host)
        if request.url.host == "api.pindo.io":
            return httpx.Response(200, json={"text": pindo}) if pindo else httpx.Response(503)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{
            "text": f'{{"text":"Nagiye i Kigali.","language":"{detected}","unclear":false}}',
        }]}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await transcribe_automatic(
            b"sample", "audio/webm", "audio/webm", Settings(gemini_api_key="test"), client,
        )
    assert result == (*expected, detected)
    assert ("api.pindo.io" in hits) == (detected == "rw")


async def voice_with_clips(clips):
    def handler(_):
        return httpx.Response(200, json={"steps": [
            {"type": "model_output", "content": [{"type": "audio", "data": clip}]}
            for clip in clips
        ]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await currator_voice("Muraho!", Settings(gemini_api_key="test"), client)


@pytest.mark.asyncio
async def test_all_clips_are_heard_in_order(wav_clip):
    second = wav_clip[:-2] + b"\x01\x04"
    url = await voice_with_clips([base64.b64encode(x).decode() for x in (wav_clip, second)])
    with wave.open(io.BytesIO(base64.b64decode(url.split(",")[1]))) as audio:
        assert audio.getnframes() == 6400
        assert audio.readframes(6400) == wav_clip[44:] + second[44:]


@pytest.mark.asyncio
async def test_bad_clip_never_yields_partial_voice(wav_clip):
    valid = base64.b64encode(wav_clip).decode()
    invalid = ["!", "UklGRg==", base64.b64encode(wav_clip[:-1]).decode(), None, ""]
    for clips in ([], *([bad, valid] for bad in invalid)):
        with pytest.raises(UpstreamFailure):
            await voice_with_clips(clips)
