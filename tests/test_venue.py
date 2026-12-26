"""Fictional visitor directions are available only through an explicit demo."""
import pytest
from fastapi.testclient import TestClient

import currator.main as main
from currator.config import Settings


@pytest.mark.parametrize(("text", "language", "expected", "phrase", "steps"), [
    ("Imurikagurisha ribera he?", "auto", "rw", "mbere ibumoso", 3),
    ("Ni nde wamfasha?", "auto", "rw", "umukozi", 0),
    ("Where is the exhibition?", "auto", "en", "turn left", 3),
    ("Who can help me?", "auto", "en", "reception desk", 0),
    ("Where is the exhibition?", "rw", "rw", "ibumoso", 3),
    ("When is lunch?", "en", "en", "In this demo", 0),
])
def test_fictional_venue_never_queries_live_providers(
    monkeypatch, text, language, expected, phrase, steps,
):
    monkeypatch.setattr(main, "settings", Settings(mode="live", gemini_api_key="test"))
    with TestClient(main.app) as client:
        response = client.post("/api/chat", json={
            "text": text, "language": language, "venue_demo": True,
            "session_id": "visitor", "retrieval": "on",
        })
        result = response.json()
        assert response.status_code == 200
        assert result["language"] == expected and phrase in result["reply"]
        assert result["simulated"] and result["source_mode"] == "venue_demo"
        assert len(result["directions"]) == steps
        assert not main.app.state.sessions


def test_regular_rehearsal_has_no_venue_and_handles_auto_english(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(mode="rehearsal"))
    with TestClient(main.app) as client:
        for question in ("What's your name?", "Where is the exhibition?"):
            result = client.post("/api/chat", json={"text": question, "language": "auto"}).json()
            assert result["source_mode"] == "rehearsal" and not result["directions"]
            if "name" in question:
                assert result["language"] == "en" and "Nshuti" in result["reply"]
