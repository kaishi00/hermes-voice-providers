from __future__ import annotations
import base64, json, os, wave
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()

def redact(value: str) -> str:
    if not value: return "<missing>"
    return value[:4] + "…" + value[-2:] if len(value) > 7 else "<redacted>"

def error(provider: str, exc: Exception, secret: str = "") -> dict:
    # Never leak bearer tokens returned in remote error text.
    text = str(exc)
    for marker in ("Bearer ", "Authorization: "):
        if marker in text: text = text.split(marker, 1)[0] + marker + "<redacted>"
    if secret:
        text = text.replace(secret, "<redacted>")
    return {"success": False, "transcript": "", "provider": provider, "error": f"{provider} failed: {text}"}

def wav(pcm: bytes, path: str, sample_rate: int = 24000) -> str:
    with wave.open(path, "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(sample_rate); out.writeframes(pcm)
    return path

def decode_delta(value: str) -> bytes:
    try: return base64.b64decode(value)
    except Exception: return value.encode()

@dataclass(frozen=True)
class EndpointSettings:
    endpoint: str
    api_key: str
    timeout: float = 60.0
    connect_timeout: float = 10.0
    def base_url(self) -> str: return self.endpoint.rstrip("/")
