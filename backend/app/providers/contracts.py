"""외부 ASR 계약. 제공자 응답은 원문을 바꾸지 않고 공통 구조로만 감싼다."""
import base64
import math
import re
from collections import Counter
from typing import Literal
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import httpx
from pydantic import BaseModel

from app.schemas.models import CanonicalSegment

ACTIVE_PROVIDERS = {"cloudflare": "Cloudflare Whisper", "google": "Google STT V2"}
# Kept only so historical OpenRouter results can still be normalized/read.
# New execution code must import ACTIVE_PROVIDERS, never this compatibility map.
LEGACY_PROVIDERS = {"openrouter": "OpenRouter Qwen"}
PROVIDERS = {**ACTIVE_PROVIDERS, **LEGACY_PROVIDERS}
# CLOVA Note is an imported, immutable transcript.  It is deliberately not in
# PROVIDERS because that mapping drives external/mock ASR execution loops.
RESULT_PROVIDERS = {**PROVIDERS, "clova": "CLOVA Note"}
FailureStage = Literal["response_json", "recognition_shape", "transcript_field", "word_timing"]


class ProviderTranscript(BaseModel):
    provider: str
    model: str
    mode: Literal["mock", "live"] = "live"
    language: str | None = None
    text: str
    segments: list[CanonicalSegment]
    source_offset_ms: int | None = None
    chunk_index: int | None = None


@dataclass
class ProviderFailure(Exception):
    code: str
    uncertain: bool = False
    http_status: int | None = None
    failure_stage: FailureStage | None = None


def invalid_response(stage: FailureStage, http_status: int | None = None):
    return ProviderFailure(
        "INVALID_RESPONSE",
        uncertain=True,
        http_status=http_status,
        failure_stage=stage,
    )


class GuardedHTTP:
    """명시적인 허용 없이는 요청조차 만들지 않는다."""

    def __init__(self, client: httpx.Client, *, allow_external=False):
        self.client = client
        self.allow_external = allow_external

    def json(self, method, url, **kwargs):
        return self.json_with_status(method, url, **kwargs)[0]

    def json_with_status(self, method, url, **kwargs):
        if not self.allow_external:
            raise ProviderFailure("EXTERNAL_CALLS_DISABLED")
        response_status = None
        try:
            with self.client.stream(method, url, timeout=60, follow_redirects=False, **kwargs) as response:
                response_status = response.status_code
                if not 200 <= response.status_code < 300:
                    code = "RATE_LIMIT" if response.status_code == 429 else "AUTH" if response.status_code in {401, 403} else "UPSTREAM" if response.status_code >= 500 else "REQUEST_REJECTED"
                    raise ProviderFailure(
                        code,
                        uncertain=response.status_code >= 500,
                        http_status=response.status_code,
                    )
                body = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    body.extend(chunk)
                    if len(body) > 2 * 1024 * 1024:
                        raise ProviderFailure(
                            "RESPONSE_TOO_LARGE",
                            uncertain=True,
                            http_status=response.status_code,
                            failure_stage="response_json",
                        )
                import json
                def invalid_constant(value):
                    raise ValueError("Non-finite JSON number")
                try:
                    result = json.loads(body, parse_constant=invalid_constant)
                except (ValueError, TypeError):
                    raise invalid_response("response_json", response.status_code) from None
                if not isinstance(result, dict):
                    raise invalid_response("response_json", response.status_code)
                return result, response.status_code
        except ProviderFailure:
            raise
        except (httpx.TimeoutException, httpx.TransportError):
            # 서버가 접수했는지 알 수 없으므로 자동 재호출 근거로 쓰지 않는다.
            raise ProviderFailure("RESULT_UNCONFIRMED", uncertain=True) from None
        except (ValueError, TypeError):
            raise invalid_response("response_json", response_status) from None


def audio_base64(audio: bytes):
    # 제공자 공식 최대치를 주장하지 않는, 이 어댑터의 보수적인 단일 조각 제한.
    if not 0 < len(audio) <= 2 * 1024 * 1024:
        raise ProviderFailure("CHUNK_SIZE_LIMIT")
    return base64.b64encode(audio).decode("ascii")


def milliseconds(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).removesuffix("s"))
        return int(number * 1000) if number.is_finite() and 0 <= number <= 86400 else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def segment(index, text, start=None, end=None, confidence=None, speaker_id=None, *, http_status=None):
    if not isinstance(text, str):
        raise invalid_response("transcript_field", http_status)
    start_ms, end_ms = milliseconds(start), milliseconds(end)
    if start_ms is None or end_ms is None or end_ms < start_ms:
        start_ms = end_ms = None
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
        confidence = None
    if not isinstance(speaker_id, str) or not speaker_id.strip():
        speaker_id = None
    return CanonicalSegment(id=f"s{index + 1}", text=text, start_ms=start_ms, end_ms=end_ms, confidence=confidence,
                            speaker_id=speaker_id,
                            timestamp_source="provider" if start_ms is not None else "unknown")


def speaker_label(words):
    """Return the dominant V2 diarization label without changing provider text."""
    labels = [word.get("speakerLabel") for word in words if isinstance(word, dict)]
    labels = [label.strip() for label in labels if isinstance(label, str) and label.strip()]
    return Counter(labels).most_common(1)[0][0] if labels else None


def google_offset(word, field, http_status):
    value = word.get(field)
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.\d{1,9})?s", value):
        raise invalid_response("word_timing", http_status)
    if milliseconds(value) is None:
        raise invalid_response("word_timing", http_status)
    return value


def google_recognize_transcript(model, raw, http_status=None):
    if not isinstance(raw, dict):
        raise invalid_response("recognition_shape", http_status)
    # ProtoJSON may omit empty repeated fields or represent an unset field as null.
    results = raw.get("results", [])
    if results is None:
        results = []
    if not isinstance(results, list):
        raise invalid_response("recognition_shape", http_status)

    parts, texts = [], []
    language = None
    for i, result in enumerate(results):
        if not isinstance(result, dict):
            raise invalid_response("recognition_shape", http_status)
        result_language = result.get("languageCode")
        if result_language is not None and not isinstance(result_language, str):
            raise invalid_response("recognition_shape", http_status)
        if language is None and result_language:
            language = result_language
        alternatives = result.get("alternatives", [])
        if alternatives is None:
            alternatives = []
        if not isinstance(alternatives, list):
            raise invalid_response("recognition_shape", http_status)
        if not alternatives:
            continue
        alternative = alternatives[0]
        if not isinstance(alternative, dict):
            raise invalid_response("recognition_shape", http_status)
        text = alternative.get("transcript")
        if not isinstance(text, str):
            raise invalid_response("transcript_field", http_status)
        words = alternative.get("words", [])
        if words is None:
            words = []
        if not isinstance(words, list) or any(not isinstance(word, dict) for word in words):
            raise invalid_response("word_timing", http_status)
        word_offsets = [
            (
                google_offset(word, "startOffset", http_status),
                google_offset(word, "endOffset", http_status),
            )
            for word in words
        ]
        if any(start is not None and end is not None and milliseconds(end) < milliseconds(start)
               for start, end in word_offsets):
            raise invalid_response("word_timing", http_status)
        parts.append(segment(
            i,
            text,
            word_offsets[0][0] if word_offsets else None,
            word_offsets[-1][1] if word_offsets else None,
            alternative.get("confidence"),
            speaker_label(words),
            http_status=http_status,
        ))
        texts.append(text)
    # Recognize has no aggregate transcript field; preserve result order and text.
    return ProviderTranscript(provider="google", model=model, language=language,
                              text="".join(texts), segments=parts)


def normalize(provider, model, raw):
    if provider not in PROVIDERS:
        raise ProviderFailure("UNKNOWN_PROVIDER")
    try:
        if provider == "google":
            if not isinstance(raw, dict):
                raise invalid_response("recognition_shape")
            if "results" not in raw or raw.get("results") is None or isinstance(raw.get("results"), list):
                return google_recognize_transcript(model, raw)
            files = raw.get("results", {})
            if not isinstance(files, dict) or len(files) != 1:
                raise invalid_response("recognition_shape")
            file_result = next(iter(files.values()))
            if not isinstance(file_result, dict):
                raise invalid_response("recognition_shape")
            if file_result.get("error"):
                raise ProviderFailure("FILE_RECOGNITION_FAILED")
            results = file_result["inlineResult"]["transcript"]["results"]
            return google_recognize_transcript(model, {"results": results})
        data = raw["result"] if provider == "cloudflare" else raw
        if provider == "cloudflare" and raw.get("success") is False:
            raise ProviderFailure("UPSTREAM_REJECTED")
        text = data["text"]
        if not isinstance(text, str):
            raise ValueError()
        parts = [segment(i, item["text"], item.get("start"), item.get("end")) for i, item in enumerate(data.get("segments", []))]
        if not parts and text:
            parts = [segment(0, text)]
        return ProviderTranscript(provider=provider, model=model, text=text, segments=parts)
    except ProviderFailure:
        raise
    except (KeyError, TypeError, ValueError, AttributeError):
        if provider == "google":
            raise invalid_response("recognition_shape") from None
        raise ProviderFailure("INVALID_RESPONSE", uncertain=True) from None


class CloudflareAdapter:
    model = "@cf/openai/whisper-large-v3-turbo"

    def __init__(self, http: GuardedHTTP, account_id: str, token: str):
        if not re.fullmatch(r"[a-fA-F0-9]{32}", account_id):
            raise ValueError("잘못된 Cloudflare 계정 ID")
        self.http, self.account_id, self.token = http, account_id, token

    def transcribe(self, audio: bytes):
        raw = self.http.json("POST", f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/ai/run/{self.model}",
                             headers={"Authorization": f"Bearer {self.token}"},
                             json={"audio": audio_base64(audio), "language": "ko", "task": "transcribe", "vad_filter": False})
        return raw, normalize("cloudflare", self.model, raw)


class OpenRouterAdapter:
    model = "qwen/qwen3-asr-1.7b"

    def __init__(self, http: GuardedHTTP, token: str):
        self.http, self.token = http, token

    def transcribe(self, audio: bytes, format="wav"):
        if format not in {"wav", "mp3"}:
            raise ProviderFailure("UNSUPPORTED_FORMAT")
        raw = self.http.json("POST", "https://openrouter.ai/api/v1/audio/transcriptions",
                             headers={"Authorization": f"Bearer {self.token}"},
                             json={"model": self.model, "input_audio": {"data": audio_base64(audio), "format": format},
                                   "language": "ko",
                                   "response_format": "verbose_json",
                                   "provider": {"zdr": True, "data_collection": "deny"}})
        return raw, normalize("openrouter", self.model, raw)


class GoogleRecognizeAdapter:
    """Cloud Speech-to-Text V2의 동기 Recognize를 작은 WAV 조각에 사용한다."""

    model = "long"

    def __init__(self, http: GuardedHTTP, project: str, location: str, token: str):
        if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project):
            raise ValueError("잘못된 Google Cloud 프로젝트 ID")
        if not re.fullmatch(r"[a-z0-9-]+", location):
            raise ValueError("잘못된 Google Cloud 위치")
        self.http, self.project, self.location, self.token = http, project, location, token
        host = "speech.googleapis.com" if location == "global" else f"{location}-speech.googleapis.com"
        self.url = f"https://{host}/v2/projects/{project}/locations/{location}/recognizers/_:recognize"

    def transcribe(self, audio: bytes):
        # global/ko-KR long does not support diarization.
        raw, http_status = self.http.json_with_status(
            "POST", self.url,
            headers={"Authorization": f"Bearer {self.token}"},
            json={
                "config": {
                    "autoDecodingConfig": {},
                    "languageCodes": ["ko-KR"],
                    "model": self.model,
                    "features": {
                        "enableWordTimeOffsets": True,
                        "enableAutomaticPunctuation": True,
                    },
                },
                "content": audio_base64(audio),
            },
        )
        return raw, google_recognize_transcript(self.model, raw, http_status)


class GoogleBatchAdapter:
    """서명된 ADC 토큰은 호출자가 제공한다. 제출과 Operation 조회를 분리한다."""

    def __init__(self, http: GuardedHTTP, recognizer: str, model: str, token: str):
        if not re.fullmatch(r"projects/[a-z0-9-]+/locations/[a-z0-9-]+/recognizers/[A-Za-z0-9_-]+", recognizer):
            raise ValueError("잘못된 recognizer")
        if not re.fullmatch(r"[a-z0-9_-]+", model):
            raise ValueError("모델을 명시하세요.")
        self.http, self.recognizer, self.model, self.token = http, recognizer, model, token
        self.location = recognizer.split("/")[3]
        self.root = "https://speech.googleapis.com/v2/" if self.location == "global" else f"https://{self.location}-speech.googleapis.com/v2/"

    def submit(self, uri: str):
        if not re.fullmatch(r"gs://[a-z0-9_.-]+/[^\s?#]+", uri):
            raise ProviderFailure("GCS_URI_REQUIRED")
        raw = self.http.json("POST", self.root + self.recognizer + ":batchRecognize", headers={"Authorization": f"Bearer {self.token}"},
                             json={"config": {"autoDecodingConfig": {}, "languageCodes": ["ko-KR"], "model": self.model,
                                              "features": {"enableWordTimeOffsets": True}}, "files": [{"uri": uri}],
                                   "recognitionOutputConfig": {"inlineResponseConfig": {}}, "processingStrategy": "DYNAMIC_BATCHING"})
        name = raw.get("name", "")
        self._operation(name)
        return name, raw

    def _operation(self, name):
        prefix = self.recognizer.split("/recognizers/")[0] + "/operations/"
        if not isinstance(name, str) or not name.startswith(prefix) or not re.fullmatch(r"[A-Za-z0-9_-]+", name[len(prefix):]):
            raise ProviderFailure("INVALID_OPERATION", uncertain=True)

    def poll(self, name: str):
        self._operation(name)
        raw = self.http.json("GET", self.root + name, headers={"Authorization": f"Bearer {self.token}"})
        if not raw.get("done", False):
            return raw, None
        if raw.get("error"):
            raise ProviderFailure("OPERATION_FAILED")
        return raw, normalize("google", self.model, raw.get("response", {}))
