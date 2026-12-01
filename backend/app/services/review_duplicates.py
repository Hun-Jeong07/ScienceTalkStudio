"""Explicit, reversible researcher decisions over immutable boundary evidence."""
import hashlib
import json

from fastapi import HTTPException
from app.schemas.models import now
from app.services.overlap_duplicates import from_envelope, VERSION, MAX_CANDIDATES, MAX_TEXT
from app.services.review_insert import between
from app.services.review_structure import created_segment
from app.services.review_undo import load_stack, operation_kind


def context(review, project_id, job_id, run_id, user, write=False):
    _, _, run, _, originals = review.source(project_id, job_id, run_id, user, write=write)
    metadata, saved = review.repo.snapshot(run)
    active, bases, _ = review.repo.project(run, originals, metadata, saved)
    envelope = review.transcription.read_result(run, 'cloudflare')
    return run, originals, metadata, saved, active, bases, from_envelope(envelope, with_meta=True)


def eligible(candidate, source, by_id):
    for key in (candidate['left_segment_id'], candidate['right_segment_id']):
        part, original = by_id.get(key), source.get(key)
        if not part or not original or any(part[k] != original[k] for k in ('text', 'start_ms', 'end_ms', 'timestamp_source')):
            return '후보 발화가 편집·분할·병합·제외되었습니다. 현재 발화를 직접 검토하세요.'
    return ''


def removed_text(text, span):
    return text[:span[0]] + text[span[1]:]


def excluded(review, run, metadata, saved, active, bases):
    source_hash = run['providers']['cloudflare']['result_sha256']; items = []
    for key, record in saved.items():
        event_id = record.get('deleted_by_event_id')
        if record.get('active', True) or not event_id: continue
        event = review.repo.event(run, event_id)
        evidence = (event or {}).get('duplicate_evidence') or {}
        if (not event or evidence.get('removed_segment_id') != key
                or event.get('source_result_sha256') != source_hash
                or not (operation_kind(event) == 'DEDUPLICATE' and event['operation'] in {'DEDUPLICATE', 'REDO'}
                        or event['operation'] == 'UNDO' and operation_kind(event) == 'RESTORE_DUPLICATE')
                or not any(s['id'] == key and s['revision']+1 == record['revision'] for s in event['before_segments'])): continue
        replacements = event['after_segments']
        reason = ''
        for part in replacements:
            current = saved.get(part['id']) or {}
            if not current.get('active', True) or current.get('revision') != part['revision']:
                reason = '중복을 뺀 발화가 이후 수정·분할·병합되었습니다. 자동 복원으로 덮어쓰지 않습니다.'
        if len(active)-len(replacements)+1 > 5000: reason = '활성 발화 5,000개 한도에 도달했습니다.'
        if metadata.get('forward_operations', metadata.get('revision', 0)) >= 200: reason = '발화 구성 변경 200회 한도에 도달했습니다.'
        segment = review.repo.current(bases[key], record, source_hash)
        items.append({'segment': segment, 'exclusion_event_id': event_id, 'excluded_at': event['created_at'],
                      'excluded_by': event['editor_name'], 'evidence': evidence, 'replacement_segments': replacements,
                      'can_restore': not reason, 'blocked_reason': reason})
    return sorted(items, key=lambda item: (item['excluded_at'], item['segment']['id']), reverse=True)


def listing(review, project_id, job_id, run_id, user):
    run, originals, metadata, saved, active, bases, scan = context(review, project_id, job_id, run_id, user)
    source = {s['id']: s for s in originals}; by_id = {s['id']: s for s in active}; items = []
    candidates = scan['items']
    for candidate in candidates:
        left = by_id.get(candidate['left_segment_id']) or source[candidate['left_segment_id']]
        right = by_id.get(candidate['right_segment_id']) or source[candidate['right_segment_id']]
        reason = eligible(candidate, source, by_id)
        items.append({**candidate, 'left': left, 'right': right, 'can_resolve': not reason, 'blocked_reason': reason,
                      'left_after_text': removed_text(source[left['id']]['text'], candidate['left_span']),
                      'right_after_text': removed_text(source[right['id']]['text'], candidate['right_span'])})
    return {'scan': {k:v for k,v in scan.items() if k!='items'}, 'algorithm_version': VERSION, 'candidate_limit': MAX_CANDIDATES, 'boundary_segment_limit': 20,
            'maximum_segment_characters': MAX_TEXT, 'candidate_limit_reached': len(items) >= MAX_CANDIDATES,
            'automatically_removed': False, 'source_sha256': run['source_sha256'],
            'result_sha256': run['providers']['cloudflare']['result_sha256'],
            'structure_revision': metadata.get('revision', 0), 'segment_revisions': {s['id']: s['revision'] for s in active},
            'items': items, 'excluded': excluded(review, run, metadata, saved, active, bases)}


def resolve(review, project_id, job_id, run_id, payload, user):
    run, originals, metadata, saved, active, bases, scan = context(review, project_id, job_id, run_id, user, True)
    if payload.result_sha256 != run['providers']['cloudflare']['result_sha256']: raise HTTPException(409, '후보의 원본 결과가 다릅니다.')
    request_id = str(payload.request_id); operation = 'DEDUPLICATE'
    fingerprint = hashlib.sha256(json.dumps({'operation': operation, **payload.model_dump(mode='json', exclude={'request_id'})}, sort_keys=True).encode()).hexdigest()
    previous = review.repo.event(run, request_id)
    if previous:
        if previous.get('operation') != operation: raise HTTPException(409, '다른 저장에 사용된 요청 ID입니다.')
        before, after, evidence = previous['before_segments'], previous['after_segments'], previous['duplicate_evidence']; guards = []
    else:
        candidate = next((c for c in scan['items'] if c['candidate_id'] == payload.candidate_id), None)
        if not candidate: raise HTTPException(409, '저장된 원본에서 같은 중복 후보를 찾을 수 없습니다.')
        by_id = {s['id']: s for s in active}
        reason = eligible(candidate, {s['id']: s for s in originals}, by_id)
        if reason: raise HTTPException(409, reason)
        if metadata.get('revision', 0) != payload.structure_revision: raise HTTPException(409, '발화 구성이 바뀌었습니다.')
        by_id = {s['id']: s for s in active}
        left, right = by_id[candidate['left_segment_id']], by_id[candidate['right_segment_id']]
        if left['revision'] != payload.left_revision or right['revision'] != payload.right_revision: raise HTTPException(409, '후보 발화가 수정되었습니다.')
        target, kept = (left, right) if payload.remove_from == 'left' else (right, left)
        span = candidate['left_span'] if payload.remove_from == 'left' else candidate['right_span']
        text = removed_text(target['text'], span)
        before, after, guards = [target], [], [kept]
        if text.strip():
            replacement = created_segment(run, before, originals, request_id, 0, text, target['start_ms'], target['end_ms'],
                                          target['speaker'], operation, target['order_key'], user)
            replacement['timestamp_source'] = target['timestamp_source']
            after = [replacement]
        evidence = {**candidate, 'removed_segment_id': target['id'], 'kept_segment_id': kept['id'], 'removed_span': span}
    review.repo.restructure(run, bases, before, after, payload.structure_revision, request_id, fingerprint, operation, user,
                            guards=guards, undo_stack=load_stack(review.repo, run, metadata), evidence=evidence)
    transcript = review.get(project_id, job_id, run_id, user)
    return {'transcript': transcript, 'selected_segment_id': after[0]['id'] if after else evidence['kept_segment_id'], 'operation_id': request_id}


def restore(review, project_id, job_id, run_id, payload, user):
    run, _, metadata, saved, active, bases, _ = context(review, project_id, job_id, run_id, user, True)
    if payload.result_sha256 != run['providers']['cloudflare']['result_sha256']: raise HTTPException(409, '복원할 원본 결과가 다릅니다.')
    request_id = str(payload.request_id); operation = 'RESTORE_DUPLICATE'
    fingerprint = hashlib.sha256(json.dumps({'operation': operation, **payload.model_dump(mode='json', exclude={'request_id'})}, sort_keys=True).encode()).hexdigest()
    previous = review.repo.event(run, request_id)
    guards = []
    if previous:
        if previous.get('operation') != operation: raise HTTPException(409, '다른 저장에 사용된 요청 ID입니다.')
        before, after, evidence = previous['before_segments'], previous['after_segments'], previous['duplicate_evidence']
        targets = [{**after[0], 'revision': after[0]['revision']-1}]
    else:
        if (metadata.get('revision', 0) != payload.structure_revision
                or payload.segment_revisions != {s['id']: s['revision'] for s in active}): raise HTTPException(409, '저장본이 바뀌었습니다. 후보 목록을 다시 불러오세요.')
        item = next((i for i in excluded(review, run, metadata, saved, active, bases) if i['segment']['id'] == payload.segment_id), None)
        if (not item or item['segment']['revision'] != payload.revision or item['exclusion_event_id'] != str(payload.exclusion_event_id)):
            raise HTTPException(409, '제외 상태가 바뀌었습니다. 목록을 다시 불러오세요.')
        if not item['can_restore']: raise HTTPException(409, item['blocked_reason'])
        target = item['segment']; targets = [target]; evidence = item['evidence']
        before = [next(s for s in active if s['id'] == part['id']) for part in item['replacement_segments']]
        remaining = [s for s in active if s['id'] not in {part['id'] for part in before}]
        key = target['order_key']
        if any(s['order_key'] == key for s in remaining):
            pos = next((i for i, s in enumerate(remaining) if s['order_key'] >= key), len(remaining))
            key = between(remaining[pos-1]['order_key'] if pos else None, remaining[pos]['order_key'] if pos<len(remaining) else None)
        after = [{**target, 'active': True, 'replaced_by': [], 'order_key': key, 'revision': target['revision']+1,
                  'updated_at': now(), 'modified_by': user.uid}]; guards = remaining
    stack = load_stack(review.repo, run, metadata)
    for entry in stack:
        if entry['before_revisions'].get(targets[0]['id']) == targets[0]['revision']:
            entry['before_revisions'][targets[0]['id']] = after[0]['revision']
    review.repo.restructure(run, bases, before, after, payload.structure_revision, request_id, fingerprint, operation, user,
                            guards=guards, undo_stack=stack, evidence=evidence,
                            restore_from={'segments': targets, 'event_ids': {payload.segment_id: str(payload.exclusion_event_id)}})
    return {'transcript': review.get(project_id, job_id, run_id, user), 'selected_segment_id': after[0]['id'], 'operation_id': request_id}
