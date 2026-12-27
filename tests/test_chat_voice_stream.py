"""The chat response is usable before speech, and owns just one cancellable producer."""
import asyncio
import base64
import json

import pytest

from currator import main
from currator.config import Settings
from currator.models import ChatRequest, ChatResponse
from currator.speech import UpstreamFailure

TEXT = "Ibiti bitanga umwuka mwiza duhumeka."
FRAME = b"\x23\x02" * 3200


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(mode="live", gemini_api_key="synthetic"))
    monkeypatch.setattr(main.app.state, "client", object(), raising=False)
    monkeypatch.setattr(main.app.state, "voice_retry_at", 0, raising=False)

    async def prepare(request, progress):
        return ChatResponse(reply=TEXT, language="rw")

    monkeypatch.setattr(main, "prepare_chat", prepare)
    return ChatRequest(text="Sobanura.", language="auto", history=[], stream_voice=True)


@pytest.mark.asyncio
async def test_answer_arrives_before_voice_and_first_audio_before_end(live, monkeypatch):
    first, last = asyncio.Event(), asyncio.Event()

    async def voice(text, *_):
        assert text == TEXT
        await first.wait()
        yield FRAME
        await last.wait()
        yield FRAME

    monkeypatch.setattr(main, "stream_voice", voice)
    result = await main.chat(live, "application/x-ndjson")
    events = result.body_iterator
    async with asyncio.timeout(2):
        answer = json.loads(await anext(events))
        assert answer["voice_part"] == answer["reply"]["reply"] == TEXT
        assert answer["reply"]["audio_url"] is None
        first.set()
        assert base64.b64decode(json.loads(await anext(events))["pcm"]) == FRAME
        last.set()
        assert base64.b64decode(json.loads(await anext(events))["pcm"]) == FRAME
        assert json.loads(await anext(events)) == {"voice_end": True}
        assert await anext(events, None) is None


@pytest.mark.asyncio
async def test_disconnect_cancels_voice_and_backup(live, monkeypatch):
    active, closed = set(), set()
    both_started = asyncio.Event()

    async def block(name):
        active.add(name)
        if len(active) == 2:
            both_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            closed.add(name)

    async def voice(*_):
        await block("primary")
        yield FRAME

    async def backup(*_):
        await block("backup")

    monkeypatch.setattr(main, "VOICE_BACKUP_DELAY", 0)
    monkeypatch.setattr(main, "stream_voice", voice)
    monkeypatch.setattr(main.PindoSpeech, "voice", backup)
    live.allow_pindo_voice = True
    response = await main.chat(live, "application/x-ndjson")
    async with asyncio.timeout(2):
        assert "reply" in json.loads(await anext(response.body_iterator))
        await both_started.wait()
        await response.body_iterator.aclose()
        assert closed == {"primary", "backup"}


@pytest.mark.asyncio
async def test_voice_failure_after_text_is_not_a_chat_failure(live, monkeypatch):
    async def interrupted(*_):
        yield FRAME
        raise UpstreamFailure("private provider diagnostic")

    monkeypatch.setattr(main, "stream_voice", interrupted)
    response = await main.chat(live, "application/x-ndjson")
    received = [json.loads(line) async for line in response.body_iterator]
    assert [set(item) for item in received] == [{"reply", "voice_part"}, {"pcm"}, {"voice_error"}]
    assert received[-1] == {"voice_error": True}


@pytest.mark.asyncio
async def test_backup_wins_before_any_pcm_and_early_voice_closes(live, monkeypatch):
    closed = asyncio.Event()

    async def primary(*_):
        try:
            await asyncio.Event().wait()
            yield FRAME
        finally:
            closed.set()

    async def backup(_, text):
        assert text == TEXT
        return "backup.wav"

    monkeypatch.setattr(main, "VOICE_BACKUP_DELAY", 0)
    monkeypatch.setattr(main, "stream_voice", primary)
    monkeypatch.setattr(main.PindoSpeech, "voice", backup)
    async with asyncio.timeout(2):
        items = [item async for item in main.voice_events(TEXT, "rw", True)]
        assert items == [{"audio_url": "backup.wav", "provider": "pindo"}]
        assert closed.is_set()


def test_opening_is_a_complete_prefix_and_skips_local_replies(live):
    first = "Ni byiza kumenya impamvu ibi biti bidufitiye akamaro."
    text = first + " " + "igiti " * 62
    result = ChatResponse(reply=text, language="rw")
    assert main.streamed_opening(live, result) == first
    assert not main.streamed_opening(live.model_copy(update={"stream_voice": False}), result)
    assert not main.streamed_opening(live.model_copy(update={"include_audio": True}), result)
    assert not main.streamed_opening(live.model_copy(update={"venue_demo": True}), result)
    result.reply = next(iter(main.DEMO_CLIPS["rw"]))
    assert not main.streamed_opening(live, result)
    result.reply = TEXT
    previous = ChatRequest(
        text="Test", stream_voice=True, history=[{"role": "model", "text": TEXT}],
    )
    assert not main.streamed_opening(previous, result)


@pytest.mark.asyncio
async def test_fixed_clip_cache_only_commits_complete_public_pcm(live, monkeypatch):
    from currator.audio import pcm_parts
    from currator.rehearsal import SMALL_TALK

    fixed = SMALL_TALK["rw"]["likes"]
    shared = {}
    calls = []
    monkeypatch.setattr(main.app.state, "greeting_locks", {}, raising=False)
    monkeypatch.setattr(main.app.state, "greeting_audio", shared, raising=False)

    async def primary(text, *_):
        calls.append(text)
        yield FRAME
        if len(calls) == 1:
            raise UpstreamFailure("interrupted")
        await asyncio.sleep(0)
        yield FRAME

    async def render(text):
        return [item async for item in main.voice_events(text, "rw", False)]

    monkeypatch.setattr(main, "stream_voice", primary)
    assert (await render(fixed))[-1] == {"voice_error": True}
    assert not shared
    first, second = await asyncio.gather(render(fixed), render(fixed))
    assert first[-1] == {"voice_end": True}
    assert calls == [fixed, fixed]
    assert second == [{"audio_url": shared[fixed], "provider": "currator"}]
    wav = base64.b64decode(shared[fixed].split(",")[1], validate=True)
    assert pcm_parts(wav) == ((1, 2, 24000), FRAME * 2)
    await render(TEXT)
    assert set(shared) == {fixed}
