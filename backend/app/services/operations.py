"""Read-only operational metadata and explicit admin safeguards; never a provider bill."""
import base64
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, ROUND_UP
import hashlib
import hmac
import json
import math
from pathlib import Path
import secrets
import threading
import time
from uuid import UUID
from pydantic import ValidationError

from fastapi import HTTPException
from app.repositories.operations import OperationsRepository
from app.schemas.models import now
from app.schemas.operations import UsagePolicy

REFERENCE = json.loads((Path(__file__).resolve().parents[1] / 'data' / 'usage-reference.json').read_text(encoding='utf-8'))
ERRORS = set('RATE_LIMIT AUTH UPSTREAM REQUEST_REJECTED RESPONSE_TOO_LARGE RESULT_UNCONFIRMED INVALID_RESPONSE CHUNK_SIZE_LIMIT EXTERNAL_CALLS_DISABLED RESULT_PROVENANCE_INVALID ORIGINAL_HASH_MISMATCH LOCAL_DAILY_LIMIT LOCAL_MONTHLY_LIMIT LOCAL_USER_LIMIT LOCAL_CALLS_PAUSED LOCAL_LEDGER_INVALID ACCESS_OR_AUDIO_INVALID ASR_PLAN_INVALID GOOGLE_ADC_UNAVAILABLE RUN_CANCELLED TEST_EXTERNAL_CALLS_DISABLED SIMULATED_FAILURE SIMULATED_TIMEOUT'.split())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()


def read_ledger(path):
    if not path.exists(): return {'requests': {}, 'seconds': 0}
    try:
        if path.stat().st_size > 2097152: raise ValueError()
        value = json.loads(path.read_text(encoding='utf-8'))
        requests = value['requests']
        if not isinstance(requests, dict) or len(requests) > 20000: raise ValueError()
        total = 0
        for item in requests.values():
            seconds = item.get('seconds') if isinstance(item, dict) else item
            if type(seconds) is not int or not 1 <= seconds <= 30: raise ValueError()
            if isinstance(item, dict) and (not isinstance(item.get('owner_uid'), str) or not 1 <= len(item['owner_uid']) <= 128): raise ValueError()
            total += seconds
        if type(value['seconds']) is not int or value['seconds'] != total: raise ValueError()
        return value
    except (OSError, ValueError, KeyError, TypeError, UnicodeError):
        raise HTTPException(503, '로컬 호출 원장을 확인할 수 없어 새 전송을 차단했습니다.') from None


class OperationsService:
    def __init__(self, repo, jobs):
        self.repo = OperationsRepository(repo)
        self.settings = jobs.settings; self.storage = jobs.storage
        self.cursor_key = secrets.token_bytes(32)
        self.cache_lock = threading.RLock(); self.cached = None; self.cache_until = 0

    def defaults(self):
        return UsagePolicy(monthly_budget_krw=min(500, self.settings.monthly_budget_krw),
                           daily_calls=self.settings.cloudflare_daily_call_limit, daily_seconds=self.settings.cloudflare_daily_audio_seconds,
                           monthly_calls=self.settings.cloudflare_daily_call_limit*31, monthly_seconds=self.settings.cloudflare_daily_audio_seconds*31,
                           user_daily_calls=self.settings.cloudflare_daily_call_limit, user_daily_seconds=self.settings.cloudflare_daily_audio_seconds).model_dump()

    def policy(self):
        current = self.repo.current()
        limits = self.defaults()
        try: values = UsagePolicy.model_validate(current['policy']).model_dump() if current else deepcopy(limits)
        except (ValidationError, KeyError, TypeError): raise HTTPException(503, '운영 한도 설정을 확인할 수 없어 새 요청을 차단했습니다.') from None
        effective = {k: min(v, limits[k]) if type(v) is int else v for k, v in values.items()}
        # API and analysis throttles may be raised within their fixed schema bounds.
        for k in ('api_per_minute', 'analysis_per_minute', 'create_per_minute'): effective[k] = values[k]
        return {'revision': current['revision'] if current else 0, 'policy': values, 'effective': effective,
                'hard_limits': {**limits, 'api_per_minute': 600, 'create_per_minute': 60}, 'updated_at': current['created_at'] if current else None,
                'additional_paid_integrations_enabled': False, 'actual_monthly_charge_krw': None, 'remaining_budget_krw': None}

    def cached_limits(self):
        with self.cache_lock:
            if self.cached is None or time.monotonic() >= self.cache_until:
                self.cached = self.policy()['effective']; self.cache_until = time.monotonic()+5
            return deepcopy(self.cached)

    def save(self, payload, actor):
        values = payload.policy.model_dump(); limits = self.defaults()
        for key in ('monthly_budget_krw', 'daily_calls', 'daily_seconds', 'monthly_calls', 'monthly_seconds', 'user_daily_calls', 'user_daily_seconds'):
            if values[key] > limits[key]: raise HTTPException(422, '서버 환경의 기존 예산·전송 상한을 높일 수 없습니다.')
        event = {'request_id': str(payload.request_id), 'revision': payload.expected_revision+1, 'parent_revision': payload.expected_revision,
                 'policy': values, 'reason': payload.reason, 'actor_uid': actor.uid, 'created_at': now(),
                 'fingerprint': digest({'policy': values, 'reason': payload.reason, 'parent_revision': payload.expected_revision})}
        receipt = self.repo.save(actor, event)
        with self.cache_lock: self.cached = None
        return receipt

    def account(self): return hashlib.sha256(self.settings.cloudflare_account_id.encode()).hexdigest()[:12]

    def ledger_usage(self, month, uid=None, today=None):
        today = today or datetime.now(timezone.utc).date().isoformat()
        result = {k: 0 for k in ('day_calls', 'day_seconds', 'month_calls', 'month_seconds', 'user_day_calls', 'user_day_seconds', 'legacy_unattributed_calls')}
        for path in self.storage.root.glob(f'.cf-{self.account()}-{month}-??.json'):
            try: datetime.fromisoformat(path.stem[-10:])
            except ValueError: raise HTTPException(503, '로컬 호출 원장의 날짜를 확인할 수 없습니다.') from None
            ledger = read_ledger(path)
            is_today = path.name.endswith(f'{today}.json')
            for item in ledger['requests'].values():
                seconds = item['seconds'] if isinstance(item, dict) else item
                result['month_calls'] += 1; result['month_seconds'] += seconds
                legacy = not isinstance(item, dict)
                if legacy: result['legacy_unattributed_calls'] += 1
                if is_today:
                    result['day_calls'] += 1; result['day_seconds'] += seconds
                    # Legacy entries cannot prove ownership: count them against each user's limit.
                    if legacy or item['owner_uid'] == uid:
                        result['user_day_calls'] += 1; result['user_day_seconds'] += seconds
        return result

    def check_local_allowance(self, uid, calls, seconds):
        policy = self.policy()['effective']  # Fresh for each dispatch, no throttle-cache delay.
        if policy['cloudflare_paused']: return 'LOCAL_CALLS_PAUSED'
        stamp = datetime.now(timezone.utc).date().isoformat()
        usage = self.ledger_usage(stamp[:7], uid, stamp)
        for code, checks in [
            ('LOCAL_DAILY_LIMIT', [('day_calls', 'daily_calls', calls), ('day_seconds', 'daily_seconds', seconds)]),
            ('LOCAL_MONTHLY_LIMIT', [('month_calls', 'monthly_calls', calls), ('month_seconds', 'monthly_seconds', seconds)]),
            ('LOCAL_USER_LIMIT', [('user_day_calls', 'user_daily_calls', calls), ('user_day_seconds', 'user_daily_seconds', seconds)]),
        ]:
            if any(usage[u]+extra > policy[p] for u, p, extra in checks): return code
        return None

    def preflight(self, uid, pieces):
        seconds = sum(math.ceil((p.end_ms-p.start_ms)/1000) for p in pieces)
        code = self.check_local_allowance(uid, len(pieces), seconds) if self.settings.asr_mode in {'cloudflare', 'multi'} else 'EXTERNAL_CALLS_DISABLED'
        reference = REFERENCE['cloudflare']
        return {'allowed_by_local_limits': code is None, 'reason': code, 'planned_calls': len(pieces), 'rounded_audio_seconds': seconds,
                'estimated_neurons': str((Decimal(seconds)*Decimal(reference['neurons_per_audio_minute'])/60).quantize(Decimal('0.01'), rounding=ROUND_UP)),
                'tariff_equivalent_usd': str((Decimal(seconds)*Decimal(reference['unit_usd_per_audio_minute'])/60).quantize(Decimal('0.000001'), rounding=ROUND_UP)),
                'estimated_net_charge_krw': None, 'provider_remaining_free_neurons': None,
                'reservation_scope': 'dispatch_only_not_whole_job', 'reference': deepcopy(reference), 'checked_at': REFERENCE['checked_at'], 'observed_at': now()}

    def encode_cursor(self, kind, path, uid):
        body = base64.urlsafe_b64encode(json.dumps([kind, path, uid]).encode()).decode().rstrip('=')
        signature = hmac.new(self.cursor_key, body.encode(), hashlib.sha256).hexdigest()
        return body+'.'+signature

    def decode_cursor(self, token, kind, uid):
        if not token: return None
        try:
            body, signature = token.rsplit('.', 1)
            if not hmac.compare_digest(signature, hmac.new(self.cursor_key, body.encode(), hashlib.sha256).hexdigest()): raise ValueError()
            saved_kind, path, owner = json.loads(base64.urlsafe_b64decode(body+'='*(-len(body)%4)))
            if saved_kind != kind or owner != uid or not isinstance(path, str) or len(path) > 1500: raise ValueError()
            return path
        except (ValueError, TypeError, UnicodeError): raise HTTPException(409, '조회 페이지가 만료됐습니다. 처음부터 불러오세요.') from None

    def page(self, kind, cursor, limit, actor):
        after = self.decode_cursor(cursor, kind, actor.uid)
        docs = self.repo.page(kind, after, limit); rows = []
        for path, row in docs[:limit]:
            parts = path.split('/')
            if len(parts) != (4 if kind == 'jobs' else 6) or parts[0] != 'projects' or parts[2] != 'jobs' or (kind == 'runs' and parts[4] != 'runs'): continue
            try:
                for i in (1, 3) if kind == 'jobs' else (1, 3, 5): UUID(parts[i])
            except ValueError: continue
            issues = []
            def stamp(key):
                value = row.get(key)
                try:
                    parsed = datetime.fromisoformat(value)
                    if parsed.tzinfo is None: raise ValueError()
                    return parsed.astimezone(timezone.utc).isoformat()
                except (ValueError, TypeError, OverflowError): issues.append(key); return None
            def number(key, value, integer=True):
                if (type(value) is int or not integer and type(value) is float) and math.isfinite(value) and value >= 0:
                    return value
                issues.append(key); return None
            allowed = {'UPLOADING', 'VALIDATING', 'READY', 'EXPIRED', 'CANCELLED', 'FAILED'} if kind == 'jobs' else {'QUEUED', 'RUNNING', 'SUCCEEDED', 'PARTIAL', 'FAILED', 'CANCELLED'}
            status = row.get('status')
            if not isinstance(status, str) or status not in allowed: status = 'UNKNOWN'; issues.append('status')
            owner = row.get('owner_uid')
            if not isinstance(owner, str) or not 1 <= len(owner) <= 128: owner = None; issues.append('owner_uid')
            basic = {'project_id': parts[1], 'job_id': parts[3], 'owner_uid': owner,
                     'status': status, 'created_at': stamp('created_at'), 'updated_at': stamp('updated_at')}
            if kind == 'jobs':
                audio = row.get('audio')
                duration = audio.get('duration_seconds') if isinstance(audio, dict) else None
                basic.update(size_bytes=number('size_bytes', row.get('size_bytes')), duration_seconds=number('duration_seconds', duration, False) if duration is not None else None)
            else:
                mode = row.get('mode')
                if not isinstance(mode, str) or mode not in {'mock', 'live'}: mode = 'unknown'; issues.append('mode')
                error = row.get('error_code')
                basic.update(run_id=parts[5], mode=mode, external_asr_calls=number('external_asr_calls', row.get('external_asr_calls')),
                             provider_charge_krw=number('provider_charge_krw', row['provider_charge_krw']) if row.get('provider_charge_krw') is not None else None,
                             error_code=error if isinstance(error, str) and error in ERRORS else ('OTHER' if error else None),
                             providers={})
                providers = row.get('providers') or {}
                for key in ('cloudflare', 'google', 'openrouter'):
                    value = providers.get(key) if isinstance(providers, dict) else None
                    if not isinstance(value, dict): continue
                    state = value.get('status')
                    if not isinstance(state, str) or state not in {'PENDING', 'RUNNING', 'SUCCEEDED', 'FAILED', 'UNKNOWN', 'CANCELLED', 'SKIPPED'}: state = 'UNKNOWN'
                    basic['providers'][key] = {'status': state, 'completed_chunks': number('completed_chunks', value.get('completed_chunks')), 'total_chunks': number('total_chunks', value.get('total_chunks'))}
            basic['invalid_fields'] = sorted(set(issues))
            rows.append(basic)
        return {'kind': kind, 'items': rows, 'next_cursor': self.encode_cursor(kind, docs[limit-1][0], actor.uid) if len(docs)>limit else None,
                'observed_at': now(), 'scope': 'stored_metadata_by_document_path', 'scanned_documents': min(limit, len(docs)), 'atomic_snapshot': False}

    def dashboard(self, month):
        usage = self.ledger_usage(month)
        today = datetime.now(timezone.utc).date().isoformat()
        if month != today[:7]: usage['day_calls'] = usage['day_seconds'] = None
        return {'month': month, 'timezone': 'UTC', 'observed_at': now(), 'policy': self.policy(),
                'today_utc': today,
                'local_reservations': {k: v for k, v in usage.items() if not k.startswith('user_')},
                'reservation_scope': 'this_server_auth_project_and_configured_account_only',
                'provider_bill_krw': None, 'provider_remaining_free_neurons': None, 'firestore_actual_usage': None,
                'reference': deepcopy(REFERENCE),
                'connections': {'firebase': self.settings.auth_mode,
                                'cloudflare': 'configured' if self.settings.asr_mode in {'cloudflare', 'multi'} else 'disabled',
                                'google_stt': 'configured' if self.settings.asr_mode == 'multi' else 'not_connected',
                                'openrouter': 'disabled_new_runs' if self.settings.asr_mode == 'multi' else 'not_connected'}}
