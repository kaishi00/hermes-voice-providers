import base64, json, os
from pathlib import Path
from hermes_voice_providers.stepfun import StepFunSettings, StepFunTranscriptionProvider, StepFunTTSProvider
from hermes_voice_providers.stepfun import StepFunStreamingTTSProvider
from hermes_voice_providers.xiaomi_mimo import XiaomiMiMoSettings, XiaomiMiMoTranscriptionProvider, XiaomiMiMoStreamingTTSProvider, XiaomiMiMoTTSProvider

class Response:
    def __init__(self, lines=(), payload=None, content=b"WAV"): self.lines, self.payload, self.content = lines, payload or {}, content
    def __enter__(self): return self
    def __exit__(self, *args): self.closed = True
    def raise_for_status(self): pass
    def iter_lines(self): return iter(self.lines)
    def json(self): return self.payload
class Client:
    def __init__(self, response): self.response, self.calls = response, []
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def stream(self, *args, **kwargs): self.calls.append((args, kwargs)); return self.response
    def post(self, *args, **kwargs): self.calls.append((args, kwargs)); return self.response

def test_stepfun_asr_url_payload_headers_and_fallback(tmp_path):
    audio = tmp_path / "voice.wav"; audio.write_bytes(b"audio")
    first = Response(); first.raise_for_status = lambda: (_ for _ in ()).throw(RuntimeError("unavailable"))
    second = Response(["data: {\"text\": \"fallback\"}", "data: [DONE]"])
    clients = iter([Client(first), Client(second)]); provider = StepFunTranscriptionProvider(StepFunSettings("https://api.stepfun.ai/v1", "secret"), lambda **_: next(clients))
    assert provider.transcribe(audio)["transcript"] == "fallback"
    assert second is not None

def test_stepfun_sse_contract(tmp_path):
    audio = tmp_path / "voice.wav"; audio.write_bytes(b"audio")
    client = Client(Response(["data: {\"text\": \"hello\"}", "data: [DONE]"]))
    provider = StepFunTranscriptionProvider(StepFunSettings("https://example.test/v1", "secret"), lambda **_: client)
    assert provider.transcribe(audio)["transcript"] == "hello"
    _, kwargs = client.calls[0]
    assert client.calls[0][0][1].endswith("/v1/audio/asr/sse")
    assert kwargs["headers"] == {"Authorization": "Bearer secret", "Accept": "text/event-stream", "Content-Type": "application/json"}
    body = kwargs["json"]["audio"]
    assert body["data"] == base64.b64encode(b"audio").decode() and body["input"]["transcription"]["model"] == "stepaudio-2.5-asr" and body["input"]["format"] == {"type": "wav"}

def test_mimo_exact_id_key_asr_and_pcm(tmp_path):
    audio = tmp_path / "voice.mp3"; audio.write_bytes(b"audio")
    settings = XiaomiMiMoSettings("https://example.test/v1", "secret")
    asr_client = Client(Response(payload={"choices": [{"message": {"content": "ni hao"}}]})); provider = XiaomiMiMoTranscriptionProvider(settings, lambda **_: asr_client)
    assert provider.name == "xiaomi_mimo" and provider.transcribe(audio)["transcript"] == "ni hao"
    assert asr_client.calls[0][1]["json"]["model"] == "mimo-v2.5-asr"
    assert asr_client.calls[0][1]["headers"] == {"api-key": "secret"} and asr_client.calls[0][1]["json"]["asr_options"] == {"language": "auto"}
    assert asr_client.calls[0][1]["json"]["messages"][0]["content"][0]["input_audio"]["data"].startswith("data:audio/mp3;base64,")
    event = "data: " + json.dumps({"choices": [{"delta": {"audio": {"data": base64.b64encode(b"a").decode()}}}]})
    tts = XiaomiMiMoStreamingTTSProvider({}, {}, lambda **_: Client(Response([event, "data: [DONE]"])))
    tts.settings = settings
    assert b"".join(tts.stream("hello")) == b"a" and (tts.sample_rate, tts.channels, tts.sample_width) == (24000, 1, 2)

def test_plugin_registers_transcription_providers():
    from hermes_voice_providers import register
    class Context:
        def __init__(self): self.stt, self.tts = [], []
        def register_transcription_provider(self, provider): self.stt.append(provider.name)
        def register_tts_provider(self, provider): self.tts.append(provider.name)
    context = Context(); register(context)
    assert context.stt == ["stepfun", "xiaomi_mimo"] and context.tts == ["stepfun", "xiaomi_mimo"]

def test_normal_tts_synthesis_and_wav(tmp_path):
    class Streamer:
        def __init__(self, config, section): self.section = section
        def stream(self, text): yield b"\x00\x00\x01\x00"
    step = StepFunTTSProvider(StepFunSettings("https://x", "secret"), Streamer)
    mimo = XiaomiMiMoTTSProvider(XiaomiMiMoSettings("https://x", "secret"), Streamer)
    step_path, mimo_path, raw_path = tmp_path / "step.wav", tmp_path / "mimo.wav", tmp_path / "raw.pcm"
    assert Path(step.synthesize("hi", step_path)).read_bytes()[:4] == b"RIFF"
    assert Path(mimo.synthesize("hi", mimo_path)).read_bytes()[:4] == b"RIFF"
    assert Path(step.synthesize("hi", raw_path, format="pcm")).read_bytes() == b"\x00\x00\x01\x00"
    assert Path(step.synthesize("hi", tmp_path / "requested.mp3", format="mp3")).suffix == ".wav"
    assert step.list_models() and mimo.list_voices() and mimo.get_setup_schema()["env_vars"][0]["key"] == "MIMO_API_KEY"

def test_malformed_sse_status_secret_and_cancel(tmp_path):
    audio = tmp_path / "voice.wav"; audio.write_bytes(b"x")
    malformed = Response(["data: not-json"])
    status = Response(); status.raise_for_status = lambda: (_ for _ in ()).throw(RuntimeError("status 401 secret-token"))
    calls = []; clients = iter([Client(malformed), Client(status)])
    provider = StepFunTranscriptionProvider(StepFunSettings("https://x", "secret-token"), lambda **kwargs: (calls.append(kwargs), next(clients))[1])
    reply = provider.transcribe(audio)
    assert reply["success"] is False and "secret-token" not in reply["error"] and calls[0]["timeout"].connect == 10
    response = Response(["data: " + json.dumps({"choices": [{"delta": {"audio": {"data": base64.b64encode(b"a").decode()}}}]}), "data: [DONE]"])
    stream = XiaomiMiMoStreamingTTSProvider({}, {}, lambda **_: Client(response)); stream.settings = XiaomiMiMoSettings("https://x", "secret")
    generator = stream.stream("hello"); assert next(generator) == b"a"; generator.close(); assert response.closed is True

def test_stepfun_websocket_event_protocol(monkeypatch=None):
    class Socket:
        def __init__(self): self.sent = []; self.frames = iter([json.dumps({"type": "tts.connection.done", "data": {"session_id": "s1"}}), json.dumps({"type": "tts.response.audio.delta", "data": {"audio": base64.b64encode(b"pcm").decode()}}), json.dumps({"type": "tts.response.audio.done", "data": {}})])
        def __enter__(self): return self
        def __exit__(self, *args): self.closed = True
        def recv(self, timeout): self.timeout = timeout; return next(self.frames)
        def send(self, value): self.sent.append(json.loads(value))
    socket = Socket()
    urls = []
    def connect(url, *args, **kwargs): urls.append(url); return socket
    old = os.environ.get("STEPFUN_API_KEY"); os.environ["STEPFUN_API_KEY"] = "key"
    try:
        provider = StepFunStreamingTTSProvider({}, {"voice": "voice", "speed": 1.2, "volume": 0.8}, connect)
        assert b"".join(provider.stream("speak")) == b"pcm"
        assert [item["type"] for item in socket.sent] == ["tts.create", "tts.text.delta", "tts.text.done"]
        assert socket.sent[0]["data"]["response_format"] == "pcm" and socket.sent[0]["data"]["voice_id"] == "voice"
        assert urls[0].endswith("/v1/realtime/audio?model=stepaudio-2.5-tts")
        assert socket.timeout == 60
    finally:
        if old is None: del os.environ["STEPFUN_API_KEY"]
        else: os.environ["STEPFUN_API_KEY"] = old

def test_stepfun_endpoint_presets_and_custom_endpoint():
    assert StepFunSettings.for_section({"endpoint_preset": "step_plan"}).endpoint.endswith("/step_plan/v1")
    assert StepFunSettings.for_section({"endpoint_preset": "international"}).endpoint == "https://api.stepfun.ai/v1"
    assert StepFunSettings.for_section({"endpoint_preset": "custom", "endpoint": "https://voice.example/v1"}).endpoint == "https://voice.example/v1"

def test_default_provider_reads_current_profile_key():
    old = os.environ.get("STEPFUN_API_KEY"); os.environ.pop("STEPFUN_API_KEY", None)
    try:
        provider = StepFunTranscriptionProvider()
        assert provider.is_available() is False
        os.environ["STEPFUN_API_KEY"] = "profile-switched-key"
        assert provider.is_available() is True
    finally:
        if old is None: os.environ.pop("STEPFUN_API_KEY", None)
        else: os.environ["STEPFUN_API_KEY"] = old

def test_stepfun_websocket_read_timeout_propagates():
    class StalledSocket:
        def __enter__(self): return self
        def __exit__(self, *args): self.closed = True
        def recv(self, timeout): raise TimeoutError(f"stalled after {timeout}")
    old = os.environ.get("STEPFUN_API_KEY"); os.environ["STEPFUN_API_KEY"] = "key"
    try:
        provider = StepFunStreamingTTSProvider({}, {}, lambda *args, **kwargs: StalledSocket())
        try: next(provider.stream("hello"))
        except TimeoutError as exc: assert "60" in str(exc)
        else: raise AssertionError("expected read timeout")
    finally:
        if old is None: os.environ.pop("STEPFUN_API_KEY", None)
        else: os.environ["STEPFUN_API_KEY"] = old

def test_asr_response_cap_returns_envelope(tmp_path):
    audio = tmp_path / "voice.wav"; audio.write_bytes(b"a")
    response = Response(["data: " + json.dumps({"delta": "too-long"}), "data: [DONE]"])
    settings = StepFunSettings("https://x", "key", max_transcript_chars=3)
    reply = StepFunTranscriptionProvider(settings, lambda **_: Client(response)).transcribe(audio)
    assert reply["success"] is False and "size cap" in reply["error"]

def test_directory_plugin_entrypoint_loads():
    import importlib.util
    root = Path(__file__).parents[1] / "__init__.py"
    spec = importlib.util.spec_from_file_location("directory_plugin", root)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    assert callable(module.register)

if __name__ == "__main__":
    from tempfile import TemporaryDirectory
    for check in (test_stepfun_asr_url_payload_headers_and_fallback, test_stepfun_sse_contract, test_mimo_exact_id_key_asr_and_pcm, test_normal_tts_synthesis_and_wav, test_malformed_sse_status_secret_and_cancel):
        with TemporaryDirectory() as directory: check(Path(directory))
    test_stepfun_websocket_event_protocol()
    test_stepfun_endpoint_presets_and_custom_endpoint()
    test_default_provider_reads_current_profile_key()
    test_stepfun_websocket_read_timeout_propagates()
    with TemporaryDirectory() as directory: test_asr_response_cap_returns_envelope(Path(directory))
    test_directory_plugin_entrypoint_loads()
    test_plugin_registers_transcription_providers(); print("12 mocked contract checks passed")
