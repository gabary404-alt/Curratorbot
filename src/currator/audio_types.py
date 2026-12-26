"""Content types for recorded audio sent by the command-line tools."""

import mimetypes
from pathlib import Path


def recording_mime(path: Path, default: str = "application/octet-stream") -> str:
    suffix = path.suffix.lower()
    if suffix in {".webm", ".mp4"}:
        return "audio/" + suffix[1:]
    return mimetypes.guess_type(path.name)[0] or default
