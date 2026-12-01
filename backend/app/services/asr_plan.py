"""Immutable local ASR plans. Admission reads VAD cache; it never starts decoding."""
import hashlib
import json
import math

from fastapi import HTTPException
from app.schemas.transcription import AudioSlice
from app.services.audio_chunks import plan_chunks
from app.services.speech_activity import boundary_plan, engine_info, valid_cache


def digest(plan):
    return hashlib.sha256(json.dumps({k: v for k, v in plan.items() if k != 'sha256'},
                                     sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def request_settings(payload):
    return {'strategy': payload.segmentation_strategy, 'vad_mode': payload.vad_mode,
            'plan_sha256': payload.plan_sha256}


def create_plan(jobs, job, strategy='fixed30', vad_mode=1):
    duration = math.ceil(job['audio']['duration_seconds'] * 1000)
    plan = {'version': 1, 'strategy': strategy, 'source_sha256': job['sha256'], 'duration_ms': duration,
            'max_chunk_ms': 30000, 'overlap_ms': 0, 'preserves_full_recording': True, 'silence_removed': False}
    if strategy == 'fixed30':
        plan['chunks'] = [p.model_dump() for p in plan_chunks(duration, overlap_ms=0)]
    elif strategy == 'webrtc_boundary':
        folder = jobs.storage.folder(job['id'])
        source = folder / 'original.audio'
        try:
            with source.open('rb') as handle:
                source_digest = hashlib.file_digest(handle, 'sha256').hexdigest()
            if source.stat().st_size != job['size_bytes'] or source_digest != job['sha256']:
                raise HTTPException(409, '원본 음성의 크기 또는 해시가 다릅니다.')
            cache = folder / f'speech-webrtc-v1-{vad_mode}.json'
            if cache.stat().st_size >= 800000: raise ValueError('cache size')
            data = json.loads(cache.read_text(encoding='utf-8'))
            engine = engine_info()
            if not valid_cache(data, job, vad_mode, engine): raise ValueError('stale cache')
        except (OSError, ValueError):
            raise HTTPException(409, '먼저 같은 모드로 로컬 발화 분석을 실행하세요.') from None
        intervals = [[a, min(b, duration)] for a, b in data['intervals'] if a < duration]
        boundaries = boundary_plan(duration, intervals)
        plan.update(overlap_ms=200, vad_mode=vad_mode, engine=engine,
                    chunks=boundaries['chunks'], forced_boundary_count=boundaries['forced_boundary_count'])
    else:
        raise HTTPException(422, '지원하지 않는 분할 방식입니다.')
    plan['sha256'] = digest(plan)
    return plan


def slices(plan, source_sha256, duration_ms):
    """Validate persisted plans before any dispatch, including after restart."""
    try:
        if (not isinstance(plan, dict) or plan.get('sha256') != digest(plan)
                or type(plan.get('version')) is not int or plan['version'] != 1
                or plan.get('source_sha256') != source_sha256 or plan.get('duration_ms') != duration_ms
                or plan.get('max_chunk_ms') != 30000 or plan.get('preserves_full_recording') is not True
                or plan.get('silence_removed') is not False): raise ValueError('provenance')
        strategy = plan['strategy']; overlap = 0 if strategy == 'fixed30' else 200
        if strategy not in ('fixed30', 'webrtc_boundary') or plan['overlap_ms'] != overlap: raise ValueError('strategy')
        chunks = plan['chunks']
        if not isinstance(chunks, list) or not 1 <= len(chunks) <= 300: raise ValueError('count')
        result = []
        for i, chunk in enumerate(chunks):
            if any(type(chunk.get(k)) is not int for k in ('index', 'start_ms', 'end_ms')): raise ValueError('type')
            piece = AudioSlice(**{k: chunk[k] for k in ('index', 'start_ms', 'end_ms')})
            if (piece.index != i or not 0 < piece.end_ms-piece.start_ms <= 30000
                    or piece.end_ms > duration_ms or piece.start_ms != (result[-1].end_ms-overlap if result else 0)
                    or (result and piece.end_ms <= result[-1].end_ms)): raise ValueError('coverage')
            result.append(piece)
        if result[-1].end_ms != duration_ms: raise ValueError('tail')
        if strategy == 'fixed30' and result != plan_chunks(duration_ms, overlap_ms=0): raise ValueError('fixed')
        return result
    except (ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(422, '저장된 ASR 분할 계획의 출처 또는 범위가 다릅니다.') from None


def overlap_candidates(chunks):
    """Conservative exact-text/time candidates; never remove deliberate repetitions."""
    candidates = []
    for previous, current in zip(chunks, chunks[1:]):
        lower, upper = current['piece']['start_ms'], previous['piece']['end_ms']
        if lower >= upper: continue
        def boundary_segments(chunk):
            return [s for s in chunk['segments'] if s.get('start_ms') is not None and s.get('end_ms') is not None
                    and s['start_ms'] < upper and s['end_ms'] > lower][-20:]
        for left in boundary_segments(previous):
            for right in boundary_segments(current):
                if left['text'].strip() and left['text'].strip() == right['text'].strip():
                    candidates.append({'left_segment_id': left['id'], 'right_segment_id': right['id'],
                                       'start_ms': lower, 'end_ms': upper, 'reason': 'exact_text_at_overlap',
                                       'automatically_removed': False})
                    if len(candidates) >= 1000: return candidates
    return candidates
