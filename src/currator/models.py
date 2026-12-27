"""API types shared by the browser and hardware bridge."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field, StringConstraints

Language = Literal["rw", "en"]


def _plan_language(code: object) -> object:
    if isinstance(code, str) and code.isalpha() and len(code) in (2, 3):
        return {"rw": "rw", "en": "en", "kin": "rw", "eng": "en"}.get(code.lower(), "other")
    return code


PlanLanguage = Annotated[Literal["rw", "en", "other"], BeforeValidator(_plan_language)]
ChatText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)]


class ChatTurn(BaseModel):
    role: Literal["user", "model"]
    text: ChatText


class ChatRequest(BaseModel):
    text: ChatText
    language: Literal["auto", "rw", "en"] = "rw"
    session_id: str | None = Field(default=None, pattern=r"^[\w-]{1,64}$")
    retrieval: Literal["auto", "on", "off"] = "auto"
    history: list[ChatTurn] | None = Field(default=None, max_length=6)
    include_audio: bool = False
    stream_voice: bool = False
    venue_demo: bool = False
    allow_pindo_voice: bool = False
    segmented_audio: bool = False
    latency_budget_ms: int | None = Field(default=None, ge=500, le=15_000)


class Source(BaseModel):
    label: str
    url: str


class ChatResponse(BaseModel):
    reply: str
    language: Language
    source_mode: str = "none"
    sources: list[Source] = Field(default_factory=list)
    simulated: bool = False
    directions: list[str] = Field(default_factory=list)
    audio_url: str | None = None
    voice_provider: Literal["currator", "pindo"] | None = None
    remaining_speech: str = ""
    audio_error: str | None = None


class TranscriptionResponse(BaseModel):
    text: str
    language: Literal["auto", "rw", "en"]
    simulated: bool = False
    needs_confirmation: bool = False
    detected_language: str | None = None


class RobotCommand(BaseModel):
    action: Literal["stop", "drive", "turn", "auto_step"]
    speed: float = Field(default=0.10, ge=0, le=0.15)
    duration_ms: int = Field(default=400, ge=100, le=750)


class SensorTelemetry(BaseModel):
    front_cm: float = Field(ge=0, le=10000)
    left_cm: float = Field(ge=0, le=10000)
    right_cm: float = Field(ge=0, le=10000)
    bumper_pressed: bool = False
    emergency_stop: bool = False


class RobotResult(BaseModel):
    accepted: bool
    action: str
    transport: str
    simulated: bool
    reason: str = ""
