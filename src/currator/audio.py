"""Bounded audio checks at the upload and generated-speech boundaries."""
from __future__ import annotations

import base64
import io
import struct
import wave

MAX_VOICE_BASE64 = 3_200_000


def pcm_parts(raw: bytes) -> tuple[tuple[int, int, int], bytes]:
    """Verify an uncompressed WAV, including its declared frame count."""
    if (raw[:4] != b"RIFF" or raw[8:12] != b"WAVE"
            or int.from_bytes(raw[4:8], "little") + 8 != len(raw)):
        raise ValueError("Invalid RIFF size or format")
    try:
        with wave.open(io.BytesIO(raw), "rb") as reader:
            channels, width, rate, count = reader.getparams()[:4]
            if not (1 <= channels <= 2 and 1 <= width <= 4 and 8000 <= rate <= 192000):
                raise ValueError("Unsupported PCM parameters")
            frames = reader.readframes(count + 1)
    except (wave.Error, EOFError, struct.error, RuntimeError, OverflowError) as exc:
        raise ValueError("Invalid WAV") from exc
    if not count or len(frames) != count * width * channels:
        raise ValueError("Empty or incomplete PCM data")
    return (channels, width, rate), frames


def pcm_voice_url(samples: bytes) -> str:
    """Wrap a completed 24 kHz mono speech stream for the public greeting cache."""
    if not samples or len(samples) % 2 or len(samples) > MAX_VOICE_BASE64 * 3 // 4:
        raise ValueError("Invalid speech samples")
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        writer.writeframes(samples)
    return "data:audio/wav;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def voice_url(clips: list[str]) -> str:
    """Combine adjacent PCM clips without playing another RIFF header as audio."""
    if not clips or sum(len(clip) for clip in clips) > MAX_VOICE_BASE64:
        raise ValueError("Missing or oversized speech")
    first, initial = pcm_parts(base64.b64decode(clips[0], validate=True))
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setparams((*first, 0, "NONE", "not compressed"))
        writer.writeframesraw(initial)
        for clip in clips[1:]:
            params, frames = pcm_parts(base64.b64decode(clip, validate=True))
            if first != params:
                raise ValueError("Inconsistent audio formats")
            writer.writeframesraw(frames)
    return "data:audio/wav;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def _mp3(raw: bytes) -> bool:
    offset = 0
    if raw.startswith(b"ID3"):
        if len(raw) < 10 or any(value >= 128 for value in raw[6:10]):
            return False
        offset = 10 + sum(value << shift for value, shift in zip(raw[6:10], (21, 14, 7, 0)))
    if len(raw) < offset + 4:
        return False
    sync, version_layer, rates = raw[offset:offset + 3]
    version = (version_layer >> 3) & 3
    bitrate, frequency = rates >> 4, (rates >> 2) & 3
    if (sync != 255 or version_layer & 0xE6 != 0xE2 or version == 1
            or bitrate in (0, 15) or frequency == 3):
        return False
    kbps = ((0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
            if version == 3 else (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160))
    hz = (44100, 48000, 32000)[frequency] >> {3: 0, 2: 1, 0: 2}[version]
    frame = (144000 if version == 3 else 72000) * kbps[bitrate] // hz + ((rates >> 1) & 1)
    return offset + frame <= len(raw)


def valid_recording(raw: bytes, mime: str) -> bool:
    """Check the declared container and audio payload before any provider call.

    Compressed formats are screened for framing and audio markers, not decoded here.
    """
    if mime in {"audio/wav", "audio/x-wav"}:
        try:
            (_, width, _), samples = pcm_parts(raw)
        except ValueError:
            return False
        silence = b"\x80" if width == 1 else b"\x00"
        return samples.count(silence) != len(samples)
    if len(raw) < 40:
        return False
    if mime in {"audio/mpeg", "audio/mp3"}:
        return _mp3(raw)
    if mime == "audio/webm":
        return (raw.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in raw[:256]
                and b"\x18\x53\x80\x67" in raw
                and (b"A_OPUS" in raw or b"A_VORBIS" in raw)
                and b"\x1f\x43\xb6\x75" in raw[:-8])
    if mime == "audio/ogg":
        return (raw.startswith(b"OggS\x00") and raw[26] > 0
                and (b"OpusHead" in raw[:512] or b"\x01vorbis" in raw[:512]
                     or b"\x7fFLAC" in raw[:512])
                and raw.find(b"OggS\x00", 27, len(raw) - 27) >= 0)
    if mime == "audio/flac":
        return (raw.startswith(b"fLaC") and raw[4] & 127 == 0 and raw[5:8] == b"\x00\x00\x22"
                and (b"\xff\xf8" in raw[42:-4] or b"\xff\xf9" in raw[42:-4]))
    if mime in {"audio/mp4", "audio/m4a", "audio/x-m4a"}:
        return (raw[4:8] == b"ftyp" and 12 <= int.from_bytes(raw[:4], "big") <= len(raw)
                and b"moov" in raw and b"soun" in raw and b"mdat" in raw[:-4])
    return False
