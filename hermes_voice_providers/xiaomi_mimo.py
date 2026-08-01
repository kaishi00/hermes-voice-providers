from __future__ import annotations
import base64, json, io, wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
import httpx
from ._common import EndpointSettings, decode_delta, env, error, wav
from ._compat import TranscriptionProvider, TTSProvider, StreamingTTSProvider
try:
    from tools.tts_streaming import register as register_streaming
except ImportError:
    def register_streaming(name): return lambda cls: cls
MIMO_VOICES = [{"id": value, "display": value, "language": "multi"} for value in ("mimo_default", "冰糖", "茉莉", "苏打", "白桦", "Mia", "Chloe", "Milo", "Dean")]
@dataclass(frozen=True)
class XiaomiMiMoSettings(EndpointSettings):
    language: str = "auto"; delivery_instructions: str = ""; max_audio_bytes: int = 10 * 1024 * 1024; max_text_chars: int = 5000; max_stream_bytes: int = 25 * 1024 * 1024; max_transcript_chars: int = 100000
    @classmethod
    def from_env(cls): return cls(env("MIMO_BASE_URL", "https://api.xiaomimimo.com/v1"), env("MIMO_API_KEY"), float(env("MIMO_TIMEOUT", "60")), float(env("MIMO_CONNECT_TIMEOUT", "10")), env("MIMO_LANGUAGE", "auto"), env("MIMO_DELIVERY_INSTRUCTIONS"), int(env("MIMO_MAX_AUDIO_BYTES", str(10 * 1024 * 1024))), int(env("MIMO_MAX_TEXT_CHARS", "5000")), int(env("MIMO_MAX_STREAM_BYTES", str(25 * 1024 * 1024))), int(env("MIMO_MAX_TRANSCRIPT_CHARS", "100000")))
class XiaomiMiMoTranscriptionProvider(TranscriptionProvider):
    def __init__(self, settings=None, client_factory: Callable[..., httpx.Client] = httpx.Client): self._settings, self.client_factory = settings, client_factory
    @property
    def settings(self): return self._settings or XiaomiMiMoSettings.from_env()
    @settings.setter
    def settings(self, value): self._settings = value
    @property
    def name(self): return "xiaomi_mimo"
    @property
    def display_name(self): return "Xiaomi MiMo"
    def is_available(self): return bool(self.settings.api_key)
    def default_model(self): return "mimo-v2.5-asr"
    def list_models(self): return [{"id": "mimo-v2.5-asr", "display": "MiMo v2.5 ASR", "languages": ["auto"]}]
    def transcribe(self, file_path, *, model=None, language=None, **extra):
        try:
            path = Path(file_path)
            if path.stat().st_size > self.settings.max_audio_bytes: raise ValueError("audio exceeds configured size cap")
            audio_format = path.suffix.lstrip(".") or "wav"; audio = f"data:audio/{audio_format};base64," + base64.b64encode(path.read_bytes()).decode(); content = [{"type": "input_audio", "input_audio": {"data": audio}}]
            with self.client_factory(timeout=self.settings.timeout) as client:
                r = client.post(self.settings.base_url() + "/chat/completions", headers={"api-key": self.settings.api_key}, json={"model": model or "mimo-v2.5-asr", "messages": [{"role": "user", "content": content}], "asr_options": {"language": language or self.settings.language}}); r.raise_for_status()
            transcript = r.json()["choices"][0]["message"]["content"]
            if len(transcript) > self.settings.max_transcript_chars: raise ValueError("transcript exceeds configured size cap")
            return {"success": True, "transcript": transcript, "provider": self.name}
        except Exception as exc: return error(self.name, exc, self.settings.api_key)
@register_streaming("xiaomi_mimo")
class XiaomiMiMoStreamingTTSProvider(StreamingTTSProvider):
    sample_rate = 24000; channels = 1; sample_width = 2
    def __init__(self, tts_config: dict, section: dict, client_factory=httpx.Client): super().__init__(tts_config, section or {}); self._settings, self.client_factory = None, client_factory
    @property
    def settings(self): return self._settings or XiaomiMiMoSettings.from_env()
    @settings.setter
    def settings(self, value): self._settings = value
    @staticmethod
    def available(): return bool(env("MIMO_API_KEY"))
    def stream(self, text):
        if len(text) > self.settings.max_text_chars: raise ValueError("text exceeds configured size cap")
        messages = []
        instruction = self.section.get("delivery_instructions", self.settings.delivery_instructions)
        if instruction: messages.append({"role": "user", "content": instruction})
        messages.append({"role": "assistant", "content": text})
        payload = {"model": self.section.get("model", "mimo-v2.5-tts"), "stream": True, "messages": messages, "audio": {"voice": self.section.get("voice", "mimo_default"), "format": "pcm16", "sample_rate": 24000}, "language": self.section.get("language", self.settings.language)}
        emitted = False; total = 0
        try:
            with self.client_factory(timeout=httpx.Timeout(self.settings.timeout, connect=self.settings.connect_timeout)) as client:
                with client.stream("POST", self.settings.base_url() + "/chat/completions", headers={"api-key": self.settings.api_key, "Accept": "text/event-stream"}, json=payload) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        if line and line.startswith("data:"):
                            value = line[5:].strip()
                            if value == "[DONE]": return
                            audio = json.loads(value).get("choices", [{}])[0].get("delta", {}).get("audio", {})
                            if isinstance(audio, dict) and audio.get("data"):
                                chunk = decode_delta(audio["data"]); total += len(chunk)
                                if total > self.settings.max_stream_bytes: raise ValueError("streamed audio exceeds configured size cap")
                                emitted = True; yield chunk
        except Exception:
            if emitted: raise
            with self.client_factory(timeout=self.settings.timeout) as client:
                fallback = dict(payload); fallback["stream"] = False; fallback["audio"] = dict(payload["audio"], format="wav")
                response = client.post(self.settings.base_url() + "/chat/completions", headers={"api-key": self.settings.api_key}, json=fallback); response.raise_for_status()
            encoded = response.json()["choices"][0]["message"]["audio"]["data"]
            wav_bytes = base64.b64decode(encoded)
            with wave.open(io.BytesIO(wav_bytes), "rb") as source:
                pcm = source.readframes(source.getnframes())
            if len(pcm) > self.settings.max_stream_bytes: raise ValueError("streamed audio exceeds configured size cap")
            yield pcm

class XiaomiMiMoTTSProvider(TTSProvider):
    def __init__(self, settings=None, streamer_factory=XiaomiMiMoStreamingTTSProvider): self._settings, self.streamer_factory = settings, streamer_factory
    @property
    def settings(self): return self._settings or XiaomiMiMoSettings.from_env()
    @settings.setter
    def settings(self, value): self._settings = value
    @property
    def name(self): return "xiaomi_mimo"
    @property
    def display_name(self): return "Xiaomi MiMo"
    def is_available(self): return bool(self.settings.api_key)
    def list_models(self): return [{"id": "mimo-v2.5-tts", "display": "MiMo v2.5 TTS", "languages": ["zh", "en"]}]
    def list_voices(self): return list(MIMO_VOICES)
    def get_setup_schema(self): return {"name": self.name, "badge": "Xiaomi MiMo", "env_vars": [{"key": "MIMO_API_KEY", "prompt": "MiMo API key"}]}
    def synthesize(self, text, output_path, *, voice=None, model=None, speed=None, format="wav", **extra):
        if len(text) > self.settings.max_text_chars: raise ValueError("text exceeds configured size cap")
        section = {"voice": voice or "mimo_default", "model": model or "mimo-v2.5-tts", **extra}
        try:
            pcm = b"".join(self.streamer_factory({}, section).stream(text))
            if format.lower() in {"pcm", "s16le"}:
                Path(output_path).write_bytes(pcm); return str(output_path)
            target = Path(output_path) if format.lower() == "wav" else Path(output_path).with_suffix(".wav")
            return wav(pcm, str(target), 24000)
        except Exception as exc:
            raise RuntimeError(error(self.name, exc, self.settings.api_key)["error"]) from exc
