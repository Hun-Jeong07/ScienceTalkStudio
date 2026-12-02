"""Atomic read capture plus lifecycle-only descriptors; research records stay unchanged."""
from copy import deepcopy
import json
from fastapi import HTTPException
from firebase_admin import firestore
from app.repositories.retention import RetentionRepository

MAX_BYTES = 32 * 1024 * 1024
MAX_RECORDS = 5000


def pack(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str).encode('utf-8')


class SnapshotRepository(RetentionRepository):
    def __init__(self, review):
        super().__init__(review.repo.repo)
        self.reviews = review.repo

    def capture(self, run):
        def bounded(metadata, segments, events, current):
            if not current or current['providers']['cloudflare'].get('result_sha256') != run['providers']['cloudflare']['result_sha256']:
                raise HTTPException(409, '전사 원본 참조가 바뀌었습니다.')
            used = len(pack(metadata)); records = {}; history = []
            for destination, values in ((records, segments), (history, events)):
                for index, (key, value) in enumerate(values):
                    if index >= MAX_RECORDS: raise HTTPException(413, '보존 대상 기록 5000개 한도를 초과했습니다. 일부만 저장하지 않습니다.')
                    used += len(pack(value))
                    if used > MAX_BYTES: raise HTTPException(413, '보존 대상 기록이 32MiB 한도를 초과했습니다.')
                    if isinstance(destination, dict): destination[key] = value
                    else:
                        if value.get('id') != key: raise HTTPException(409, '수정 이력 ID를 확인할 수 없습니다.')
                        destination.append(value)
            return deepcopy(metadata), deepcopy(records), sorted(history, key=lambda e: (e['created_at'], e['id']))
        if hasattr(self.repo, 'db'):
            @firestore.transactional
            def read(tx):
                ref = self.reviews.runs.collection(run['project_id'], run['job_id']).document(run['id'])
                current = ref.get(transaction=tx).to_dict()
                metadata = self.reviews.structure_ref(run).get(transaction=tx).to_dict() or {}
                segments = ((d.id, d.to_dict()) for d in self.reviews.collection(run, 'segments').order_by('__name__').limit(MAX_RECORDS+1).stream(transaction=tx))
                events = ((d.id, d.to_dict()) for d in self.reviews.collection(run, 'edits').order_by('__name__').limit(MAX_RECORDS+1).stream(transaction=tx))
                return bounded(metadata, segments, events, current)
            return read(self.repo.db.transaction(read_only=True))
        with self.repo.lock:
            data = self.repo.read()
            current = data.get('transcription_runs', {}).get(run['project_id'], {}).get(run['job_id'], {}).get(run['id'])
            records = data.get('reviews', {}).get(f"{run['project_id']}:{run['job_id']}:{run['id']}", {})
            return bounded(records.get('structure', {}), sorted(records.get('segments', {}).items()),
                           sorted(records.get('edits', {}).items()), current)
