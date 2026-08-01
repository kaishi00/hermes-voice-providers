# Hermes Voice Providers

Community-maintained ASR and TTS adapters for [Hermes Agent](https://github.com/NousResearch/hermes-agent). The package currently supports StepFun and Xiaomi MiMo and is intended to be a small, readable foundation for adding other hosted or self-hosted models.

Install this package (`pip install .`) or place this directory, including `plugin.yaml`, under the Hermes plugins directory. The `hermes_agent.plugins` entry point and directory-plugin entrypoint both resolve to `hermes_voice_providers.register`. It registers `stepfun` and `xiaomi_mimo` transcription and standard file TTS providers; the separate streaming classes register at import time.

After a pip installation, enable the entry point with `hermes plugins enable hermes_voice_providers`. For a directory installation, enable the manifest name with `hermes plugins enable hermes-voice-providers`. Restart the Hermes host after enabling either installation.

## Configuration

Set `STEPFUN_API_KEY` or `MIMO_API_KEY`. Both accept `*_BASE_URL`, `*_TIMEOUT`, and `*_CONNECT_TIMEOUT`; all are typed when loaded. StepFun also accepts `STEPFUN_REGION` (`open_platform`, `step_plan`, `international`), `STEPFUN_LANGUAGE`, `STEPFUN_INSTRUCTION`, `STEPFUN_SPEED`, `STEPFUN_VOLUME`, and `STEPFUN_SAMPLE_RATE`. Xiaomi accepts `MIMO_LANGUAGE` and `MIMO_DELIVERY_INSTRUCTIONS`.

StepFun ASR first uses `stepaudio-2.5-asr` SSE and falls back to `step-asr`. StepFun TTS uses `stepaudio-2.5-tts` over WebSocket and yields PCM. Xiaomi ASR sends base64 audio through Chat Completions with `mimo-v2.5-asr`; Xiaomi TTS streams 24 kHz PCM deltas from `mimo-v2.5-tts`, with a WAV endpoint fallback. `synthesize()` writes a PCM WAV file for either service.

HTTP requests have connect and total timeouts. Error envelopes redact authorization text; no key is logged. Streaming iterators stop immediately when Hermes stops consuming them, and WebSocket contexts close on cancellation.

The normal Hermes TTS/STT dispatcher supplies root-level voice, model, language, and speed arguments. Streaming TTS additionally receives its provider section, so endpoint presets, custom endpoints, delivery instructions, and StepFun rendering controls are configured there. Default-constructed plugin instances read their environment again for each request, allowing profile-scoped keys without re-registering providers.

## Adding a provider

Implement the small Hermes transcription/TTS adapter surface in a new module, register it from `hermes_voice_providers.__init__`, and add contract tests using mocked HTTP, SSE, or WebSocket clients. Keep credentials in environment variables only—never in source, fixtures, issue reports, or recorded responses.
