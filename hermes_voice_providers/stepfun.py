"""StepFun ASR and Hermes StreamingTTSProvider implementation."""
from __future__ import annotations
import base64, json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable
import httpx
from ._common import EndpointSettings, env, error, wav
from ._compat import TranscriptionProvider, TTSProvider, StreamingTTSProvider
try:
    from tools.tts_streaming import register as register_streaming
except ImportError:
    def register_streaming(name): return lambda cls: cls

STEPFUN_ENDPOINTS = {"open_platform": "https://api.stepfun.com/v1", "step_plan": "https://api.stepfun.com/step_plan/v1", "international": "https://api.stepfun.ai/v1"}
@dataclass(frozen=True)
class StepFunSettings(EndpointSettings):
    language: str = "auto"; instruction: str = ""; speed: float = 1.0; volume: float = 1.0; sample_rate: int = 24000; max_audio_bytes: int = 25 * 1024 * 1024; max_text_chars: int = 5000; max_stream_bytes: int = 25 * 1024 * 1024; max_transcript_chars: int = 100000
    @classmethod
    def from_env(cls):
        region = env("STEPFUN_REGION", "open_platform").lower(); endpoint = env("STEPFUN_BASE_URL") or STEPFUN_ENDPOINTS.get(region, STEPFUN_ENDPOINTS["open_platform"])
        return cls(endpoint, env("STEPFUN_API_KEY"), float(env("STEPFUN_TIMEOUT", "60")), float(env("STEPFUN_CONNECT_TIMEOUT", "10")), env("STEPFUN_LANGUAGE", "auto"), env("STEPFUN_INSTRUCTION"), float(env("STEPFUN_SPEED", "1")), float(env("STEPFUN_VOLUME", "1")), int(env("STEPFUN_SAMPLE_RATE", "24000")), int(env("STEPFUN_MAX_AUDIO_BYTES", str(25 * 1024 * 1024))), int(env("STEPFUN_MAX_TEXT_CHARS", "5000")), int(env("STEPFUN_MAX_STREAM_BYTES", str(25 * 1024 * 1024))), int(env("STEPFUN_MAX_TRANSCRIPT_CHARS", "100000")))
    @classmethod
    def for_section(cls, section):
        base = cls.from_env(); section = section or {}; preset = section.get("endpoint_preset", env("STEPFUN_REGION", "open_platform"))
        endpoint = section.get("endpoint") or (STEPFUN_ENDPOINTS.get(preset, base.endpoint) if preset != "custom" else base.endpoint)
        return replace(base, endpoint=endpoint)

class StepFunTranscriptionProvider(TranscriptionProvider):
    def __init__(self, settings=None, client_factory: Callable[..., httpx.Client] = httpx.Client): self._settings, self.client_factory = settings, client_factory
    @property
    def settings(self): return self._settings or StepFunSettings.from_env()
    @settings.setter
    def settings(self, value): self._settings = value
    @property
    def name(self): return "stepfun"
    @property
    def display_name(self): return "StepFun"
    def is_available(self): return bool(self.settings.api_key)
    def default_model(self): return "stepaudio-2.5-asr"
    def list_models(self): return [{"id": "stepaudio-2.5-asr", "display": "StepAudio 2.5 ASR", "languages": ["auto"]}, {"id": "step-asr", "display": "Step ASR fallback", "languages": ["auto"]}]
    def get_setup_schema(self): return {"name": self.name, "badge": "StepFun", "env_vars": [{"key": "STEPFUN_API_KEY", "prompt": "StepFun API key", "url": "https://platform.stepfun.com/"}]}
    def transcribe(self, file_path, *, model=None, language=None, **extra):
        path = Path(file_path)
        try:
            if path.stat().st_size > self.settings.max_audio_bytes: raise ValueError("audio exceeds configured size cap")
            return self._sse(path, model or "stepaudio-2.5-asr", language or self.settings.language)
        except Exception as primary:
            try: return self._sse(path, "step-asr", language or self.settings.language)
            except Exception as fallback: return error(self.name, RuntimeError(f"ASR primary failed ({primary}); fallback failed ({fallback})"), self.settings.api_key)
    def _sse(self, path, model, language):
        request = {"audio": {"data": base64.b64encode(path.read_bytes()).decode(), "input": {"transcription": {"language": language, "model": model}, "format": {"type": path.suffix.lstrip(".") or "wav"}}}}
        timeout = httpx.Timeout(self.settings.timeout, connect=self.settings.connect_timeout)
        with self.client_factory(timeout=timeout) as client:
            with client.stream("POST", self.settings.base_url() + "/audio/asr/sse", headers={"Authorization": f"Bearer {self.settings.api_key}", "Accept": "text/event-stream", "Content-Type": "application/json"}, json=request) as response:
                response.raise_for_status(); parts = []; saw_delta = False
                for line in response.iter_lines():
                    if not line or not line.startswith("data:"): continue
                    value = line[5:].strip()
                    if value == "[DONE]": break
                    item = json.loads(value)
                    if isinstance(item.get("delta"), str): parts.append(item["delta"]); saw_delta = True
                    elif not saw_delta and isinstance(item.get("text"), str): parts.append(item["text"])
                    if sum(map(len, parts)) > self.settings.max_transcript_chars: raise ValueError("transcript exceeds configured size cap")
        return {"success": True, "transcript": "".join(parts), "provider": self.name}

@register_streaming("stepfun")
class StepFunStreamingTTSProvider(StreamingTTSProvider):
    sample_rate = 24000; channels = 1; sample_width = 2
    def __init__(self, tts_config: dict, section: dict, websocket_connect=None):
        super().__init__(tts_config, section or {}); self._settings = None; self.websocket_connect = websocket_connect
        self.sample_rate = int(self.section.get("sample_rate", self.settings.sample_rate))
    @property
    def settings(self): return self._settings or StepFunSettings.for_section(self.section)
    @settings.setter
    def settings(self, value): self._settings = value
    @staticmethod
    def available(): return bool(env("STEPFUN_API_KEY"))
    def stream(self, text):
        if len(text) > self.settings.max_text_chars: raise ValueError("text exceeds configured size cap")
        if self.websocket_connect is None:
            from websockets.sync.client import connect as connector
        else: connector = self.websocket_connect
        model = self.section.get("model", "stepaudio-2.5-tts")
        url = self.settings.base_url().replace("https://", "wss://").replace("http://", "ws://") + "/realtime/audio?model=" + model
        with connector(url, additional_headers={"Authorization": f"Bearer {self.settings.api_key}"}, open_timeout=self.settings.connect_timeout, close_timeout=self.settings.connect_timeout) as ws:
            session_id = None
            while True:
                message = ws.recv(timeout=self.settings.timeout)
                item = json.loads(message)
                if item.get("type") == "tts.connection.done": session_id = item.get("data", {}).get("session_id"); break
                if item.get("type") == "tts.response.error": raise RuntimeError(item.get("data", {}).get("error") or "StepFun TTS error")
            if not session_id: raise RuntimeError("StepFun TTS did not establish a session")
            for frame in ({"type": "tts.create", "data": {"session_id": session_id, "voice_id": self.section.get("voice", "default"), "response_format": "pcm", "sample_rate": self.sample_rate, "speed_ratio": float(self.section.get("speed", self.settings.speed)), "volume_ratio": float(self.section.get("volume", self.settings.volume))}}, {"type": "tts.text.delta", "data": {"session_id": session_id, "text": text}}, {"type": "tts.text.done", "data": {"session_id": session_id}}): ws.send(json.dumps(frame))
            emitted = 0
            while True:
                message = ws.recv(timeout=self.settings.timeout)
                item = json.loads(message); event = item.get("type")
                if event == "tts.response.error": raise RuntimeError(item.get("data", {}).get("error") or "StepFun TTS error")
                if event == "tts.response.audio.done": return
                if event == "tts.response.audio.delta" and item.get("data", {}).get("audio"):
                    chunk = base64.b64decode(item["data"]["audio"]); emitted += len(chunk)
                    if emitted > self.settings.max_stream_bytes: raise ValueError("streamed audio exceeds configured size cap")
                    yield chunk

class StepFunTTSProvider(TTSProvider):
    """File-oriented Hermes TTS provider backed by the streaming PCM protocol."""
    def __init__(self, settings=None, streamer_factory=StepFunStreamingTTSProvider): self._settings, self.streamer_factory = settings, streamer_factory
    @property
    def settings(self): return self._settings or StepFunSettings.from_env()
    @settings.setter
    def settings(self, value): self._settings = value
    @property
    def name(self): return "stepfun"
    @property
    def display_name(self): return "StepFun"
    def is_available(self): return bool(self.settings.api_key)
    def list_models(self): return [{"id": "stepaudio-2.5-tts", "display": "StepAudio 2.5 TTS", "languages": ["zh", "en"]}]
    def list_voices(self): return [{"id": "default", "display": "Default", "language": "multi"}]
    def get_setup_schema(self): return {"name": self.name, "badge": "StepFun", "env_vars": [{"key": "STEPFUN_API_KEY", "prompt": "StepFun API key"}]}
    def synthesize(self, text, output_path, *, voice=None, model=None, speed=None, format="wav", **extra):
        if len(text) > self.settings.max_text_chars: raise ValueError("text exceeds configured size cap")
        section = {"voice": voice or "default", "model": model or "stepaudio-2.5-tts", "speed": speed or self.settings.speed, **extra}
        try:
            pcm = b"".join(self.streamer_factory({}, section).stream(text))
            if format.lower() in {"pcm", "s16le"}:
                Path(output_path).write_bytes(pcm); return str(output_path)
            target = Path(output_path) if format.lower() == "wav" else Path(output_path).with_suffix(".wav")
            return wav(pcm, str(target), self.settings.sample_rate)
        except Exception as exc:
            raise RuntimeError(error(self.name, exc, self.settings.api_key)["error"]) from exc
