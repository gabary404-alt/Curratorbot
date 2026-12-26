"""Keep app imports independent of a developer's .env, API keys and USB port."""
import io
import os
import wave

import pytest

os.environ.update(
    PYTHON_DOTENV_DISABLED="1", CURRATOR_MODE="mock", ROBOT_TRANSPORT="mock",
    ENABLE_MOTION="false", ROBOT_SERIAL_PORT="", ROBOT_SERIAL_BAUD="115200",
    ROBOT_OPERATOR_TOKEN="", VOSK_MODEL_PATH="", GEMINI_API_KEY="", PINDO_API_TOKEN="",
    CURRATOR_DEMO_PASSWORD="", VERCEL="0", GOOGLE_SEARCH_GROUNDING="false",
    GEMINI_MODEL="gemini-3.5-flash-lite",
)


@pytest.fixture
def wav_clip():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as clip:
        clip.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        clip.writeframes(b"\x00\x10" * 3200)
    return buffer.getvalue()
