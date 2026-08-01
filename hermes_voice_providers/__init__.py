"""Drop-in Python voice providers for Hermes Agent."""
from .stepfun import StepFunTranscriptionProvider, StepFunStreamingTTSProvider, StepFunTTSProvider
from .xiaomi_mimo import XiaomiMiMoTranscriptionProvider, XiaomiMiMoStreamingTTSProvider, XiaomiMiMoTTSProvider

def register(ctx):
    """Hermes plugin entrypoint (called by the plugin loader)."""
    ctx.register_transcription_provider(StepFunTranscriptionProvider())
    ctx.register_tts_provider(StepFunTTSProvider())
    ctx.register_transcription_provider(XiaomiMiMoTranscriptionProvider())
    ctx.register_tts_provider(XiaomiMiMoTTSProvider())

__all__ = ["register", "StepFunTranscriptionProvider", "StepFunTTSProvider", "StepFunStreamingTTSProvider", "XiaomiMiMoTranscriptionProvider", "XiaomiMiMoTTSProvider", "XiaomiMiMoStreamingTTSProvider"]
