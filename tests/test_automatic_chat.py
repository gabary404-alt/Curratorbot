import asyncio
import json

from fastapi.testclient import TestClient

from currator import main
from currator.brain import ReplyPlan
from currator.config import Settings
from currator.models import Source


def test_auto_chat_uses_detected_language_and_fetches_only_when_requested(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(mode="live", gemini_api_key="test"))
    plans = iter([
        ReplyPlan(language="fr", route="answer", query="", reply="Trois chacun."),
        ReplyPlan(language="rw", route="reference", query="Kigali", reply=""),
    ])

    async def plan(self, text, history, retrieval):
        assert retrieval == "auto"
        return next(plans)

    searches = []

    async def lookup(query, language, *_):
        searches.append((query, language))
        return "Kigali is the capital of Rwanda.", [
            Source(label="Kigali", url="https://en.wikipedia.org/wiki/Kigali"),
        ]

    async def answer(self, text, language, history, knowledge, **kwargs):
        assert knowledge == "Kigali is the capital of Rwanda."
        assert language == "rw"
        return "Kigali ni umurwa mukuru w'u Rwanda.", []

    monkeypatch.setattr(main.GeminiBrain, "plan", plan)
    monkeypatch.setattr(main.GeminiBrain, "answer", answer)
    monkeypatch.setattr(main, "look_up", lookup)
    with TestClient(main.app) as client:
        direct = client.post(
            "/api/chat", json={"text": "Douze divisé par quatre ?", "language": "auto"},
        )
        assert direct.json()["language"] == "rw"
        assert direct.json()["source_mode"] == "language_choice"
        assert "Ikinyarwanda" in direct.json()["reply"]
        assert "Trois" not in direct.json()["reply"]
        assert not searches
        research = client.post("/api/chat", json={"text": "Mbwira ibya Kigali", "language": "auto"})
    assert searches == [("Kigali", "rw")]
    assert research.json()["source_mode"] == "wikipedia"
    assert research.json()["sources"][0]["label"] == "Kigali"


def test_research_progress_arrives_as_stream_events(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(mode="rehearsal"))

    async def lookup(*_):
        return "Kigali", [Source(label="Kigali", url="https://en.wikipedia.org/wiki/Kigali")]

    monkeypatch.setattr(main, "look_up", lookup)
    with TestClient(main.app) as client:
        response = client.post(
            "/api/chat", json={"text": "Kigali", "retrieval": "on"},
            headers={"Accept": "application/x-ndjson"},
        )
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[:2] == [{"phase": "thinking"}, {"phase": "researching"}]
    assert events[2]["reply"]["sources"][0]["label"] == "Kigali"


def test_voice_and_text_arrive_in_one_final_event(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(mode="rehearsal", gemini_api_key="test"))

    async def voice(text, *_):
        assert "Nshuti" in text
        return "data:audio/wav;base64,UklGRg=="

    monkeypatch.setattr(main, "currator_voice", voice)
    with TestClient(main.app) as client:
        result = client.post(
            "/api/chat", json={"text": "Witwa nde?", "include_audio": True},
            headers={"Accept": "application/x-ndjson"},
        )
    events = [json.loads(line) for line in result.text.splitlines()]
    assert events[1] == {"phase": "preparing"}
    assert "Nshuti" in events[2]["reply"]["reply"]
    assert events[2]["reply"]["audio_url"].startswith("data:audio/wav")


def test_greeting_skips_gemini_and_late_voice_does_not_hold_the_answer(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(mode="live", gemini_api_key="test"))

    async def unexpected_plan(*_):
        raise AssertionError("An exact greeting should not call Gemini chat")

    async def delayed_voice(*_):
        await asyncio.sleep(2)

    monkeypatch.setattr(main.GeminiBrain, "plan", unexpected_plan)
    monkeypatch.setattr(main, "currator_voice", delayed_voice)
    with TestClient(main.app) as client:
        response = client.post("/api/chat", json={
            "text": "Muraho neza! Witwa nde?", "language": "auto",
            "include_audio": True, "latency_budget_ms": 500,
        })
    result = response.json()
    assert response.status_code == 200
    assert result["language"] == "rw"
    assert "Nshuti" in result["reply"]
    assert result["audio_url"] is None
    assert result["audio_error"]


def test_segmented_voice_returns_exact_remainder(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(mode="live", gemini_api_key="test"))
    first = "Here is the first sentence of this longer explanation."
    rest = "This sentence continues the explanation. " * 24
    async def answer(*args, **kwargs):
        return first + " " + rest, []
    async def voice(part, *_):
        assert part == first
        return "intro.wav"
    monkeypatch.setattr(main.GeminiBrain, "answer", answer)
    monkeypatch.setattr(main, "currator_voice", voice)
    with TestClient(main.app) as client:
        result = client.post("/api/chat", json={
            "text": "Explain a concept", "language": "en", "retrieval": "off",
            "include_audio": True, "segmented_audio": True,
        }).json()
    assert result["audio_url"] == "intro.wav"
    assert first + " " + result["remaining_speech"] == result["reply"]


def test_live_capabilities_reuse_voice_in_both_languages(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(mode="live", gemini_api_key="test"))
    calls = []
    async def voice(part, *_):
        calls.append(part)
        return "prepared.wav"
    monkeypatch.setattr(main, "currator_voice", voice)
    with TestClient(main.app) as client:
        for question, lang in (("Ushobora gukora iki?", "rw"), ("What can you do?", "en")):
            for _ in range(2):
                result = client.post("/api/chat", json={
                    "text": question, "language": "auto", "include_audio": True,
                }).json()
                assert (result["language"], result["audio_url"]) == (lang, "prepared.wav")
    assert len(calls) == 2


def test_calendar_questions_use_server_clock_and_preserve_language(monkeypatch):
    from datetime import datetime, timedelta, timezone

    monkeypatch.setattr(main, "settings", Settings(mode="live", gemini_api_key="test"))
    year = str(datetime.now(timezone(timedelta(hours=2))).year)
    with TestClient(main.app) as client:
        for text, lang in (("What year is it?", "en"), ("Turi mu wuhe mwaka?", "rw"),
                           ("What is today's date?", "en"),
                           ("Uyu munsi ni tariki ya kangahe?", "rw")):
            answer = client.post("/api/chat", json={"text": text, "language": "auto"}).json()
            assert answer["language"] == lang and year in answer["reply"]
            assert answer["sources"] == []
    assert main.calendar_reply("What year is it?", "rw") is None
    assert main.calendar_reply("What year is it on Mars?", "auto") is None


def test_automatic_news_corrects_cutoff_and_respects_disabled_retrieval(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(mode="live", gemini_api_key="test"))
    cutoff = "I do not have access to live information for two thousand and twenty-six yet."
    searches = []

    async def plan(self, text, history, retrieval):
        return ReplyPlan(language="en", route="answer", query="",
                         reply="An old answer." if "latest" in text else cutoff)

    async def lookup(query, _client):
        searches.append(query)
        return "Indexed report", [Source(label="Report", url="https://example.org/news")]

    async def answer(self, text, language, history, knowledge, **kwargs):
        assert knowledge == "Indexed report"
        return ("The report describes a new bus line." if "latest" in text else cutoff), []

    monkeypatch.setattr(main.GeminiBrain, "plan", plan)
    monkeypatch.setattr(main.GeminiBrain, "answer", answer)
    monkeypatch.setattr(main, "news_lookup", lookup)
    with TestClient(main.app) as client:
        for question in ("What has changed in Kigali in 2026?",
                         "What is the latest news in Kigali?"):
            payload = {"language": "auto", "text": question}
            result = client.post("/api/chat", json=payload).json()
            assert result["source_mode"] == "news" and result["sources"][0]["label"] == "Report"
            assert "cutoff" not in result["reply"] and "live information" not in result["reply"]
            assert "An old answer" not in result["reply"]
            payload["retrieval"] = "off"
            assert client.post("/api/chat", json=payload).json()["sources"] == []
    assert len(searches) == 2


def test_auto_planner_prompt_asks_for_routing_before_declining(monkeypatch):
    import httpx

    from currator import brain

    async def generate(client, url, *, body, **kwargs):
        prompt = body["contents"][-1]["parts"][0]["text"]
        assert "If this requests live information" not in prompt
        assert "Route live questions to news" in body["system_instruction"]["parts"][0]["text"]
        data = '{"language":"en","route":"answer","query":"","reply":"Four."}'
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": data}]}}]})

    monkeypatch.setattr(main, "settings", Settings(mode="live", gemini_api_key="test"))
    monkeypatch.setattr(brain, "generate", generate)
    with TestClient(main.app) as client:
        result = client.post("/api/chat", json={"text": "2+2?", "language": "auto"})
        assert result.json()["reply"] == "Four."
