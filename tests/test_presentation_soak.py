"""Exercise presentation chat and speech routes over repeated offline exchanges."""

import base64
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from currator import main
from currator.config import Settings


@pytest.mark.parametrize("browser_history", [True, False], ids=["browser", "local-session"])
def test_presentation_chat_and_voice_soak(monkeypatch, wav_clip, browser_history):
    monkeypatch.setattr(main, "HOSTED", False)
    monkeypatch.setattr(main, "settings", Settings(
        mode="live", gemini_api_key="synthetic-key", robot_transport="mock",
        enable_motion=False, vosk_model_path="", google_search_grounding=False,
    ))
    encoded_clip = base64.b64encode(wav_clip).decode("ascii")
    audio_url = f"data:audio/wav;base64,{encoded_clip}"
    histories = {"presenter": [], "visitor": []}
    fail_chat = fail_voice = False

    def provider(request):
        nonlocal fail_chat, fail_voice
        if request.url.host == "pindo-ai-api-generated.s3.af-south-1.amazonaws.com":
            assert request.method == "GET" and "authorization" not in request.headers
            return httpx.Response(200, content=wav_clip)
        if request.url.host == "api.pindo.io":
            if request.url.path == "/ai/tts/rw/public":
                assert browser_history and language == "rw"
                assert json.loads(request.content)["text"] == reply
                return httpx.Response(200, json={"generated_audio_url": (
                    "https://pindo-ai-api-generated.s3.af-south-1.amazonaws.com/voice.wav"
                )})
            assert language == "rw" and request.url.path == "/ai/stt/rw/public"
            return httpx.Response(200, json={"data": {"text": question}})
        assert request.url.host == "generativelanguage.googleapis.com"
        body = json.loads(request.content)
        if request.url.path == "/v1beta/interactions":
            assert body["response_format"] == {"type": "audio"}
            assert body["input"][0]["content"][0]["text"] == reply
            if fail_voice:
                fail_voice = False
                return httpx.Response(429)
            return httpx.Response(200, json={"steps": [{
                "type": "model_output", "content": [{"type": "audio", "data": encoded_clip}],
            }]})

        assert request.url.path.endswith(":generateContent")
        *prior, latest = body["contents"]
        parts = latest["parts"]
        if len(parts) == 2:
            assert parts[1]["inline_data"] == {"mime_type": "audio/wav", "data": encoded_clip}
            answer = json.dumps({"text": question, "language": language, "unclear": False})
        else:
            assert prior == [
                {"role": item["role"], "parts": [{"text": item["text"]}]}
                for item in history[-6:]
            ]
            assert question in parts[0]["text"]
            if fail_chat:
                fail_chat = False
                return httpx.Response(429)
            answer = json.dumps({
                "language": language, "route": "answer", "query": "", "reply": reply,
            }) if voice_input else reply
        return httpx.Response(200, json={"candidates": [{
            "content": {"parts": [{"text": answer}]},
        }]})

    async_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: async_client(
        transport=httpx.MockTransport(provider), **options,
    ))

    def exchange(session, index):
        nonlocal history, language, question, reply, voice_input, fail_chat, fail_voice
        history = histories[session]
        language, voice_input = [("en", False), ("rw", True), ("rw", False), ("en", True)][
            index % 4
        ]
        label = f"{session} {index}"
        question, reply = (
            (f"Explain the next idea for {label}.", f"Here is idea {label}.")
            if language == "en"
            else (f"Sobanura igitekerezo cya {label}.", f"Dore igitekerezo cya {label}.")
        )
        if voice_input:
            recognized = client.post("/api/speech/transcribe?language=auto", files={
                "audio": ("question.wav", wav_clip, "audio/wav"),
            })
            assert recognized.status_code == 200, recognized.text
            transcription = recognized.json()
            assert transcription["detected_language"] == language
            assert not transcription["needs_confirmation"]
            assert transcription["text"] == question

        request = {
            "session_id": session, "text": question,
            "language": "auto" if voice_input else language, "retrieval": "off",
            "include_audio": not browser_history, "segmented_audio": True,
        }
        headers = {"Accept": "application/x-ndjson"} if browser_history else {}
        if browser_history:
            request["history"] = history[-6:]
        if session == "presenter" and index == 40:
            fail_chat = True
            failed = client.post("/api/chat", json=request, headers=headers)
            if browser_history:
                assert failed.status_code == 200
                assert "usage limit" in json.loads(failed.text.splitlines()[-1])["error"]
            else:
                assert failed.status_code == 503
            assert main.app.state.sessions.get(session, []) == ([] if browser_history else history)

        fail_voice = session == "presenter" and index == 81
        response = client.post("/api/chat", json=request, headers=headers)
        assert response.status_code == 200, response.text
        if browser_history:
            *phases, terminal = [json.loads(line) for line in response.text.splitlines()]
            assert phases[0] == {"phase": "thinking"}
            assert {"phase": "preparing"} not in phases
            result = terminal["reply"]
        else:
            result = response.json()
        assert (result["reply"], result["language"]) == (reply, language)
        if browser_history:
            assert result["audio_url"] is None
            spoken = client.post("/api/speech/synthesize", json={
                "text": reply, "language": language, "allow_pindo_voice": language == "rw",
            })
            assert spoken.status_code == 200
            result = spoken.json()
            # 81 gets a quota rejection. 82 skips another rejected call. Successful
            # English synthesis at 83 restores Gemini for the next Kinyarwanda turn.
            fallback = session == "presenter" and index in (81, 82)
            assert result["provider"] == ("pindo" if fallback else "currator")
        elif session == "presenter" and index == 81:
            assert result["audio_error"] and result["audio_url"] is None
            replay = client.post("/api/speech/synthesize", json={
                "text": reply, "language": language,
            })
            assert replay.status_code == 200, replay.text
            result = replay.json()
        assert result["audio_url"] == audio_url

        history.extend([{"role": "user", "text": question}, {"role": "model", "text": reply}])
        history_limit = 6 if browser_history else 8
        del history[:-history_limit]
        assert main.app.state.sessions.get(session, []) == ([] if browser_history else history)

    history, language, question, reply, voice_input = [], "", "", "", False
    with TestClient(main.app) as client:
        for index in range(104):
            if index % 26 == 0:
                exchange("visitor", index // 26)
            exchange("presenter", index)
