"""Centralized configuration. No secrets in source control."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

load_dotenv()

HOSTED = os.getenv("VERCEL") == "1"


def development_key() -> str:
    """Read just the local API key, outside a potentially synced project folder."""
    if HOSTED or os.environ.get("PYTHON_DOTENV_DISABLED") == "1":
        return ""
    folder = os.environ.get("LOCALAPPDATA")
    if not folder:
        return ""
    path = Path(folder) / "CurratorBot" / ".env"
    try:
        values = dotenv_values(path, interpolate=False, encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return ""
    return (values.get("GEMINI_API_KEY") or "").strip()


GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip() or development_key()
DEMO_PASSWORD = os.getenv("CURRATOR_DEMO_PASSWORD", "")


@dataclass(frozen=True)
class Settings:
    mode: str = os.getenv(
        "CURRATOR_MODE",
        ("live" if GEMINI_KEY and len(DEMO_PASSWORD) >= 16 else "rehearsal") if HOSTED else "mock",
    ).lower()
    gemini_api_key: str = field(default=GEMINI_KEY, repr=False)
    demo_password: str = field(default=DEMO_PASSWORD, repr=False)
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    google_search_grounding: bool = os.getenv("GOOGLE_SEARCH_GROUNDING", "false").lower() == "true"
    vosk_model_path: str = os.getenv("VOSK_MODEL_PATH", "")
    pindo_token: str = field(default=os.getenv("PINDO_API_TOKEN", ""), repr=False)
    pindo_media_base_url: str = os.getenv("PINDO_MEDIA_BASE_URL", "")
    wikimedia_user_agent: str = os.getenv(
        "WIKIMEDIA_USER_AGENT", "CurratorBot/0.1 (https://github.com/gabary404-alt/Curratorbot)"
    )
    enable_motion: bool = not HOSTED and os.getenv("ENABLE_MOTION", "false").lower() == "true"
    robot_transport: str = "mock" if HOSTED else os.getenv("ROBOT_TRANSPORT", "mock").lower()
    robot_serial_port: str = os.getenv("ROBOT_SERIAL_PORT", "")
    robot_serial_baud: int = int(os.getenv("ROBOT_SERIAL_BAUD", "115200"))
    robot_operator_token: str = field(default=os.getenv("ROBOT_OPERATOR_TOKEN", ""), repr=False)

    def validate(self) -> None:
        if self.mode not in {"mock", "rehearsal", "live"}:
            raise ValueError("CURRATOR_MODE must be 'mock', 'rehearsal' or 'live'")
        if self.robot_transport not in {"mock", "serial"}:
            raise ValueError("ROBOT_TRANSPORT must be 'mock' or 'serial'")
        if self.mode == "live" and not self.gemini_api_key:
            raise ValueError("GEMINI_API_KEY required in live mode")
        if HOSTED and self.mode == "live" and len(self.demo_password) < 16:
            raise ValueError("Hosted live mode requires CURRATOR_DEMO_PASSWORD (16+ characters)")
        if self.enable_motion and (
            not self.robot_operator_token or len(self.robot_operator_token) < 24
        ):
            raise ValueError("Motion requires a random ROBOT_OPERATOR_TOKEN of at least 24 characters")
        if self.robot_transport == "serial" and not self.robot_serial_port:
            raise ValueError("ROBOT_SERIAL_PORT required for serial transport")
