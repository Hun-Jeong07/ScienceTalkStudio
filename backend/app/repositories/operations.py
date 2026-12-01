from copy import deepcopy
from fastapi import HTTPException
from firebase_admin import firestore


class OperationsRepository:
    def __init__(self, repo): self.repo = repo

    def ref(self): return self.repo.db.collection('operational_settings').document('usage')

    def current(self):
        if hasattr(self.repo, 'db'): return self.ref().get().to_dict()
        with self.repo.lock: return deepcopy(self.repo.read().get('usage_policy', {}).get('current'))

    def history(self, offset, limit):
        if hasattr(self.repo, 'db'):
            return [d.to_dict() for d in self.ref().collection('events').order_by('revision', direction=firestore.Query.DESCENDING).offset(offset).limit(limit).stream()]
        with self.repo.lock:
            events = self.repo.read().get('usage_policy', {}).get('events', {}).values()
            return deepcopy(sorted(events, key=lambda e: e['revision'], reverse=True)[offset:offset+limit])

    def save(self, actor, event):
        def validate(profile, current, old):
            if not profile or profile.get('role') != 'admin' or not profile.get('approved'):
                raise HTTPException(403, '관리자 권한이 필요합니다.')
            if old:
                if old['fingerprint'] != event['fingerprint'] or old['actor_uid'] != actor.uid:
                    raise HTTPException(409, '같은 요청 ID의 내용이 다릅니다.')
                return {k: old[k] for k in ('revision', 'request_id', 'created_at')}
            if (current or {}).get('revision', 0) != event['parent_revision']:
                raise HTTPException(409, '운영 한도가 바뀌었습니다. 최신 설정을 불러오세요.')
            return None
        if hasattr(self.repo, 'db'):
            ref = self.ref(); child = ref.collection('events').document(event['request_id'])
            @firestore.transactional
            def write(tx):
                profile = self.repo.db.collection('users').document(actor.uid).get(transaction=tx).to_dict()
                current = ref.get(transaction=tx).to_dict()
                old = child.get(transaction=tx).to_dict()
                replay = validate(profile, current, old)
                if replay: return replay
                tx.create(child, event); tx.set(ref, event)
                return {k: event[k] for k in ('revision', 'request_id', 'created_at')}
            return write(self.repo.db.transaction())
        with self.repo.lock:
            data = self.repo.read(); settings = data.setdefault('usage_policy', {'events': {}})
            replay = validate(data['users'].get(actor.uid), settings.get('current'), settings['events'].get(event['request_id']))
            if replay: return replay
            settings['current'] = event; settings['events'][event['request_id']] = event
            self.repo.write(data)
            return {k: event[k] for k in ('revision', 'request_id', 'created_at')}

    def page(self, kind, after, limit):
        # Projection deliberately excludes names, text, hashes, consent, response bodies and paths to media.
        fields = ['owner_uid', 'status', 'created_at', 'updated_at']
        fields += ['size_bytes', 'audio.duration_seconds'] if kind == 'jobs' else ['mode', 'external_asr_calls', 'provider_charge_krw', 'error_code',
            *[f'providers.{provider}.{key}' for provider in ('cloudflare', 'google', 'openrouter') for key in ('status', 'completed_chunks', 'total_chunks')]]
        if hasattr(self.repo, 'db'):
            query = self.repo.db.collection_group(kind).select(fields).order_by('__name__')
            if after: query = query.start_after({'__name__': self.repo.db.document(after)})
            return [(d.reference.path, d.to_dict()) for d in query.limit(limit+1).stream()]
        with self.repo.lock:
            data = self.repo.read(); items = []
            if kind == 'jobs':
                for pid, jobs in data.get('jobs', {}).items():
                    items.extend((f'projects/{pid}/jobs/{jid}', row) for jid, row in jobs.items())
            else:
                for pid, jobs in data.get('transcription_runs', {}).items():
                    for jid, runs in jobs.items():
                        items.extend((f'projects/{pid}/jobs/{jid}/runs/{rid}', row) for rid, row in runs.items())
            return deepcopy(sorted((p, r) for p, r in items if not after or p > after)[:limit+1])
