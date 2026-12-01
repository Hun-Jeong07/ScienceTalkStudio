from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from uuid import uuid4
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.main import create_app
from app.schemas.models import User
from app.schemas.operations import PolicyUpdate
from app.security.request_limits import RequestLimits
from test_uploads import ADMIN, OWNER, OTHER, setup
from test_cloudflare_runs import prepare, submit, process_runs, fake

BASE = '/api/v1/admin/operations'
MONTH = datetime.now(timezone.utc).date().isoformat()[:7]


def update(client, **changes):
    current = client.get(BASE+'/policy', headers=ADMIN).json()
    return {'request_id': str(uuid4()), 'expected_revision': current['revision'], 'policy': {**current['policy'], **changes}, 'reason': '합성 운영 한도 검증'}


def ledger(app, requests, day=None):
    day = day or datetime.now(timezone.utc).date().isoformat()
    path = app.state.jobs.storage.root / f'.cf-{app.state.operations.account()}-{day}.json'
    path.write_text(json.dumps({'requests': requests, 'seconds': sum(v['seconds'] if isinstance(v, dict) else v for v in requests.values())}), encoding='utf-8')
    return path


def test_admin_scope_no_private_audio_names_or_transcripts_and_paginated_metadata(setup, monkeypatch):
    client, app, path, _, job = prepare(setup)
    monkeypatch.setattr(app.state.transcription.live, 'call', fake)
    run = submit(client, path)[0].json(); process_runs(app)
    # Deliberately put dangerous strings in fields excluded from the dashboard.
    with app.state.repo.lock:
        data = app.state.repo.read()
        data['jobs'][job['project_id']][job['id']]['file_name'] = 'PRIVATE_STUDENT_AUDIO.wav'
        data['jobs'][job['project_id']][job['id']]['error'] = 'PRIVATE_RAW_ERROR'
        app.state.repo.write(data)
    for headers in (OWNER, OTHER):
        assert client.get(BASE+'?month='+MONTH, headers=headers).status_code == 403
        assert client.get(BASE+'/pages?kind=jobs', headers=headers).status_code == 403
    assert client.get(BASE+'?month='+MONTH).status_code == 401
    before = app.state.transcription.repo.get(job['project_id'], job['id'], run['id'])
    pages = [client.get(BASE+'/pages?kind='+kind, headers=ADMIN) for kind in ('jobs', 'runs')]
    assert all(p.status_code == 200 for p in pages)
    text = ''.join(p.text for p in pages)
    assert all(value not in text for value in ('PRIVATE_', 'original_text', 'source_sha256', 'result_sha256', 'consent', 'synthetic.wav', 'test-only'))
    assert pages[0].json()['items'][0]['duration_seconds'] == 2
    assert pages[1].json()['items'][0]['external_asr_calls'] == 1
    assert pages[1].json()['items'][0]['provider_charge_krw'] is None
    assert app.state.transcription.repo.get(job['project_id'], job['id'], run['id']) == before
    assert client.get(path+'/'+run['id'], headers=ADMIN).status_code == 404


def test_cursor_no_duplicates_foreign_paths_rejected_and_restart_is_explicit(setup):
    client, app, path, settings, job = prepare(setup)
    with app.state.repo.lock:
        data = app.state.repo.read(); jobs = data['jobs'][job['project_id']]
        for _ in range(3):
            jid = str(uuid4()); jobs[jid] = {**job, 'id': jid}
        app.state.repo.write(data)
    ids = []; cursor = ''; first_cursor = None
    while True:
        page = client.get(BASE+'/pages', headers=ADMIN, params={'kind': 'jobs', 'limit': 1, 'cursor': cursor}).json()
        ids.extend(i['job_id'] for i in page['items'])
        cursor = page['next_cursor']
        first_cursor = first_cursor or cursor
        if not cursor: break
    assert len(ids) == len(set(ids)) == 4 and ids == sorted(ids)
    assert client.get(BASE+'/pages', headers=ADMIN, params={'kind': 'runs', 'cursor': first_cursor}).status_code == 409
    assert client.get(BASE+'/pages', headers=ADMIN, params={'kind': 'jobs', 'cursor': first_cursor+'bad'}).status_code == 409
    assert TestClient(create_app(settings)).get(BASE+'/pages', headers=ADMIN, params={'kind': 'jobs', 'cursor': first_cursor}).status_code == 409
    assert client.get(BASE+'/pages?kind=invalid', headers=ADMIN).status_code == 422
    assert client.get(BASE+'/pages?kind=jobs&limit=51', headers=ADMIN).status_code == 422


def test_defaults_are_not_bills_or_live_account_quotas_and_no_writes(setup):
    client, app, *_ = setup
    client.get('/api/v1/me', headers=ADMIN)
    before = app.state.repo.read()
    result = client.get(BASE+'?month='+MONTH, headers=ADMIN).json()
    assert result['provider_bill_krw'] is result['provider_remaining_free_neurons'] is result['firestore_actual_usage'] is None
    assert result['policy']['actual_monthly_charge_krw'] is result['policy']['remaining_budget_krw'] is None
    assert result['policy']['policy']['monthly_budget_krw'] == 500
    assert result['policy']['additional_paid_integrations_enabled'] is False
    assert result['local_reservations']['month_calls'] == 0
    assert app.state.repo.read() == before
    assert client.get(BASE+'?month=2026-13', headers=ADMIN).status_code == 422
    assert client.get(BASE+'?month=not-a-month', headers=ADMIN).status_code == 422


def test_policy_transaction_concurrent_winner_history_restart_and_old_replay(setup):
    client, app, _, settings = setup
    left = update(client, daily_calls=20); right = update(client, daily_calls=10)
    with ThreadPoolExecutor(2) as pool:
        result = list(pool.map(lambda body: client.put(BASE+'/policy', headers=ADMIN, json=body), (left, right)))
    assert sorted(r.status_code for r in result) == [200, 409]
    winner = left if result[0].status_code == 200 else right
    receipt = next(r.json() for r in result if r.status_code == 200)
    assert client.put(BASE+'/policy', headers=ADMIN, json=update(client, daily_calls=5)).status_code == 200
    restarted = TestClient(create_app(settings))
    assert restarted.put(BASE+'/policy', headers=ADMIN, json=winner).json() == receipt
    assert restarted.get(BASE+'/policy', headers=ADMIN).json()['policy']['daily_calls'] == 5
    history = restarted.get(BASE+'/policy/history?limit=1', headers=ADMIN).json()
    assert history['items'][0]['revision'] == 2 and history['next_offset'] == 1
    assert 'fingerprint' not in history['items'][0]
    assert restarted.put(BASE+'/policy', headers=ADMIN, json={**winner, 'reason': '違う'}).status_code == 409
    assert client.put(BASE+'/policy', headers=OWNER, json=winner).status_code == 403


@pytest.mark.parametrize('changes', [{'daily_calls': 241}, {'daily_seconds': 7201}, {'monthly_calls': 7441}, {'monthly_budget_krw': 501}, {'cloudflare_paused': 1}, {'analysis_per_minute': 0}, {'api_per_minute': 29}, {'additional_paid_integrations_enabled': True}])
def test_policy_cannot_raise_caps_enable_paid_or_accept_invalid_fields(setup, changes):
    client, *_ = setup
    assert client.put(BASE+'/policy', headers=ADMIN, json=update(client, **changes)).status_code == 422


def test_lower_server_environment_caps_and_revoked_admin_are_authoritative(setup):
    client, app, _, settings = setup
    body = update(client); actor = User(**client.get('/api/v1/me', headers=ADMIN).json())
    settings.cloudflare_daily_call_limit = 2
    assert client.put(BASE+'/policy', headers=ADMIN, json=body).status_code == 422
    settings.cloudflare_daily_call_limit = 240
    with app.state.repo.lock:
        data = app.state.repo.read(); data['users'][actor.uid].update(role='pending', approved=False); app.state.repo.write(data)
    with pytest.raises(HTTPException) as error: app.state.operations.save(PolicyUpdate(**body), actor)
    assert error.value.status_code == 403
    assert app.state.operations.repo.current() is None


def test_legacy_and_attributed_ledger_usage_is_conservative_and_never_a_bill(setup):
    client, app, *_ = setup
    ledger(app, {'old': 30, 'a': {'seconds': 10, 'owner_uid': 'local-researcher'}, 'b': {'seconds': 20, 'owner_uid': 'local-other'}})
    usage = app.state.operations.ledger_usage(MONTH, 'local-researcher')
    assert usage['month_calls'] == 3 and usage['month_seconds'] == 60
    assert usage['user_day_calls'] == 2 and usage['user_day_seconds'] == 40 and usage['legacy_unattributed_calls'] == 1
    stats = client.get(BASE+'?month='+MONTH, headers=ADMIN).json()
    assert stats['local_reservations']['day_calls'] == 3 and stats['provider_bill_krw'] is None
    assert 'user_day_calls' not in stats['local_reservations']
    old_month = '2020-01'
    assert client.get(BASE+'?month='+old_month, headers=ADMIN).json()['local_reservations']['day_calls'] is None


@pytest.mark.parametrize('changes,code', [({'cloudflare_paused': True}, 'LOCAL_CALLS_PAUSED'), ({'daily_calls': 1}, 'LOCAL_DAILY_LIMIT'), ({'monthly_calls': 1}, 'LOCAL_MONTHLY_LIMIT'), ({'user_daily_calls': 1}, 'LOCAL_USER_LIMIT')])
def test_new_run_preflight_and_dispatch_both_obey_fresh_admin_limits(setup, monkeypatch, changes, code):
    client, app, path, _, job = prepare(setup, 31)
    run = submit(client, path)[0].json()
    calls = []
    def record(audio):
        calls.append(1)
        return fake(audio)
    monkeypatch.setattr(app.state.transcription.live, 'call', record)
    body = update(client, **changes)
    assert client.put(BASE+'/policy', headers=ADMIN, json=body).status_code == 200
    process_runs(app)
    saved = app.state.transcription.repo.get(job['project_id'], job['id'], run['id'])
    assert saved['error_code'] == code
    assert len(calls) == (0 if changes.get('cloudflare_paused') else 1)
    estimate = client.get(path.rsplit('/runs', 1)[0]+'/cloudflare-estimate', headers=OWNER)
    assert estimate.status_code == 200 and estimate.json()['allowed_by_local_limits'] is False
    assert estimate.json()['estimated_net_charge_krw'] is None and estimate.json()['planned_calls'] == 2
    assert client.get(path.rsplit('/runs', 1)[0]+'/cloudflare-estimate', headers=ADMIN).status_code == 404
    assert submit(client, path)[0].status_code == 429


@pytest.mark.parametrize('bad', ['bad-json', '{"requests":{},"seconds":1}', '{"requests":{"x":true},"seconds":1}'])
def test_corrupt_ledger_fails_closed_without_dispatch_or_fabricated_zero(setup, monkeypatch, bad):
    client, app, path, *_ = prepare(setup)
    target = ledger(app, {}); target.write_text(bad, encoding='utf-8')
    monkeypatch.setattr(app.state.transcription.live, 'call', lambda _: pytest.fail('must not dispatch'))
    assert submit(client, path)[0].status_code == 503
    assert client.get(BASE+'?month='+MONTH, headers=ADMIN).status_code == 503


def test_user_rate_limit_prevents_profile_reads_and_returns_retry_after(setup, monkeypatch):
    client, app, *_ = setup
    client.put(BASE+'/policy', headers=ADMIN, json=update(client, api_per_minute=30, analysis_per_minute=1))
    stamp = [100.0]; app.state.request_limits = RequestLimits(app.state.operations, clock=lambda: stamp[0])
    original = app.state.repo.ensure_user; hits = []
    def count(*args): hits.append(1); return original(*args)
    monkeypatch.setattr(app.state.repo, 'ensure_user', count)
    for _ in range(30): assert client.get('/api/v1/me', headers=OWNER).status_code == 200
    limited = client.get('/api/v1/me', headers={**OWNER, 'X-Forwarded-For': 'spoofed'})
    assert limited.status_code == 429 and limited.headers['retry-after'] == '60'
    assert len(hits) == 30 and limited.headers['cache-control'] == 'no-store'
    assert client.get('/api/v1/me', headers=OTHER).status_code == 200
    stamp[0] += 60
    assert client.get('/api/v1/me', headers=OWNER).status_code == 200


def test_analysis_limit_no_admin_bypass_and_no_automatic_retry(setup):
    client, app, *_ = setup
    client.put(BASE+'/policy', headers=ADMIN, json=update(client, analysis_per_minute=1))
    app.state.request_limits = RequestLimits(app.state.operations)
    for headers in (ADMIN, OWNER):
        assert client.post('/api/v1/evaluation', headers=headers, json={'reference': '합성', 'hypothesis': '합성'}).status_code == 200
        assert client.post('/api/v1/evaluation', headers=headers, json={'reference': '합성', 'hypothesis': '합성'}).status_code == 429


def test_sliding_window_is_atomic_and_expiry_and_pre_auth_cors_work(setup):
    client, app, *_ = setup
    limiter = RequestLimits(app.state.operations, clock=lambda: 100)
    def hit(_):
        try: limiter.check([('user', 'private-uid', 30)]); return 200
        except HTTPException as error: return error.status_code
    with ThreadPoolExecutor(8) as pool: outcomes = list(pool.map(hit, range(60)))
    assert outcomes.count(200) == outcomes.count(429) == 30
    assert 'private-uid' not in repr(limiter.windows)
    app.state.request_limits = RequestLimits(app.state.operations, clock=lambda: 100)
    for _ in range(1200): app.state.request_limits.check([('client', 'testclient', 1200)])
    denied = client.get('/api/v1/me', headers={'Origin': 'http://127.0.0.1:5173'})
    assert denied.status_code == 429 and denied.headers['access-control-allow-origin'] == 'http://127.0.0.1:5173'
    assert client.get('/health').status_code == 200


def test_malformed_metadata_is_explicit_unknown_and_never_reflects_raw_fields(setup):
    client, app, path, _, job = prepare(setup)
    run = submit(client, path)[0].json()
    with app.state.repo.lock:
        data = app.state.repo.read()
        data['transcription_runs'][job['project_id']][job['id']][run['id']].update(status=['PRIVATE_BAD'], mode='PRIVATE_MODE', error_code='PRIVATE_ERROR', created_at='PRIVATE_DATE', external_asr_calls=-1)
        data['jobs'][job['project_id']][job['id']].update(audio={'duration_seconds': float('nan')})
        app.state.repo.write(data)
    page = client.get(BASE+'/pages?kind=runs', headers=ADMIN)
    assert page.status_code == 200 and 'PRIVATE_' not in page.text
    row = page.json()['items'][0]
    assert row['status']=='UNKNOWN' and row['mode']=='unknown' and row['error_code']=='OTHER'
    assert row['created_at'] is row['external_asr_calls'] is None
    assert set(row['invalid_fields']) >= {'status', 'mode', 'created_at', 'external_asr_calls'}
    assert client.get(BASE+'/pages?kind=jobs', headers=ADMIN).json()['items'][0]['duration_seconds'] is None


def test_atomic_monthly_reservation_between_runs_and_month_boundary(setup):
    from app.providers.contracts import ProviderFailure
    from app.schemas.transcription import AudioSlice
    client, app, *_ = prepare(setup)
    client.put(BASE+'/policy', headers=ADMIN, json=update(client, monthly_calls=1))
    day = datetime.now(timezone.utc).date().isoformat()
    previous = '2025-01-01' if not day.startswith('2025-01') else '2024-12-01'
    ledger(app, {'legacy-previous-month': 30}, previous)
    runs = [{'id': str(uuid4()), 'job_id': str(uuid4()), 'owner_uid': 'local-researcher'} for _ in range(2)]
    piece = AudioSlice(index=0, start_ms=0, end_ms=1000)
    def reserve(run):
        try: app.state.transcription.live.reserve(run, piece); return 'reserved'
        except ProviderFailure as error: return error.code
        except HTTPException as error: return error.status_code
    with ThreadPoolExecutor(2) as pool: results = list(pool.map(reserve, runs))
    assert results.count('reserved') == 1
    assert all(r in ('reserved', 'LOCAL_MONTHLY_LIMIT', 409) for r in results)
    assert app.state.operations.ledger_usage(MONTH)['month_calls'] == 1


def test_monthly_seconds_user_seconds_and_existing_id_replay_keep_history(setup, monkeypatch):
    client, app, path, _, job = prepare(setup)
    monkeypatch.setattr(app.state.transcription.live, 'call', fake)
    response, body = submit(client, path); process_runs(app)
    first = response.json()
    client.put(BASE+'/policy', headers=ADMIN, json=update(client, monthly_seconds=2, user_daily_seconds=2, cloudflare_paused=True))
    assert client.post(path+'/cloudflare', headers=OWNER, json=body).json()['id'] == first['id']
    client.put(BASE+'/policy', headers=ADMIN, json=update(client, monthly_seconds=2, user_daily_seconds=2, cloudflare_paused=False))
    assert app.state.operations.check_local_allowance('local-researcher', 1, 1) == 'LOCAL_MONTHLY_LIMIT'
    client.put(BASE+'/policy', headers=ADMIN, json=update(client, monthly_seconds=100, user_daily_seconds=2))
    assert app.state.operations.check_local_allowance('local-researcher', 1, 1) == 'LOCAL_USER_LIMIT'
    assert app.state.operations.check_local_allowance('local-other', 1, 1) is None


def test_corrupt_policy_and_ledger_date_fail_closed(setup):
    client, app, *_ = prepare(setup)
    body=update(client)
    client.put(BASE+'/policy', headers=ADMIN, json=body)
    with app.state.repo.lock:
        data=app.state.repo.read(); data['usage_policy']['current']['policy']['daily_calls']=True; app.state.repo.write(data)
    assert client.get(BASE+'/policy', headers=ADMIN).status_code==503
