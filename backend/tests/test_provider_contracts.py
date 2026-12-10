import json

import httpx
import pytest

from app.providers.contracts import CloudflareAdapter, GoogleBatchAdapter, GoogleRecognizeAdapter, GuardedHTTP, OpenRouterAdapter, ProviderFailure, normalize

TEXT = " 어, 아닌데. 3.0 kg · 5 m/s,  그대로야. "


def guarded(handler, allow=True):
    return GuardedHTTP(httpx.Client(transport=httpx.MockTransport(handler)), allow_external=allow)


def test_cloudflare_independent_audio_request_and_unchanged_text():
    def handler(request):
        payload = json.loads(request.content)
        assert str(request.url).endswith("/ai/run/@cf/openai/whisper-large-v3-turbo")
        assert payload == {"audio": "YWJj", "language": "ko", "task": "transcribe", "vad_filter": False}
        return httpx.Response(200, json={"success": True, "result": {"text": TEXT, "segments": [{"text": TEXT, "start": 1.25, "end": 2.5, "avg_logprob": -.2}]}})
    raw, result = CloudflareAdapter(guarded(handler), "a" * 32, "test-only-token").transcribe(b"abc")
    assert result.text == result.segments[0].text == TEXT
    assert result.segments[0].start_ms == 1250
    assert result.segments[0].confidence is None
    assert raw["success"] is True


def test_openrouter_stt_not_chat_and_no_invented_timestamps():
    def handler(request):
        assert str(request.url) == "https://openrouter.ai/api/v1/audio/transcriptions"
        body = json.loads(request.content)
        assert body["model"] == "qwen/qwen3-asr-1.7b"
        assert body["input_audio"] == {"data": "YWJj", "format": "wav"}
        assert "messages" not in body and "prompt" not in body
        assert request.headers["Authorization"] == "Bearer test-only-token"
        assert body["response_format"] == "verbose_json"
        assert "timestamp_granularities" not in body
        assert body["provider"] == {"zdr": True, "data_collection": "deny"}
        return httpx.Response(200, json={"text": TEXT})
    _, result = OpenRouterAdapter(guarded(handler), "test-only-token").transcribe(b"abc")
    assert result.text == TEXT
    assert result.segments[0].start_ms is None
    assert result.segments[0].timestamp_source == "unknown"


def test_google_submit_poll_and_inline_result():
    prefix = "projects/test-project/locations/us-central1"
    operation = prefix + "/operations/op_1"
    count = 0
    def handler(request):
        nonlocal count
        count += 1
        assert request.url.host == "us-central1-speech.googleapis.com"
        if request.method == "POST":
            payload = json.loads(request.content)
            assert payload["files"] == [{"uri": "gs://test-bucket/audio.wav"}]
            assert payload["recognitionOutputConfig"] == {"inlineResponseConfig": {}}
            assert payload["processingStrategy"] == "DYNAMIC_BATCHING"
            return httpx.Response(200, json={"name": operation})
        if count == 2:
            return httpx.Response(200, json={"done": False})
        return httpx.Response(200, json={"done": True, "response": {"results": {"gs://test-bucket/audio.wav": {"inlineResult": {"transcript": {"results": [
            {"alternatives": [{"transcript": TEXT, "confidence": .8, "words": [{"startOffset": "1.2s", "endOffset": "2.4s"}]}]}
        ]}}}}}})
    adapter = GoogleBatchAdapter(guarded(handler), prefix + "/recognizers/_", "long", "test-only-token")
    name, _ = adapter.submit("gs://test-bucket/audio.wav")
    assert name == operation
    assert adapter.poll(name)[1] is None
    result = adapter.poll(name)[1]
    assert result.text == TEXT and result.segments[0].confidence == .8
    assert result.segments[0].start_ms == 1200
    with pytest.raises(ProviderFailure, match="INVALID_OPERATION"):
        adapter.poll("https://example.invalid/credential-target")
    with pytest.raises(ProviderFailure, match="GCS_URI_REQUIRED"):
        adapter.submit("file:///private.audio")


def test_google_v2_synchronous_recognize_with_inline_wav():
    def handler(request):
        assert str(request.url) == "https://speech.googleapis.com/v2/projects/test-project/locations/global/recognizers/_:recognize"
        payload = json.loads(request.content)
        assert payload["content"] == "YWJj"
        assert payload["config"]["autoDecodingConfig"] == {}
        assert payload["config"]["languageCodes"] == ["ko-KR"]
        assert payload["config"]["model"] == "long"
        assert "diarizationConfig" not in payload["config"]["features"]
        return httpx.Response(200, json={"results": [{"languageCode": "ko-KR", "alternatives": [{
            "transcript": TEXT, "confidence": .9,
            "words": [{"word": "어", "startOffset": "0.1s", "endOffset": "0.4s", "speakerLabel": "2"}],
        }]}], "metadata": {"requestId": "mock-request"}})
    _, result = GoogleRecognizeAdapter(guarded(handler), "test-project", "global", "test-only-token").transcribe(b"abc")
    assert result.text == TEXT and result.language == "ko-KR"
    assert result.segments[0].start_ms == 100 and result.segments[0].end_ms == 400
    assert result.segments[0].speaker_id == "2"


@pytest.mark.parametrize("body,expected_segments", [
    ({}, 0),
    ({"results": None}, 0),
    ({"results": []}, 0),
    ({"results": [{}]}, 0),
    ({"results": [{"alternatives": None}]}, 0),
    ({"results": [{"alternatives": []}]}, 0),
    ({"results": [{"alternatives": [{"transcript": ""}]}]}, 1),
])
def test_google_recognize_empty_results_succeed(body, expected_segments):
    adapter = GoogleRecognizeAdapter(
        guarded(lambda _: httpx.Response(200, json=body)),
        "test-project", "global", "test-only-token",
    )
    _, result = adapter.transcribe(b"mock-audio")
    assert result.text == ""
    assert len(result.segments) == expected_segments


def test_google_recognize_optional_fields_can_be_omitted():
    body = {"results": [{"alternatives": [{"transcript": TEXT}]}]}
    adapter = GoogleRecognizeAdapter(
        guarded(lambda _: httpx.Response(200, json=body)),
        "test-project", "global", "test-only-token",
    )
    _, result = adapter.transcribe(b"mock-audio")
    assert result.text == TEXT
    assert result.language is None
    assert result.segments[0].start_ms is None
    assert result.segments[0].end_ms is None


def test_google_recognize_invalid_json_preserves_status_and_stage():
    adapter = GoogleRecognizeAdapter(
        guarded(lambda _: httpx.Response(200, content=b"{not-json")),
        "test-project", "global", "test-only-token",
    )
    with pytest.raises(ProviderFailure) as captured:
        adapter.transcribe(b"mock-audio")
    assert captured.value.code == "INVALID_RESPONSE"
    assert captured.value.http_status == 200
    assert captured.value.failure_stage == "response_json"


def test_google_recognize_non_object_json_is_staged():
    adapter = GoogleRecognizeAdapter(
        guarded(lambda _: httpx.Response(200, json=[])),
        "test-project", "global", "test-only-token",
    )
    with pytest.raises(ProviderFailure) as captured:
        adapter.transcribe(b"mock-audio")
    assert captured.value.http_status == 200
    assert captured.value.failure_stage == "response_json"


@pytest.mark.parametrize("body,stage", [
    ({"results": {}}, "recognition_shape"),
    ({"results": [None]}, "recognition_shape"),
    ({"results": [{"languageCode": 7, "alternatives": []}]}, "recognition_shape"),
    ({"results": [{"alternatives": [{"transcript": None}]}]}, "transcript_field"),
    ({"results": [{"alternatives": [{}]}]}, "transcript_field"),
    ({"results": [{"alternatives": [{"transcript": TEXT, "words": "bad"}]}]}, "word_timing"),
    ({"results": [{"alternatives": [{"transcript": TEXT, "words": [None]}]}]}, "word_timing"),
    ({"results": [{"alternatives": [{"transcript": TEXT, "words": [{"startOffset": "bad"}]}]}]}, "word_timing"),
])
def test_google_recognize_invalid_fields_are_staged(body, stage):
    adapter = GoogleRecognizeAdapter(
        guarded(lambda _: httpx.Response(200, json=body)),
        "test-project", "global", "test-only-token",
    )
    with pytest.raises(ProviderFailure) as captured:
        adapter.transcribe(b"mock-audio")
    assert captured.value.code == "INVALID_RESPONSE"
    assert captured.value.http_status == 200
    assert captured.value.failure_stage == stage


@pytest.mark.parametrize("status,code,uncertain", [
    (401, "AUTH", False),
    (402, "REQUEST_REJECTED", False),
    (404, "REQUEST_REJECTED", False),
    (429, "RATE_LIMIT", False),
    (500, "UPSTREAM", True),
    (400, "REQUEST_REJECTED", False),
    (302, "REQUEST_REJECTED", False),
])
def test_sanitized_http_failures_no_automatic_retries(status, code, uncertain):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(status, text="secret-error-body", headers={"Location": "https://example.invalid/"})
    with pytest.raises(ProviderFailure) as captured:
        OpenRouterAdapter(guarded(handler), "test-only-token").transcribe(b"abc")
    assert captured.value.code == code and captured.value.uncertain == uncertain
    assert captured.value.http_status == status
    assert "secret-error-body" not in str(captured.value)
    assert len(calls) == 1


def test_default_gate_never_sends_request_and_timeout_stays_uncertain():
    calls = []
    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("secret-token", request=request)
    adapter = OpenRouterAdapter(guarded(handler, False), "test-only-token")
    with pytest.raises(ProviderFailure, match="EXTERNAL_CALLS_DISABLED"):
        adapter.transcribe(b"abc")
    assert not calls
    adapter.http.allow_external = True
    with pytest.raises(ProviderFailure) as captured:
        adapter.transcribe(b"abc")
    assert captured.value.uncertain is True and len(calls) == 1


@pytest.mark.parametrize("start,end", [(None, None), (5, 2), (float("nan"), 2), (True, 3)])
def test_invalid_times_are_unknown(start, end):
    result = normalize("openrouter", "test", {"text": TEXT, "segments": [{"text": TEXT, "start": start, "end": end}]})
    assert result.segments[0].start_ms is None
    assert result.segments[0].end_ms is None


def test_malformed_empty_and_oversized_responses():
    for body in ({"result": {}}, {"success": False, "result": {}}, {"result": {"text": 123}}):
        with pytest.raises(ProviderFailure):
            normalize("cloudflare", "test", body)
    assert normalize("openrouter", "test", {"text": ""}).segments == []
    with pytest.raises(ProviderFailure, match="INVALID_RESPONSE"):
        normalize("google", "test", {"results": {"gs://test-bucket/audio.wav": None}})
    huge_time = normalize("openrouter", "test", {"text": TEXT, "segments": [{"text": TEXT, "start": "1e999999999", "end": "1e999999999"}]})
    assert huge_time.segments[0].start_ms is None
    with pytest.raises(ProviderFailure, match="INVALID_RESPONSE"):
        OpenRouterAdapter(guarded(lambda _: httpx.Response(200, content=b'{"text":"x","value":NaN}')), "test-only-token").transcribe(b"abc")
    http = guarded(lambda _: httpx.Response(200, content=b"x" * (2 * 1024 * 1024 + 1)))
    with pytest.raises(ProviderFailure, match="RESPONSE_TOO_LARGE"):
        OpenRouterAdapter(http, "test-only-token").transcribe(b"abc")
