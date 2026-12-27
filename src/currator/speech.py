"""Pindo and Gemini speech recognition, plus Currator's shared voice."""
from __future__ import annotations

import asyncio
import base64
import json
from typing import Literal
from urllib.parse import urljoin, urlsplit

import httpx
from pydantic import BaseModel

from .audio import MAX_VOICE_BASE64, valid_recording, voice_url
from .config import Settings
from .gemini_http import failure_message, generate, logger
from .kinyarwanda import (
    LISTENING_GUIDANCE,
    normalize_spoken_greeting,
    prepare_for_speech,
    recognition_disagrees,
)

PINDO_ROOT = "https://api.pindo.io/ai"
ALLOWED_MEDIA_HOSTS = {
    "api.pindo.io",
    "pindo-ai-api-generated.s3.af-south-1.amazonaws.com",
}


class UpstreamFailure(RuntimeError):
    pass


class VoiceRateLimited(UpstreamFailure):
    """A separate quota from Gemini text and speech recognition."""



class DetectedSpeech(BaseModel):
    text: str
    language: Literal["rw", "en", "mixed", "other"]
    unclear: bool


async def _detect(
    raw: bytes, mime: str, settings: Settings, client: httpx.AsyncClient,
) -> DetectedSpeech:
    try:
        result = await asyncio.wait_for(
            transcribe_english_gemini(raw, mime, settings, client, automatic=True), 16,
        )
        return DetectedSpeech.model_validate_json(result)
    except (ValueError, TimeoutError) as exc:
        raise UpstreamFailure("Speech detection couldn't verify the recording. Try again.") from exc


async def transcribe_rw(
    raw: bytes, mime: str, gemini_mime: str, settings: Settings, client: httpx.AsyncClient,
) -> tuple[str, bool, str]:
    fallback = settings.mode == "live" and bool(settings.gemini_api_key)
    try:
        transcript = await asyncio.wait_for(
            PindoSpeech(settings, client).transcribe(raw, mime), 12 if fallback else 32,
        )
        if transcript or not fallback:
            return transcript, False, "rw"
    except (TimeoutError, UpstreamFailure) as exc:
        if not fallback:
            if isinstance(exc, TimeoutError):
                raise UpstreamFailure("Kinyarwanda recognition timed out. Try again.") from exc
            raise
    detected = await _detect(raw, gemini_mime, settings, client)
    confirm = detected.unclear or detected.language not in {"rw", "mixed"}
    return detected.text.strip(), confirm, detected.language


async def transcribe_automatic(
    raw: bytes, mime: str, gemini_mime: str, settings: Settings, client: httpx.AsyncClient,
    *, prefer_rw: bool = False,
) -> tuple[str, bool, str]:
    async def recognize_rw(timeout: float):
        try:
            return await asyncio.wait_for(
                PindoSpeech(settings, client).transcribe(raw, mime), timeout,
            )
        except (TimeoutError, UpstreamFailure):
            return None

    # Reuse any in-flight specialist request if language detection fails.
    parallel = asyncio.create_task(recognize_rw(12)) if prefer_rw else None
    try:
        try:
            detected = await _detect(raw, gemini_mime, settings, client)
        except UpstreamFailure:
            specialist = await parallel if parallel else await recognize_rw(12)
            if specialist:
                return specialist, False, "rw"
            raise
        original = detected.text.strip()
        if detected.language != "rw":
            return original, detected.unclear or detected.language == "other", detected.language
        if parallel is not None:
            try:
                specialist = await asyncio.wait_for(parallel, 3)
            except TimeoutError:
                specialist = None
        else:
            specialist = await recognize_rw(3)
    finally:
        if parallel is not None and not parallel.done():
            parallel.cancel()
            await asyncio.gather(parallel, return_exceptions=True)
    if not specialist:
        return original, detected.unclear, detected.language
    # An empty primary result cannot corroborate the specialist. Offer a review
    # rather than losing the words or automatically acting on possible silence.
    review = not original or detected.unclear or recognition_disagrees(original, specialist)
    return specialist, review, "rw"


VOICE_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"


def voice_payload(text: str) -> dict:
    """Keep text, speaker and pronunciation guidance identical across transports."""
    return {
        "model": "gemini-3.8-flash-lite-tts",
        "store": False,
        "input": [{"type": "user_input", "content": [{
            "type": "text",
            "text": prepare_for_speech(text),
            "annotations": [{
                "type": "speech_metadata",
                "style": (
                    "In English, sound like a friend chatting one on one. Speak casually "
                    "with a warm, easy pace, varied intonation and short natural pauses. "
                    "Avoid a mechanical rhythm or announcer delivery. "
                    "In Kinyarwanda, speak warmly, as if chatting with one friend. "
                    "Use the natural rhythm of the language, breathe at punctuation, "
                    "and pronounce Kinyarwanda names and vowel sounds carefully. "
                    "Keep the native tones, vowel lengths and consonant clusters clear, "
                    "including the first and last syllables. Let the emphasis vary gently. "
                    "Read only the supplied words."
                ),
            }],
        }]}],
        "response_format": {"type": "audio"},
        "generation_config": {
            "speech_config": [{"voice": "Zubenelgenubi"}],
        },
    }


async def currator_voice(text: str, settings: Settings, client: httpx.AsyncClient) -> str:
    """Speak the supplied text using the same Gemini voice in both languages."""
    try:
        payload = voice_payload(text)
        for attempt in range(2):
            response = await client.post(
                VOICE_ENDPOINT,
                headers={"x-goog-api-key": settings.gemini_api_key},
                json=payload, timeout=28,
            )
            # Retry only an explicit transient rejection. A lost response may
            # already have consumed quota. The caller's latency budget still applies.
            if attempt or response.status_code not in {500, 502, 503, 504}:
                break
            await asyncio.sleep(0.35)
        if response.status_code == 429:
            raise VoiceRateLimited("The online voice is busy. Try again shortly.")
        response.raise_for_status()
        clips = [
            item["data"] for step in response.json()["steps"]
            if step["type"] == "model_output"
            for item in step["content"] if item["type"] == "audio"
        ]
        return voice_url(clips)
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        raise UpstreamFailure("I couldn't load the audio. Your reply is still in chat.") from exc


async def stream_voice(text: str, settings: Settings, client: httpx.AsyncClient):
    """Yield 24 kHz mono, signed little-endian PCM from Gemini's speech stream.

    Keep leading quiet samples for natural articulation, but wait for some sound
    before declaring this voice ready. Only a terminal success commits the clip.
    """
    payload = {**voice_payload(text), "stream": True}
    try:
        for attempt in range(2):
            async with client.stream(
                "POST", VOICE_ENDPOINT, headers={"x-goog-api-key": settings.gemini_api_key},
                json=payload, timeout=28,
            ) as response:
                if response.status_code == 429:
                    raise VoiceRateLimited("The online voice is busy. Try again shortly.")
                if response.status_code in {400, 415, 422}:
                    # A model that rejects streaming can still accept the original WAV request.
                    break
                if not attempt and response.status_code in {500, 502, 503, 504}:
                    await asyncio.sleep(0.35)
                    continue
                response.raise_for_status()
                if not response.headers.get("content-type", "").startswith("text/event-stream"):
                    raise ValueError("Missing speech event stream")
                async for frame in _pcm_frames(response):
                    yield frame
                return
        yield await currator_voice(text, settings, client)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise UpstreamFailure("Speech was interrupted. Your reply is still in chat.") from exc


async def _pcm_frames(response: httpx.Response):
    pending = bytearray()
    total = 0
    voiced = False
    async for line in response.aiter_lines():
        if not line.startswith("data:"):
            continue
        if len(line) > MAX_VOICE_BASE64 + 4096:
            raise ValueError("Oversized audio event")
        event = json.loads(line[5:])
        kind = event["event_type"]
        if kind == "interaction.completed":
            if not voiced:
                raise ValueError("Empty speech")
            if pending:
                yield bytes(pending)
            return
        if kind in {"interaction.failed", "interaction.cancelled", "error"}:
            raise ValueError("Speech failed")
        if kind != "step.delta":
            continue
        delta = event["delta"]
        if delta["type"] != "audio":
            continue
        if (delta.get("mime_type") != "audio/l16" or delta.get("channels") != 1
                or delta.get("sample_rate") != 24000):
            raise ValueError("Unexpected speech encoding")
        pcm = base64.b64decode(delta["data"], validate=True)
        total += len(pcm)
        if len(pcm) % 2 or pcm.startswith(b"RIFF") or total > MAX_VOICE_BASE64 * 3 // 4:
            raise ValueError("Invalid PCM")
        pending.extend(pcm)
        # First buffer ~120 ms. Keep a little headroom for uneven network delivery.
        if not voiced:
            voiced = any(abs(sample) > 32 for sample in memoryview(pcm).cast("h"))
        if voiced and len(pending) >= 5760:
            yield bytes(pending)
            pending.clear()
    raise ValueError("Incomplete speech")


def _read_data(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise UpstreamFailure("Unexpected Pindo response format")
    if payload.get("status") == "error" or payload.get("error"):
        raise UpstreamFailure("Pindo returned an error")
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise UpstreamFailure("Unexpected Pindo response format")
    return data


def safe_audio_url(value: str | None, base_url: str) -> str | None:
    """Only expose validated HTTPS media locations; reject private/unknown hosts."""
    if not isinstance(value, str) or not value or "\\" in value:
        return None
    try:
        reference = urlsplit(value)
        if reference.scheme:
            url = value
        elif reference.netloc or value.startswith("//") or not base_url:
            return None
        else:
            url = urljoin(base_url.rstrip("/") + "/", value.lstrip("/"))
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.username is not None
            or parts.password is not None
            or parts.port not in (None, 443)
            or parts.hostname not in ALLOWED_MEDIA_HOSTS
        ):
            return None
    except ValueError:
        return None
    return url


class PindoSpeech:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.settings = settings
        self.client = client

    def endpoint(self, kind: str, lang: str) -> str:
        suffix = "" if self.settings.pindo_token else "/public"
        return f"{PINDO_ROOT}/{kind}/{lang}{suffix}"

    @property
    def headers(self) -> dict[str, str]:
        return (
            {"Authorization": f"Bearer {self.settings.pindo_token}"}
            if self.settings.pindo_token
            else {}
        )

    async def transcribe(self, raw: bytes, mime: str) -> str:
        suffix = {"audio/wav": "wav", "audio/x-wav": "wav",
                  "audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/ogg": "ogg",
                  "audio/flac": "flac", "audio/mp4": "mp4",
                  "audio/m4a": "m4a", "audio/x-m4a": "m4a"}.get(mime, "webm")
        try:
            resp = await self.client.post(
                self.endpoint("stt", "rw"),
                headers=self.headers,
                files={"audio": (f"recording.{suffix}", raw, mime)},
                timeout=30,
            )
            resp.raise_for_status()
            transcript = _read_data(resp.json()).get("text")
            if not isinstance(transcript, str):
                return ""
            return normalize_spoken_greeting(transcript.strip())
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                raise UpstreamFailure("Pindo rate limit reached. Try again shortly.") from exc
            raise UpstreamFailure("Pindo service unavailable") from exc
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise UpstreamFailure("Kinyarwanda speech recognition unavailable") from exc

    async def voice(self, text: str) -> str:
        """Fetch only a validated media URL, without sending the API token to storage."""
        if len(prepare_for_speech(text)) > 800:
            raise UpstreamFailure("Use segmented playback for long Pindo replies.")
        url = await self.speak(text)
        if not url:
            raise UpstreamFailure("No valid Pindo audio location.")
        try:
            data = bytearray()
            async with self.client.stream("GET", url, follow_redirects=False, timeout=8) as res:
                res.raise_for_status()
                async for chunk in res.aiter_bytes(65536):
                    if len(data) + len(chunk) > MAX_VOICE_BASE64 * 3 // 4:
                        raise ValueError("Oversized speech")
                    data.extend(chunk)
            if not valid_recording(bytes(data), "audio/wav"):
                raise ValueError("Invalid speech")
            return "data:audio/wav;base64," + base64.b64encode(data).decode("ascii")
        except (httpx.HTTPError, ValueError) as exc:
            raise UpstreamFailure("Pindo voice is unavailable. Please try again.") from exc

    async def speak(self, text: str) -> str | None:
        body: dict[str, str | float] = {
            "text": prepare_for_speech(text)[:800],
            "speech_rate": 0.96 if self.settings.mode == "live" else 1.0,
        }
        if self.settings.pindo_token:
            body["lang"] = "rw"
        try:
            for attempt in range(2):
                resp = await self.client.post(
                    self.endpoint("tts", "rw"), headers=self.headers, json=body, timeout=28,
                )
                if resp.status_code not in {500, 502, 503, 504} or attempt == 1:
                    break
                await asyncio.sleep(0.5)
            resp.raise_for_status()
            raw_url = _read_data(resp.json()).get("generated_audio_url")
            return safe_audio_url(raw_url, self.settings.pindo_media_base_url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                raise UpstreamFailure("Pindo rate limit reached. Try again shortly.") from exc
            raise UpstreamFailure("Pindo service unavailable") from exc
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise UpstreamFailure("Kinyarwanda speech generation unavailable") from exc


async def transcribe_english_gemini(
    raw: bytes, mime: str, settings: Settings, client: httpx.AsyncClient,
    *, automatic: bool = False,
) -> str:
    """English ASR with Gemini's audio input; validated independently in live mode."""
    if not settings.gemini_api_key:
        raise UpstreamFailure("GEMINI_API_KEY not set")
    audio = base64.b64encode(raw).decode("ascii")
    endpoint = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent"
    )
    body = {
        "contents": [{"parts": [
            {"text": (
                LISTENING_GUIDANCE
                if automatic else
                "Transcribe this English speech verbatim. Return ONLY the transcript."
            )},
            {"inline_data": {"mime_type": mime, "data": audio}},
        ]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": 350},
    }
    if automatic:
        body["generationConfig"].update(
            responseMimeType="application/json",
            responseJsonSchema=DetectedSpeech.model_json_schema(),
        )
    if settings.gemini_model in {"gemini-3.1-flash-lite", "gemini-3.5-flash-lite"}:
        body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
    try:
        resp = await generate(
            client, endpoint, body=body, key=settings.gemini_api_key,
            operation="speech recognition", timeout=24,
        )
        candidates = resp.json().get("candidates", [])
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        return " ".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    except httpx.HTTPError as exc:
        raise UpstreamFailure(failure_message(exc, "speech recognition")) from exc
    except (KeyError, IndexError, ValueError, TypeError, AttributeError) as exc:
        logger.warning("Gemini speech unreadable response error=%s", type(exc).__name__)
        raise UpstreamFailure(
            "Gemini returned an unreadable transcript. Please try again."
        ) from exc
