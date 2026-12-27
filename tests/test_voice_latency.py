"""Check voice-provider hedging without making provider requests."""

import asyncio

import pytest

from currator import main
from currator.config import Settings
from currator.speech import UpstreamFailure


@pytest.fixture
def voice_providers(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(gemini_api_key="synthetic-key"))
    monkeypatch.setattr(main.app.state, "client", object(), raising=False)
    monkeypatch.setattr(main, "VOICE_BACKUP_DELAY", 0)

    def install(primary, backup):
        monkeypatch.setattr(main, "voice_for_reply", primary)
        monkeypatch.setattr(main.PindoSpeech, "voice", backup)

    return install


@pytest.mark.asyncio
@pytest.mark.parametrize("winner", ["currator", "pindo"])
async def test_first_working_voice_wins_and_cancels_loser(voice_providers, winner):
    loser_started = asyncio.Event()
    loser_cleaned_up = asyncio.Event()

    async def compete(provider):
        if provider == winner:
            await loser_started.wait()
            return f"{provider} audio"
        loser_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            loser_cleaned_up.set()

    async def primary(_text):
        return await compete("currator")

    async def backup(_self, _text):
        return await compete("pindo")

    voice_providers(primary, backup)
    async with asyncio.timeout(1):
        assert await main.render_voice("Dore igitekerezo.", "rw", True) == (
            f"{winner} audio", winner,
        )
    assert loser_cleaned_up.is_set()


@pytest.mark.asyncio
async def test_failed_backup_keeps_waiting_for_primary(voice_providers):
    backup_failed = asyncio.Event()
    finish_primary = asyncio.Event()

    async def primary(_text):
        await finish_primary.wait()
        return "currator audio"

    async def backup(_self, _text):
        backup_failed.set()
        raise UpstreamFailure("Synthetic backup failure")

    voice_providers(primary, backup)
    async with asyncio.timeout(1), asyncio.TaskGroup() as tasks:
        rendering = tasks.create_task(main.render_voice("Dore igitekerezo.", "rw", True))
        await backup_failed.wait()
        # Give the failed backup time to settle while the primary stays blocked.
        done, _ = await asyncio.wait({rendering}, timeout=0.01)
        assert not done
        finish_primary.set()
    assert rendering.result() == ("currator audio", "currator")


@pytest.mark.asyncio
@pytest.mark.parametrize(("language", "allow_pindo", "delay"), [
    ("en", True, 0),
    ("rw", False, 0),
    ("rw", True, 0.05),
], ids=["english", "backup-disabled", "fast-primary"])
async def test_backup_stays_unused(voice_providers, monkeypatch, language, allow_pindo, delay):
    calls = []

    async def primary(_text):
        calls.append("currator")
        return "currator audio"

    async def backup(_self, _text):
        calls.append("pindo")
        return "pindo audio"

    monkeypatch.setattr(main, "VOICE_BACKUP_DELAY", delay)
    voice_providers(primary, backup)
    async with asyncio.timeout(1):
        assert await main.render_voice("Example.", language, allow_pindo) == (
            "currator audio", "currator",
        )
    assert calls == ["currator"]


@pytest.mark.asyncio
async def test_gemini_quota_shortcut_respects_consent_and_expires(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "settings", Settings(mode="live", gemini_api_key="test"))
    monkeypatch.setattr(main.app.state, "client", object(), raising=False)
    monkeypatch.setattr(main.app.state, "voice_retry_at", 0, raising=False)

    async def primary(*_):
        calls.append("gemini")
        if len(calls) == 1:
            raise main.VoiceRateLimited("synthetic 429")
        return "gemini audio"

    async def backup(*_):
        calls.append("pindo")
        return "backup audio"

    monkeypatch.setattr(main, "currator_voice", primary)
    monkeypatch.setattr(main.PindoSpeech, "voice", backup)
    assert (await main.render_voice("Igisubizo", "rw", True))[1] == "pindo"
    assert (await main.render_voice("Ibindi", "rw", True))[1] == "pindo"
    assert (await main.render_voice("Umwihariko", "rw", False))[1] == "currator"
    assert main.app.state.voice_retry_at == 0
    assert (await main.render_voice("English", "en", True))[1] == "currator"
    main.app.state.voice_retry_at = main.time.monotonic() - 1
    assert (await main.render_voice("Ikindi", "rw", True))[1] == "currator"
    assert calls == ["gemini", "pindo", "pindo", "gemini", "gemini", "gemini"]
