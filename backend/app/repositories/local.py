import json
from pathlib import Path
from threading import RLock
from uuid import uuid4

from fastapi import HTTPException

from app.providers.mock_asr import PROVIDERS, MockASRProvider
from app.schemas.models import ProjectInput, SegmentEdit, now


class LocalRepository:
    """개발 전용 단일 프로세스 JSON 저장소. Firestore 대체 운영 DB가 아니다."""

    def __init__(self, directory: Path):
        self.path = directory / "mock-data.json"
        self.lock = RLock()

    def read(self):
        if self.path.exists():
            return json.loads(self.path.read_text(encoding="utf-8"))
        return {"projects": [], "transcripts": {}}

    def write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def list_projects(self, uid):
        with self.lock:
            return [p for p in self.read()["projects"] if p["owner_uid"] == uid]

    def create_project(self, uid: str, payload: ProjectInput):
        with self.lock:
            data = self.read()
            project = {"id": str(uuid4()), "owner_uid": uid, "created_at": now(), **payload.model_dump()}
            data["projects"].append(project)
            self.write(data)
            return project

    def get_project(self, uid, project_id):
        project = next((p for p in self.list_projects(uid) if p["id"] == project_id), None)
        if project is None:
            raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
        return project

    async def transcript(self, uid):
        # 샘플 생성만 비동기이며 원본 ASR fixture와 수정 세그먼트는 분리한다.
        runs = [await MockASRProvider(p).transcribe() for p in PROVIDERS]
        with self.lock:
            data = self.read()
            if uid not in data["transcripts"]:
                segments = []
                for i, segment in enumerate(runs[0].segments):
                    candidates = [{"provider": run.provider, "text": run.segments[i].text} for run in runs]
                    disagreed = len({c["text"] for c in candidates}) > 1
                    segments.append({
                        "id": segment.id, "start_ms": segment.start_ms, "end_ms": segment.end_ms,
                        "speaker": f"화자 {i % 3 + 1}", "original_text": segment.text, "text": segment.text,
                        "candidates": candidates, "agreement": "DISAGREEMENT" if disagreed else "AGREED",
                        "status": "NEEDS_REVIEW", "revision": 1, "reviewed_by": None,
                        "reasons": ["ASR_DISAGREEMENT"] if disagreed else [],
                    })
                data["transcripts"][uid] = {"id": "demo", "mode": "mock", "title": "자유 낙하에 대한 소집단 토의", "segments": segments, "raw_runs": [r.model_dump() for r in runs], "edits": []}
                self.write(data)
            return data["transcripts"][uid]

    def edit(self, uid: str, segment_id: str, payload: SegmentEdit):
        with self.lock:
            data = self.read()
            transcript = data["transcripts"].get(uid)
            segment = next((s for s in (transcript or {}).get("segments", []) if s["id"] == segment_id), None)
            if segment is None:
                raise HTTPException(404, "발화를 찾을 수 없습니다.")
            if segment["revision"] != payload.revision:
                raise HTTPException(409, "다른 창에서 수정되었습니다. 새로고침 후 다시 확인하세요.")
            transcript["edits"].append({"id": str(uuid4()), "segment_id": segment_id, "editor_uid": uid, "created_at": now(), "before": dict(segment), "after": payload.model_dump()})
            segment.update(text=payload.text, speaker=payload.speaker, status=payload.status,
                           revision=segment["revision"] + 1,
                           reviewed_by=uid if payload.status == "REVIEWED" else None)
            self.write(data)
            return segment
