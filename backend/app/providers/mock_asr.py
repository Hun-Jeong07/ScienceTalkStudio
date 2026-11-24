from app.providers.base import ASRProvider
from app.schemas.models import CanonicalSegment, CanonicalTranscript

PROVIDERS = ("Cloudflare Whisper", "Google STT V2", "OpenRouter Qwen")
TEXTS = [
    "어, 같은 높이에서 놓으면 어떻게 될까?",
    "무거운 게 먼저 떨어지는 거 아니야?",
    "근데 질량이 달라도 가속도는 같아.",
    "공기 저항이 없으면 동시에 떨어지지 않을까?",
    "그러면 우리가 직접 비교해 보자.",
    "어, 잠깐. 높이를 똑같이 맞춰야 돼.",
]


class MockASRProvider(ASRProvider):
    def __init__(self, provider: str):
        if provider not in PROVIDERS:
            raise ValueError("알 수 없는 Mock 제공자")
        self.provider = provider

    async def transcribe(self, scenario: str = "disagreement") -> CanonicalTranscript:
        if scenario not in {"agreement", "disagreement", "missing", "negation", "failure", "timeout"}:
            raise ValueError("알 수 없는 Mock 시나리오")
        if scenario == "failure":
            raise ConnectionError("모의 제공자 장애")
        if scenario == "timeout":
            raise TimeoutError("모의 제공자 시간 초과")
        segments = []
        for index, original in enumerate(TEXTS):
            if scenario == "missing" and self.provider == PROVIDERS[2] and index == 2:
                continue
            text = original
            if scenario == "disagreement" and self.provider == PROVIDERS[2] and index in (1, 3):
                text = {1: "무거운 게 먼저 떨어지는 거야?", 3: "공기 저항이 있으면 동시에 떨어지지 않을까?"}[index]
            if scenario == "negation" and self.provider == PROVIDERS[2] and index == 3:
                text = "공기 저항이 있으면 동시에 떨어지지 않을까?"
            segments.append(CanonicalSegment(
                id=f"s{index+1}", start_ms=index * 6000, end_ms=(index + 1) * 6000,
                text=text, timestamp_source="mock",
            ))
        return CanonicalTranscript(provider=self.provider, model="synthetic-fixture-v1", segments=segments)

    def capabilities(self) -> dict:
        return {"mode": "mock", "real_audio": False, "timestamps": "synthetic", "cost_krw": 0}
