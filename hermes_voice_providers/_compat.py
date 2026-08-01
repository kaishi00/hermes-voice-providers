"""Hermes ABC imports with tiny standalone fallbacks for local testing."""
from abc import ABC, abstractmethod
try:
    from agent.transcription_provider import TranscriptionProvider
except ImportError:
    class TranscriptionProvider(ABC):
        @abstractmethod
        def transcribe(self, file_path, *, model=None, language=None, **extra): ...
try:
    from agent.tts_provider import TTSProvider
except ImportError:
    class TTSProvider(ABC):
        @abstractmethod
        def synthesize(self, text, output_path, *, voice=None, model=None, speed=None, format="mp3", **extra): ...
try:
    from tools.tts_streaming import StreamingTTSProvider
except ImportError:
    class StreamingTTSProvider(ABC):
        def __init__(self, tts_config, section): self.tts_config, self.section = tts_config, section
        @abstractmethod
        def stream(self, text, *, voice=None, model=None, format="pcm", **extra): ...
