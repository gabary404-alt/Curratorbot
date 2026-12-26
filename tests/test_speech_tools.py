import argparse
import base64
import io
import subprocess
import sys
import wave

import httpx
import pytest

from currator import english, kinyarwanda_eval, smoke
from currator.kinyarwanda import recognition_disagrees


@pytest.mark.parametrize(
    ("first", "second", "review"),
    [
        ("Ejo nagiye i kigali gusura inshuti.", "Ejo nagiye i musanze gusura inshuti.", True),
        ("Ejo nagiye kubona Alice ku ishuri.", "Ejo nagiye kubona Bob ku ishuri.", True),
        ("Dufite ibitabo bibiri mu ishuri ryacu.", "Dufite ibitabo bitatu mu ishuri ryacu.", True),
        ("Dufite ibitabo 2 mu ishuri ryacu.", "Dufite ibitabo 3 mu ishuri ryacu.", True),
        ("Nagiye i Kigali ejo mu gitondo.", "Sinagiye i Kigali ejo mu gitondo.", True),
        ("Nagiye i Kigali.", "Igitabo cyanjye kiri hano.", True),
        ("Muraho, witwa nde?", "muraho witwa nde", False),
        ("Dufite ibitabo bibiri mu ishuri ryacu.", "Dufite ibitabo bibiri mu ishuri.", False),
    ],
)
def test_recognizer_disagreement(first, second, review):
    assert recognition_disagrees(first, second) is review


@pytest.mark.parametrize("seconds", [30, english.MAX_RECORDING_SECONDS, 35])
def test_local_english_checks_duration_before_recognition(monkeypatch, seconds):
    pcm = b"\0\0" * (seconds * english.SAMPLE_RATE - 1) + b"\x01\x00"

    def convert(command, **kwargs):
        assert kwargs["input"] == b"clip"
        limit = int(command[command.index("-t") + 1])
        return subprocess.CompletedProcess(command, 0, pcm[:limit * english.SAMPLE_RATE * 2])

    class Recognizer:
        def __init__(self, model, sample_rate):
            assert seconds <= english.MAX_RECORDING_SECONDS
            self.received = bytearray()

        def AcceptWaveform(self, chunk):
            self.received.extend(chunk)
            return False

        def FinalResult(self):
            assert self.received == pcm
            return '{"text":"full clip"}'

    monkeypatch.setattr(english.subprocess, "run", convert)
    engine = english.LocalEnglishSpeech.__new__(english.LocalEnglishSpeech)
    engine.ffmpeg = "mock-ffmpeg"
    engine.model = object()
    engine.recognizer = Recognizer
    if seconds > english.MAX_RECORDING_SECONDS:
        with pytest.raises(english.RecordingTooLong, match="seconds"):
            engine._transcribe(b"clip")
    else:
        assert engine._transcribe(b"clip") == "full clip"


def mock_client(monkeypatch, handler):
    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client",
        lambda **options: client(transport=httpx.MockTransport(handler), **options),
    )


def test_evaluation_uploads_webm_as_audio(monkeypatch, tmp_path, capsys):
    (tmp_path / "clip.webm").write_bytes(b"clip")
    manifest = tmp_path / "recordings.tsv"
    manifest.write_text("audio\treference\nclip.webm\tWitwa nde?\n", encoding="utf-8")

    def handler(request):
        assert request.url.path == "/api/speech/transcribe"
        assert b"Content-Type: audio/webm" in request.content
        return httpx.Response(200, json={"text": "Witwa nde?", "needs_confirmation": True})

    mock_client(monkeypatch, handler)
    monkeypatch.setattr(sys, "argv", ["kinyarwanda_eval", str(manifest)])
    assert kinyarwanda_eval.main() == 0
    assert "Review requested on 1" in capsys.readouterr().out


@pytest.mark.parametrize("voice_available", [False, True])
def test_smoke_fails_without_saveable_confirmed_turn(monkeypatch, tmp_path, voice_available):
    clip = tmp_path / "clip.webm"
    clip.write_bytes(b"clip")
    output = tmp_path / "reply.wav"

    def handler(request):
        if request.url.path == "/api/status":
            return httpx.Response(200, json={
                "mode": "rehearsal", "speech_input": ["rw"],
                "speech_output": ["rw"] if voice_available else [],
            })
        assert voice_available and request.url.path == "/api/speech/transcribe"
        assert b"Content-Type: audio/webm" in request.content
        return httpx.Response(200, json={"text": "Witwa nde?", "needs_confirmation": True})

    mock_client(monkeypatch, handler)
    monkeypatch.setattr(sys, "argv", ["smoke", "--audio", str(clip), "--output", str(output)])
    with pytest.raises(SystemExit) as exc:
        smoke.main()
    assert exc.value.code == 1
    assert not output.exists()


def test_smoke_saves_confirmed_reply(monkeypatch, tmp_path):
    clip = tmp_path / "clip.wav"
    clip.write_bytes(b"clip")
    output = tmp_path / "reply.wav"
    wave_buffer = io.BytesIO()
    with wave.open(wave_buffer, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(b"\0\0")
    raw = wave_buffer.getvalue()
    calls = []
    responses = {
        "/api/status": {"mode": "rehearsal", "speech_input": ["rw"], "speech_output": ["rw"]},
        "/api/speech/transcribe": {"text": "Witwa nde?", "needs_confirmation": False},
        "/api/chat": {"simulated": True, "source_mode": "rehearsal", "reply": "Nitwa Nshuti."},
        "/api/speech/synthesize": {
            "audio_url": "data:audio/wav;base64," + base64.b64encode(raw).decode("ascii"),
        },
    }

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=responses[request.url.path])

    mock_client(monkeypatch, handler)
    smoke.run(argparse.Namespace(
        base_url="http://127.0.0.1:8000", language="rw", audio=clip, output=output, expect="nde",
    ))
    assert calls == list(responses)
    assert output.read_bytes() == raw
