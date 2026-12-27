"""Currator Bot web, audio, knowledge and isolated hardware API."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import secrets
import time
from contextlib import aclosing, asynccontextmanager, nullcontext
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode
from weakref import WeakValueDictionary

import httpx
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints

from .audio import pcm_voice_url, valid_recording
from .brain import GeminiBrain, mock_reply
from .config import HOSTED, Settings
from .demo_voice import CLIP_BYTES, CLIP_URLS, DEMO_CLIPS
from .english import LocalEnglishSpeech, RecordingTooLong
from .knowledge import (
    calendar_reply,
    cutoff_reply,
    definition_during_outage,
    explicit_news_request,
    look_up,
    needs_current_info,
    needs_wikipedia,
    news_lookup,
)
from .models import (
    ChatRequest,
    ChatResponse,
    Language,
    RobotCommand,
    RobotResult,
    SensorTelemetry,
    Source,
    TranscriptionResponse,
)
from .rehearsal import FIXED_VOICE_REPLIES, quick_reply, rehearsal_reply, short_answers, venue_reply
from .robot import RobotBridge
from .speech import (
    PindoSpeech,
    UpstreamFailure,
    VoiceRateLimited,
    currator_voice,
    stream_voice,
    transcribe_automatic,
    transcribe_english_gemini,
    transcribe_rw,
)

settings = Settings()
settings.validate()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(follow_redirects=False) as client:
        app.state.client = client
        app.state.robot = RobotBridge(settings)
        app.state.sessions = {}
        app.state.session_locks = WeakValueDictionary()
        app.state.greeting_audio = {}
        app.state.voice_retry_at = 0.0
        app.state.greeting_locks = {}
        app.state.english = None
        if settings.vosk_model_path and settings.mode != "mock":
            try:
                app.state.english = await asyncio.to_thread(
                    LocalEnglishSpeech, settings.vosk_model_path,
                )
            except (RuntimeError, OSError, ImportError):
                logger.warning("Offline English unavailable. Check Vosk model and FFmpeg setup.")
        receiver = (
            asyncio.create_task(app.state.robot.receive_serial())
            if settings.robot_transport == "serial" else None
        )
        try:
            yield
        finally:
            if receiver is not None:
                receiver.cancel()
                await asyncio.gather(receiver, return_exceptions=True)


def require_demo_access(
    credentials: HTTPBasicCredentials | None = Depends(HTTPBasic(auto_error=False)),
):
    if not HOSTED or settings.mode == "mock":
        return
    if settings.mode == "rehearsal" and not (settings.gemini_api_key or settings.pindo_token):
        return
    if len(settings.demo_password.strip()) < 16:
        raise HTTPException(status_code=503, detail="Hosted demo password is not configured")
    if credentials is None or not secrets.compare_digest(
        credentials.password.encode(), settings.demo_password.encode()
    ):
        raise HTTPException(
            status_code=401, detail="Demo password required",
            headers={"WWW-Authenticate": 'Basic realm="Currator Bot"'},
        )


app = FastAPI(title="Currator Bot API", version="0.1.0", lifespan=lifespan,
              dependencies=[Depends(require_demo_access)])


def speech_input_languages() -> list[str]:
    if settings.mode == "mock":
        return []
    return ["auto", "rw", "en"] if settings.mode == "live" else (
        ["rw", "en"] if app.state.english else ["rw"]
    )


@app.get("/api/status")
async def status():
    return {
        "name": "Nshuti", "project": "Currator Bot", "mode": settings.mode,
        "languages": ["rw", "en"],
        "voice_live": settings.mode != "mock",
        "stream_voice": settings.mode == "live" and bool(settings.gemini_api_key),
        "speech_input": speech_input_languages(),
        "offline_english": app.state.english is not None,
        "pindo_voice_available": settings.mode != "mock",
        "prepared_speech": {k: list(v) for k, v in DEMO_CLIPS.items()}
        if settings.mode != "mock" else {},
        "prepared_urls": CLIP_URLS if settings.mode != "mock" else {},
        "short_answers": short_answers() if settings.mode == "live" else {},
        "speech_output": (
            ["rw", "en"] if settings.mode != "mock" and settings.gemini_api_key else []
        ),
        "motion_enabled": settings.enable_motion, "hosted": HOSTED,
        "robot_transport": settings.robot_transport,
        "note": "Health report shows configuration, not verified upstream availability",
    }


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, accept: str = Header(default="")):
    if "application/x-ndjson" not in accept:
        return await prepare_chat(request)

    async def events():
        messages = asyncio.Queue()

        async def run():
            try:
                reply = await prepare_chat(
                    request, lambda phase: messages.put_nowait({"phase": phase}),
                )
                # Commit the answer immediately. A later voice failure must never
                # turn an already visible answer into a failed chat request.
                part = streamed_opening(request, reply)
                event = {"reply": reply.model_dump()}
                if part:
                    event["voice_part"] = part
                messages.put_nowait(event)
                if part:
                    async for item in voice_events(part, reply.language, request.allow_pindo_voice):
                        messages.put_nowait(item)
            except HTTPException as exc:
                messages.put_nowait({"error": exc.detail})
            except Exception as exc:
                # Response headers may have already been sent.
                logger.error("Streaming chat failed (%s)", type(exc).__name__)
                messages.put_nowait({"error": "Could not finish the reply. Please try again."})
            finally:
                messages.put_nowait(None)

        task = asyncio.create_task(run())
        try:
            while (message := await messages.get()) is not None:
                yield json.dumps(message, ensure_ascii=False) + "\n"
            await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store"})


def streamed_opening(request: ChatRequest, reply: ChatResponse) -> str:
    if (not request.stream_voice or request.include_audio or request.venue_demo
            or settings.mode != "live" or not settings.gemini_api_key
            or reply.reply in DEMO_CLIPS[reply.language]
            or any(t.role == "model" and t.text == reply.reply for t in request.history or ())):
        # Let the browser reuse audio for a repeated answer or a prepared line.
        return ""
    text = reply.reply.strip()
    if len(text) <= 320:
        return text
    # Preserve natural pauses and the original text. The browser queues the tail.
    breaks = [i for i in range(1, 321) if text[i].isspace()]
    end = next((i for i in reversed(breaks) if i >= 48 and text[i - 1] in ".!?"),
               breaks[-1] if breaks else 320)
    return text[:end].rstrip()


async def request_gemini_voice(text: str) -> str:
    try:
        audio = await currator_voice(text, settings, app.state.client)
        app.state.voice_retry_at = 0.0
        return audio
    except VoiceRateLimited:
        # Skip repeated quota failures only where the visitor permits a backup.
        app.state.voice_retry_at = time.monotonic() + 60
        raise


async def voice_for_reply(text: str) -> str:
    if text not in FIXED_VOICE_REPLIES:
        return await request_gemini_voice(text)
    # Only a finite list of public phrases is shared between visitors.
    async with app.state.greeting_locks.setdefault(text, asyncio.Lock()):
        if text in app.state.greeting_audio:
            return app.state.greeting_audio[text]
        audio = await request_gemini_voice(text)
        if audio and len(audio) <= 500_000:
            app.state.greeting_audio[text] = audio
        return audio


VOICE_BACKUP_DELAY = 0.8


async def render_voice(text: str, language: str, allow_pindo: bool, *, stream=None):
    async def start_voice():
        if stream is None:
            return await voice_for_reply(text)
        try:
            first = await anext(stream)
            app.state.voice_retry_at = 0.0
            return first
        except VoiceRateLimited:
            app.state.voice_retry_at = time.monotonic() + 60
            raise

    if language != "rw" or not allow_pindo:
        return await start_voice(), "currator"
    if not settings.gemini_api_key or (
        time.monotonic() < getattr(app.state, "voice_retry_at", 0)
        and text not in getattr(app.state, "greeting_audio", {})
    ):
        return await PindoSpeech(settings, app.state.client).voice(text), "pindo"

    # A slow primary is still useful if the backup fails. Stop the loser on success
    # or disconnect, and always collect both outcomes, including simultaneous errors.
    primary = asyncio.create_task(start_voice())
    tasks = {primary: "currator"}
    try:
        done, _ = await asyncio.wait(tasks, timeout=VOICE_BACKUP_DELAY)
        if done and not primary.exception():
            return primary.result(), "currator"
        backup = asyncio.create_task(PindoSpeech(settings, app.state.client).voice(text))
        tasks[backup] = "pindo"
        pending = set(tasks)
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for task in tasks:
                if task in done and not task.exception():
                    return task.result(), tasks[task]
        raise UpstreamFailure("Both voices are busy. Please try again shortly.")
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def voice_events(text: str, language: str, allow_pindo: bool):
    """Race only to first playable sound. A single provider owns the whole segment."""
    try:
        fixed = text in FIXED_VOICE_REPLIES
        lock = (app.state.greeting_locks.setdefault(text, asyncio.Lock()) if fixed
                else nullcontext())
        async with asyncio.timeout(40), lock:
            if fixed and text in app.state.greeting_audio:
                yield {"audio_url": app.state.greeting_audio[text], "provider": "currator"}
                return
            async with aclosing(stream_voice(text, settings, app.state.client)) as stream:
                first, provider = await render_voice(
                    text, language, allow_pindo, stream=stream,
                )
                if isinstance(first, str):  # Pindo or a legacy WAV response.
                    if fixed and provider == "currator" and len(first) <= 500_000:
                        app.state.greeting_audio[text] = first
                    yield {"audio_url": first, "provider": provider}
                    return
                samples = bytearray(first) if fixed else None
                yield {"pcm": base64.b64encode(first).decode("ascii")}
                async for raw in stream:
                    if samples is not None:
                        samples.extend(raw)
                    yield {"pcm": base64.b64encode(raw).decode("ascii")}
                if samples is not None and len(samples) <= 374_900:
                    app.state.greeting_audio[text] = pcm_voice_url(samples)
                yield {"voice_end": True}
    except (TimeoutError, UpstreamFailure):
        yield {"voice_error": True}
    except Exception as exc:
        logger.warning("Speech stream interrupted (%s)", type(exc).__name__)
        yield {"voice_error": True}


async def prepare_chat(request: ChatRequest, progress=None):
    started = time.monotonic()
    budget = request.latency_budget_ms / 1000 if request.latency_budget_ms else None
    try:
        reply = await asyncio.wait_for(
            answer_chat(request, progress), timeout=min(11, budget) if budget else 45,
        )
    except TimeoutError as exc:
        raise HTTPException(
            status_code=504,
            detail="This question took too long. Try a shorter question or ask again.",
        ) from exc
    if (not request.include_audio
            or not (settings.gemini_api_key or request.allow_pindo_voice and reply.language == "rw")
            or settings.mode == "mock" or reply.language not in {"rw", "en"}):
        return reply
    if progress is not None:
        progress("preparing")
    try:
        # Keep synthesized audio in the same response and release text if voice is slow.
        remaining = min(4.5, budget - (time.monotonic() - started)) if budget else 40
        if remaining <= 0:
            raise TimeoutError
        spoken = reply.reply
        if request.segmented_audio and len(reply.reply) > 320:
            # Begin a long explanation at a natural pause while the browser queues the rest.
            head = reply.reply[:320]
            boundary = next((i + 1 for i, c in enumerate(head) if i >= 40 and c in ".?!"
                             and reply.reply[i + 1].isspace()), 0)
            spoken = head[:boundary or max(head.rfind(" "), 0) or len(head)]
        reply.audio_url, reply.voice_provider = await asyncio.wait_for(
            render_voice(spoken, reply.language, request.allow_pindo_voice), timeout=remaining,
        )
        if request.segmented_audio:
            reply.remaining_speech = reply.reply[len(spoken):].lstrip()
    except (TimeoutError, UpstreamFailure):
        reply.audio_error = "Voice is taking longer than usual. Tap Play reply to try again."
    return reply


async def answer_chat(request: ChatRequest, progress=None):
    # Do not send fictional venue facts to search or retain them in live chat history.
    if request.venue_demo:
        reply, language, directions = venue_reply(request.text, request.language)
        return ChatResponse(
            reply=reply, language=language, directions=directions,
            source_mode="venue_demo", simulated=True,
        )
    # Browser history is client-owned. Local API callers opt in with an explicit ID.
    session = request.session_id
    if HOSTED or request.history is not None or not session or settings.mode != "live":
        history = [turn.model_dump() for turn in request.history or ()]
        return await _answer(request, history, progress)

    # Hold the lock through the history read, generation and commit. Weak entries
    # disappear with the last waiter independently of history eviction.
    async with app.state.session_locks.setdefault(session, asyncio.Lock()):
        sessions = app.state.sessions
        history = sessions.get(session, [])
        result = await _answer(request, history, progress)
        if result.source_mode not in {"source_unavailable", "live_unavailable", "language_choice"}:
            sessions.pop(session, None)
            sessions[session] = (history + [
                {"role": "user", "text": request.text},
                {"role": "model", "text": result.reply},
            ])[-8:]
            if len(sessions) > 100:
                sessions.pop(next(iter(sessions)))
        return result


async def _answer(request: ChatRequest, history: list[dict], progress):
    def report(phase):
        if progress is not None:
            progress(phase)

    async def outage_definition():
        if request.retrieval == "off":
            return None
        result = await definition_during_outage(request.text, request.language, app.state.client,
                                                settings.wikimedia_user_agent)
        if result:
            intro, lang, source = result
            return ChatResponse(
                reply=intro, language=lang, sources=[source], source_mode="wikipedia",
            )

    report("thinking")
    language = "rw" if request.language == "auto" else request.language
    if settings.mode != "live" and request.language == "auto":
        recognized = quick_reply(request.text, "auto")
        if recognized:
            language = recognized[1]
    if settings.mode == "mock":
        return ChatResponse(reply=mock_reply(request.text, language),
                            language=language, simulated=True)
    if settings.mode == "rehearsal":
        if request.retrieval == "on":
            report("researching")
            current = needs_current_info(request.text)
            if current:
                evidence, sources = await news_lookup(request.text, app.state.client)
            else:
                evidence, sources = await look_up(
                    request.text, language, app.state.client, settings.wikimedia_user_agent,
                )
            return ChatResponse(
                reply=(
                    "Reba amasoko akurikira." if language == "rw" else
                    "I found these sources. Live AI can use them to answer your question."
                ) if evidence else (
                    "Sinabonye isoko kuri iki kibazo." if language == "rw" else
                    "I couldn't find a source for that. Try a shorter topic such as Kigali."
                ),
                language=language, sources=sources,
                source_mode="news" if current else "wikipedia",
            )
        return ChatResponse(
            reply=rehearsal_reply(request.text, language),
            language=language, source_mode="rehearsal", simulated=True,
        )
    uses_search = request.retrieval != "off" and needs_current_info(request.text)
    wikipedia = not uses_search and (
        request.retrieval == "on"
        or (request.retrieval == "auto" and needs_wikipedia(request.text))
    )
    brain = GeminiBrain(settings, app.state.client)
    query = request.text
    direct_reply = ""
    quick = None
    if request.retrieval != "on":
        quick = (quick_reply(request.text, request.language)
                 or calendar_reply(request.text, request.language))
    if quick:
        direct_reply, language = quick
        uses_search = wikipedia = False
    elif request.language == "auto":
        try:
            plan = await brain.plan(request.text, history, request.retrieval)
        except UpstreamFailure as exc:
            fallback = await outage_definition()
            if fallback:
                return fallback
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if plan.language == "other":
            return ChatResponse(
                language="rw", source_mode="language_choice",
                reply="Mvuga Ikinyarwanda n'Icyongereza. Wahitamo uruhe rurimi?",
            )
        language = plan.language
        query = plan.query.strip() or request.text
        uses_search = request.retrieval != "off" and (
            plan.route == "news" or explicit_news_request(request.text)
            or (plan.route == "answer" and cutoff_reply(plan.reply))
        )
        wikipedia = not uses_search and (
            request.retrieval == "on"
            or (request.retrieval == "auto" and plan.route == "reference")
        )
        if plan.route == "answer" and not (uses_search or wikipedia):
            direct_reply = plan.reply.strip()
    extra_info, sources = "", []
    if uses_search or wikipedia:
        report("researching")
    if uses_search and not settings.google_search_grounding:
        extra_info, sources = await news_lookup(query, app.state.client)
    elif wikipedia:
        extra_info, sources = await look_up(
            query, language, app.state.client,
            settings.wikimedia_user_agent,
        )
    require_sources = request.retrieval == "on" or request.language == "auto"
    if require_sources and wikipedia and not sources and not settings.google_search_grounding:
        reply = (
            "Sinabonye isoko ryizewe kuri iki kibazo."
            if language == "rw" else "I couldn't find a source for that."
        )
        return ChatResponse(reply=reply, language=language, source_mode="source_unavailable")
    try:
        use_google = settings.google_search_grounding and (
            uses_search or (wikipedia and not sources)
        )
        if uses_search and not (use_google or sources):
            raise UpstreamFailure("No current sources available")
        if not use_google and not direct_reply:
            report("thinking")
        reply, search_sources = (direct_reply, []) if direct_reply else await brain.answer(
            request.text, language, history, extra_info, use_google=use_google
        )
        if use_google and not search_sources:
            raise UpstreamFailure("Gemini returned no grounded sources")
    except UpstreamFailure as exc:
        # Do not silently fall back to an ungrounded answer for a live-info question.
        if uses_search and sources and not use_google:
            # The free feed can still give the visitor dated sources during an AI outage.
            reply = ""
            search_sources = []
        elif uses_search:
            reply = ("Sinshoboye kubona amakuru agezweho ubu. Ongera ugerageze."
                     if language == "rw" else
                     "I couldn't confirm that from a current source. "
                     "You can check the search link below.")
            search = "https://www.google.com/search?" + urlencode({"q": query[:180]})
            return ChatResponse(reply=reply, language=language,
                                source_mode="live_unavailable",
                                sources=[Source(
                                    label="Shakisha kuri Google" if language == "rw" else
                                    "Check on Google",
                                    url=search,
                                )])
        else:
            fallback = await outage_definition()
            if fallback:
                return fallback
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    if uses_search and (sources or search_sources) and (not reply or cutoff_reply(reply)):
        reply = ("Nabonye inkuru ziheruka. Reba amasoko akurikira kugira ngo umenye ibindi."
                 if language == "rw" else
                 "I found recent reports. The links below have the details I could verify.")
    all_sources = (search_sources or sources)[:4]
    return ChatResponse(reply=reply, language=language,
                        source_mode="google" if search_sources else
                        ("news" if uses_search else "wikipedia") if sources else "none",
                        sources=all_sources)


ALLOWED_MIMES = {
    "audio/wav", "audio/x-wav", "audio/mpeg", "audio/mp3", "audio/webm",
    "audio/ogg", "audio/flac", "audio/mp4", "audio/x-m4a", "audio/m4a",
}
MAX_AUDIO_SIZE = (4 if HOSTED else 9) * 1024 * 1024


@app.post("/api/speech/transcribe", response_model=TranscriptionResponse)
async def transcribe(language: str = "rw", language_hint: Language | None = None,
                     audio: UploadFile = File(...)):
    try:
        if language not in {"auto", "rw", "en"}:
            raise HTTPException(status_code=422, detail="Use auto, rw or en")
        if language not in speech_input_languages():
            raise HTTPException(
                status_code=503, detail="Speech recognition is unavailable in this mode",
            )
        content_type = (audio.content_type or "").split(";")[0].strip().lower()
        if content_type not in ALLOWED_MIMES:
            raise HTTPException(status_code=415, detail="Unsupported audio type")
        raw = await audio.read(MAX_AUDIO_SIZE + 1)
        if not raw:
            raise HTTPException(status_code=422, detail="Recording is empty")
        if len(raw) > MAX_AUDIO_SIZE:
            raise HTTPException(status_code=413, detail="Recording is too large")
        if not valid_recording(raw, content_type):
            raise HTTPException(status_code=422, detail="Recording is invalid or silent")
        gemini_mime = {
            "audio/mp4": "audio/m4a", "audio/x-m4a": "audio/m4a", "audio/x-wav": "audio/wav",
        }.get(content_type, content_type)
        confirmation = False
        detected_language = None
        if language == "rw":
            transcript, confirmation, detected_language = await transcribe_rw(
                raw, content_type, gemini_mime, settings, app.state.client,
            )
        elif language == "auto":
            transcript, confirmation, detected_language = await transcribe_automatic(
                raw, content_type, gemini_mime, settings, app.state.client,
                prefer_rw=language_hint == "rw",
            )
        elif app.state.english:
            transcript = await app.state.english.transcribe(raw)
        else:
            transcript = await transcribe_english_gemini(
                raw, gemini_mime, settings, app.state.client,
            )
        if not transcript:
            raise HTTPException(status_code=422, detail="No speech recognized")
        return TranscriptionResponse(text=transcript, language=language,
                                     needs_confirmation=confirmation,
                                     detected_language=detected_language)
    except UpstreamFailure as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RecordingTooLong as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        await audio.close()


class SpeakRequest(BaseModel):
    allow_pindo_voice: bool = False
    prefer_pindo_voice: bool = False
    use_prepared_voice: bool = False
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=800)]
    language: Language = "rw"


@app.get("/api/speech/prepared/{code}")
async def prepared_voice(code: str):
    if settings.mode == "mock" or code not in CLIP_BYTES:
        raise HTTPException(status_code=404, detail="Unknown presentation clip")
    return Response(CLIP_BYTES[code], media_type="audio/wav", headers={
        "Cache-Control": "private, max-age=86400, immutable", "X-Voice-Provider": "prepared",
    })


def voice_response(audio: str, provider: str, accept: str):
    if "audio/wav" in accept and audio.startswith("data:audio/wav;base64,"):
        raw = base64.b64decode(audio.split(",", 1)[1], validate=True)
        return Response(raw, media_type="audio/wav", headers={
            "Cache-Control": "no-store", "X-Voice-Provider": provider,
        })
    return {"audio_url": audio, "provider": provider, "simulated": False}


@app.post("/api/speech/synthesize")
async def synthesize(request: SpeakRequest, accept: str = Header(default="")):
    if settings.mode == "mock":
        return {"audio_url": None, "provider": "mock", "simulated": True}
    if request.use_prepared_voice and not request.prefer_pindo_voice:
        clip = DEMO_CLIPS[request.language].get(request.text)
        if clip:
            return voice_response(clip, "prepared", accept)
    if not settings.gemini_api_key and not (request.allow_pindo_voice and request.language == "rw"):
        return {"audio_url": None, "provider": "unavailable", "simulated": False}
    if ("application/x-ndjson" in accept and not request.prefer_pindo_voice
            and settings.mode == "live" and settings.gemini_api_key):
        async def events():
            stream = voice_events(request.text, request.language, request.allow_pindo_voice)
            async with aclosing(stream):
                async for item in stream:
                    yield json.dumps(item) + "\n"

        return StreamingResponse(events(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store"})
    try:
        if request.prefer_pindo_voice and request.allow_pindo_voice and request.language == "rw":
            # Browser could not decode the first clip. Do not replay the same cached bytes.
            audio = await asyncio.wait_for(
                PindoSpeech(settings, app.state.client).voice(request.text), 38,
            )
            provider = "pindo"
        else:
            audio, provider = await asyncio.wait_for(
                render_voice(request.text, request.language, request.allow_pindo_voice), 40,
            )
        return voice_response(audio, provider, accept)
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Voice timed out. Please try again.") from exc
    except UpstreamFailure as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def require_operator(x_operator_token: str = Header(default="")):
    if HOSTED or not settings.robot_operator_token or not secrets.compare_digest(
        x_operator_token.encode(), settings.robot_operator_token.encode()
    ):
        raise HTTPException(status_code=401, detail="Operator token required")


@app.get("/api/robot/status", dependencies=[Depends(require_operator)])
async def robot_status():
    robot = app.state.robot
    telemetry = robot.telemetry
    age = time.monotonic() - telemetry.received_at if telemetry.value else None
    return {
        "transport": settings.robot_transport,
        "motion_enabled": settings.enable_motion,
        "usb_connected": robot.port is not None,
        "telemetry_fresh": age is not None and age <= 1.5,
        "telemetry": telemetry.value,
        "stop_confirmation_required": robot.motion_uncertain,
    }


@app.post("/api/robot/telemetry", dependencies=[Depends(require_operator)])
async def robot_telemetry(telemetry: SensorTelemetry):
    if settings.robot_transport == "serial":
        raise HTTPException(status_code=409, detail="Serial mode accepts controller telemetry only")
    app.state.robot.update_telemetry(telemetry)
    return {"accepted": True, "note": "Telemetry accepted; firmware must enforce safety"}


@app.post("/api/robot/command", response_model=RobotResult,
          dependencies=[Depends(require_operator)])
async def robot_command(command: RobotCommand):
    try:
        actual = await app.state.robot.send(command)
        return RobotResult(accepted=True, action=actual["cmd"],
                           transport=settings.robot_transport,
                           simulated=settings.robot_transport == "mock",
                           reason="Controller acknowledged command"
                           if settings.robot_transport == "serial"
                           else "Simulated command dispatched")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (RuntimeError, OSError) as exc:
        raise HTTPException(status_code=503, detail="Robot transport unavailable") from exc


ROOT = Path(__file__).with_name("static")


@app.get("/")
async def index():
    return FileResponse(ROOT / "index.html")


app.mount("/static", StaticFiles(directory=ROOT), name="static")
