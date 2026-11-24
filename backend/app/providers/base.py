from abc import ABC, abstractmethod

from app.schemas.models import CanonicalTranscript


class ASRProvider(ABC):
    @abstractmethod
    async def transcribe(self, scenario: str = "disagreement") -> CanonicalTranscript:
        """원본 후보를 반환한다. 다른 제공자의 전사문을 입력받지 않는다."""

    @abstractmethod
    def capabilities(self) -> dict:
        """실제로 검증된 기능만 표시한다."""
