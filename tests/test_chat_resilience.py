import asyncio
import base64
import io
import json
import wave

import httpx
import pytest
import pytest_asyncio

from currator import main
from currator.brain import ReplyPlan
from currator.config import Settings
from currator.models import Source
from currator.speech import UpstreamFailure


@pytest_asyncio.fixture
async def chat_client(monkeypatch):
    monkeypatch.setattr(main, "HOSTED", False)
    monkeypatch.setattr(main, "settings", Settings(
        mode="live", gemini_api_key="synthetic-key", demo_password="",
        google_search_grounding=False, robot_transport="mock",
        enable_motion=False, vosk_model_path="",
    ))
    queries = []
    articles = {"kigali": ("Kigali", "Kigali is a sample city. Second sentence.")}

    def upstream(request):
        assert request.url.host == "en.wikipedia.org", request.url.host
        assert request.url.path == "/w/api.php"
        topic = request.url.params["gsrsearch"]
        queries.append(topic)
        title, intro = articles[topic]
        return httpx.Response(200, json={"query": {"pages": {
            "1": {"title": title, "extract": intro},
        }}})

    async with (
        main.app.router.lifespan_context(main.app),
        httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as providers,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                          base_url="http://testserver") as client,
    ):
        monkeypatch.setattr(main.app.state, "client", providers)
        yield client, queries, articles


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["auto", "en"])
async def test_exact_wikipedia_definition_when_generation_fails(chat_client, monkeypatch, language):
    client, queries, _ = chat_client
    calls = []

    async def plan(*_):
        calls.append("plan")
        return ReplyPlan(language="en", route="reference", query="Kigali", reply="")

    async def lookup(*_):
        return "Evidence from the initial search.", [
            Source(label="Kigali", url="https://en.wikipedia.org/wiki/Kigali"),
        ]

    async def answer(*_, **__):
        calls.append("answer")
        raise UpstreamFailure("Generative provider unavailable")

    monkeypatch.setattr(main.GeminiBrain, "plan", plan)
    monkeypatch.setattr(main.GeminiBrain, "answer", answer)
    monkeypatch.setattr(main, "look_up", lookup)
    response = await client.post("/api/chat", json={
        "text": "What is Kigali?", "language": language,
    })

    assert response.status_code == 200
    result = response.json()
    assert (result["language"], result["source_mode"]) == ("en", "wikipedia")
    assert result["reply"] == "Kigali is a sample city."
    assert result["sources"] == [
        {"label": "Wikipedia: Kigali", "url": "https://en.wikipedia.org/wiki/Kigali"},
    ]
    assert calls == (["plan", "answer"] if language == "auto" else ["answer"])
    assert queries == ["kigali"]


@pytest.mark.asyncio
@pytest.mark.parametrize("retrieval", ["off", "auto"])
async def test_outage_does_not_use_disabled_or_inexact_retrieval(
    chat_client, monkeypatch, retrieval,
):
    client, queries, articles = chat_client
    articles["kigali"] = ("Kigali Province", "A different title.")

    async def answer(*_, **__):
        raise UpstreamFailure("Generative provider unavailable")

    async def lookup(*_):
        return "", []

    monkeypatch.setattr(main.GeminiBrain, "answer", answer)
    monkeypatch.setattr(main, "look_up", lookup)
    response = await client.post("/api/chat", json={
        "text": "What is Kigali?", "language": "en", "retrieval": retrieval,
    })
    assert response.status_code == 503
    assert queries == ([] if retrieval == "off" else ["kigali"])


@pytest.mark.asyncio
async def test_omitted_session_is_stateless_and_explicit_history_is_used(chat_client, monkeypatch):
    client, _, _ = chat_client
    histories = []

    async def answer(self, text, language, history, knowledge, **kwargs):
        histories.append(list(history))
        return "Prepared answer.", []

    monkeypatch.setattr(main.GeminiBrain, "answer", answer)
    history = [{"role": "user", "text": "Provided prior question."}]
    for extra in ({}, {}, {"history": history}, {}):
        response = await client.post("/api/chat", json={
            "text": "Explain an example.", "language": "en", "retrieval": "off", **extra,
        })
        assert response.status_code == 200
    assert histories == [[], [], history, []]


@pytest.mark.asyncio
async def test_concurrent_same_session_sees_completed_turn(chat_client, monkeypatch):
    client, _, _ = chat_client
    first_entered, release_first, second_entered = (asyncio.Event() for _ in range(3))
    histories = {}

    async def answer(self, text, language, history, knowledge, **kwargs):
        histories[text] = list(history)
        if text == "First example":
            first_entered.set()
            await asyncio.wait_for(release_first.wait(), 2)
        else:
            second_entered.set()
        return f"Answer to {text}.", []

    async def post(text):
        return await client.post("/api/chat", json={
            "text": text, "language": "en", "retrieval": "off", "session_id": "shared-test",
        })

    monkeypatch.setattr(main.GeminiBrain, "answer", answer)
    async with asyncio.timeout(3), asyncio.TaskGroup() as tasks:
        first = tasks.create_task(post("First example"))
        await first_entered.wait()
        second = tasks.create_task(post("Second example"))
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(second_entered.wait(), 0.05)
        release_first.set()
    assert first.result().status_code == second.result().status_code == 200
    assert histories["First example"] == []
    assert histories["Second example"] == [
        {"role": "user", "text": "First example"},
        {"role": "model", "text": "Answer to First example."},
    ]


@pytest.mark.asyncio
async def test_identical_concurrent_greetings_share_voice_work(chat_client, monkeypatch):
    client, _, _ = chat_client
    reads = []

    async def voice(text, *_):
        reads.append(text)
        await asyncio.sleep(0.02)
        return "data:audio/wav;base64,UklGRg=="

    monkeypatch.setattr(main, "currator_voice", voice)
    request = {"text": "Witwa nde?", "language": "auto", "include_audio": True}
    first, second = await asyncio.wait_for(asyncio.gather(
        client.post("/api/chat", json=request),
        client.post("/api/chat", json=request),
    ), 2)
    assert first.status_code == second.status_code == 200
    assert first.json()["audio_url"] == second.json()["audio_url"]
    assert first.json()["audio_url"] == "data:audio/wav;base64,UklGRg=="
    assert reads == [first.json()["reply"]]


@pytest.mark.asyncio
async def test_automatic_english_alias_preserves_speech(chat_client, monkeypatch):
    client, _, _ = chat_client
    reads = []

    async def plan(*_):
        return ReplyPlan(language="eng", route="answer", query="", reply="English answer.")

    async def voice(text, *_):
        reads.append(text)
        return "data:audio/wav;base64,UklGRg=="

    monkeypatch.setattr(main.GeminiBrain, "plan", plan)
    monkeypatch.setattr(main, "currator_voice", voice)
    response = await client.post("/api/chat", json={
        "text": "Explain an example.", "language": "auto", "include_audio": True,
    })
    assert response.status_code == 200
    assert response.json()["language"] == "en"
    assert response.json()["audio_url"]
    assert reads == ["English answer."]


@pytest.mark.asyncio
async def test_nonsegmented_audio_covers_full_reply(chat_client, monkeypatch):
    client, _, _ = chat_client
    expected = ("The synthetic explanation continues with another sentence. " * 20).strip()
    reads = []
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as clip:
        clip.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        clip.writeframes(b"\x00\x00" * 24)
    audio_url = "data:audio/wav;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")

    async def answer(*_, **__):
        return expected, []

    async def voice(text, *_):
        reads.append(text)
        return audio_url

    monkeypatch.setattr(main.GeminiBrain, "answer", answer)
    monkeypatch.setattr(main, "currator_voice", voice)
    response = await client.post("/api/chat", json={
        "text": "Explain an example.", "language": "en", "retrieval": "off", "include_audio": True,
    })
    assert response.status_code == 200
    result = response.json()
    assert result["reply"] == expected
    assert result["audio_url"].startswith("data:audio/wav;base64,")
    assert result["remaining_speech"] == ""
    assert "".join("".join(reads).split()) == "".join(expected.split())


@pytest.mark.asyncio
async def test_unexpected_failure_streams_one_safe_terminal_event(chat_client, monkeypatch):
    client, _, _ = chat_client

    async def answer(*_, **__):
        raise RuntimeError("synthetic upstream detail")

    monkeypatch.setattr(main.GeminiBrain, "answer", answer)
    response = await asyncio.wait_for(client.post("/api/chat", json={
        "text": "Explain an example.", "language": "en", "retrieval": "off",
    }, headers={"Accept": "application/x-ndjson"}), 2)

    assert response.status_code == 200
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[0] == {"phase": "thinking"}
    terminal = [event for event in events if "reply" in event or "error" in event]
    assert terminal == [events[-1]]
    assert set(terminal[0]) == {"error"}
    assert isinstance(terminal[0]["error"], str) and terminal[0]["error"]
    assert "synthetic upstream detail" not in response.text
