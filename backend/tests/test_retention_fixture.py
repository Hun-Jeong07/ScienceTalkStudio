from copy import deepcopy
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4
import pytest
from app.services.retention_fixture import (
    ADMIN,OWNER,OTHER,PATHS,PURPOSE,FixtureError,FixtureRetention,disposable_fixture,digest,
)
from app.services.audio_storage import file_lock


@pytest.fixture
def lab():
    clock=[1000.0]
    with disposable_fixture(clock=lambda:clock[0]) as case:
        yield case,clock


def policy(case):
    return case.set_policy(ADMIN,0,{key:0 for key in PATHS},'합성 검증 전용 · 실제 보존 정책이 아님')


def requested(case,categories):
    value=case.preview(OWNER,categories)
    return case.request(OWNER,uuid4(),categories,value['preview_sha256'],'합성 파일 실행 검증')


def approved(case,categories):
    plan=requested(case,categories)
    value=case.approval_preview(ADMIN,plan['id'])
    return case.approve(ADMIN,plan['id'],plan['revision'],value['preview_sha256'],PURPOSE)


def finish(case,plan):
    while plan['state']!='COMPLETED':
        case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())
        plan=case.get(OWNER,plan['id'])
    return plan


def test_default_null_period_and_metadata_only_approval_never_execute(lab):
    case,_=lab
    preview=case.preview(OWNER,['original_audio'])
    with pytest.raises(FixtureError,match='PERIOD_NOT_DUE'):
        case.request(OWNER,uuid4(),['original_audio'],preview['preview_sha256'],'검증')
    policy(case);plan=requested(case,['original_audio'])
    value=case.approval_preview(ADMIN,plan['id'])
    with pytest.raises(FixtureError,match='METADATA_APPROVAL_IS_NOT_EXECUTION'):
        case.approve(ADMIN,plan['id'],1,value['preview_sha256'],'metadata_review_only')
    with pytest.raises(FixtureError,match='EXECUTION_NOT_APPROVED'):
        case.execute_one(ADMIN,plan['id'],1,uuid4())
    assert case.read_artifact(OWNER,'original_audio')


def test_asr_audio_review_and_history_have_independent_public_fixture_lifetimes(lab):
    case,_=lab;policy(case)
    original={key:case.read_artifact(OWNER,key) for key in PATHS}
    finish(case,approved(case,['asr_original']))
    with pytest.raises(FixtureError,match='ARTIFACT_UNAVAILABLE'):case.read_artifact(OWNER,'asr_original')
    assert all(case.read_artifact(OWNER,key)==value for key,value in original.items() if key!='asr_original')
    finish(case,approved(case,['original_audio']))
    for extension in ('txt','csv','json'):
        content,mime=case.export_review(OWNER,extension)
        assert '합성' in content and mime
    assert case.read_artifact(OWNER,'edit_history')==original['edit_history']
    finish(case,approved(case,['reviewed_transcript']))
    assert case.read_artifact(OWNER,'edit_history')==original['edit_history']
    assert case.read_artifact(OWNER,'temporary_audio')==original['temporary_audio']
    finish(case,approved(case,['edit_history','temporary_audio']))
    current=case.preview(OWNER,list(PATHS))
    assert all(not item['present'] and item['recorded_deleted'] for item in current['inventory'].values())


@pytest.mark.parametrize('point',['after_intent','before_unlink','after_unlink','after_receipt'])
def test_process_crash_and_response_loss_resume_same_intent_without_double_unlink(lab,point):
    case,clock=lab;policy(case);plan=approved(case,['original_audio']);identifier=uuid4()
    observed=[]
    def crash(stage,category):
        observed.append(stage)
        if stage==point:raise RuntimeError('simulated process interruption')
    case.fault=crash
    with pytest.raises(RuntimeError):case.execute_one(ADMIN,plan['id'],plan['revision'],identifier)
    restarted=FixtureRetention(case.root,clock=lambda:clock[0])
    result=restarted.execute_one(ADMIN,plan['id'],plan['revision'],identifier)
    assert result['state']=='COMPLETED' and result['receipt']['absent']
    assert restarted.execute_one(ADMIN,plan['id'],plan['revision'],identifier)==result
    events=restarted.audit(OWNER)
    assert sum(e['kind']=='DELETE_INTENT' for e in events)==1
    assert sum(e['kind']=='DELETE_RECEIPT' for e in events)==1
    assert result['receipt']['observation']==('ABSENT_AFTER_RECORDED_INTENT' if point=='after_unlink' else 'REMOVED_IN_THIS_STEP')
    assert restarted.get(OWNER,plan['id'])['completed_proof']
    assert case.read_artifact(OWNER,'edit_history')


def test_hold_policy_revision_expiry_and_current_approval_role_block_each_step(lab):
    case,clock=lab;policy(case);plan=approved(case,list(PATHS))
    case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4());plan=case.get(OWNER,plan['id'])
    case.set_hold(OWNER,0,True)
    with pytest.raises(FixtureError,match='HOLD_ACTIVE'):case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())
    case.set_hold(OWNER,1,False)
    with pytest.raises(FixtureError,match='APPROVAL_GUARD_CHANGED'):case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())
    preview=case.approval_preview(ADMIN,plan['id']);plan=case.approve(ADMIN,plan['id'],plan['revision'],preview['preview_sha256'],PURPOSE)
    clock[0]+=601
    with pytest.raises(FixtureError,match='APPROVAL_EXPIRED'):case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())
    preview=case.approval_preview(ADMIN,plan['id']);plan=case.approve(ADMIN,plan['id'],plan['revision'],preview['preview_sha256'],PURPOSE)
    case.set_principal(ADMIN,OWNER,False,'pending')
    with pytest.raises(FixtureError,match='FORBIDDEN'):case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())


def test_unexplained_missing_changed_unknown_and_hardlinked_files_are_not_deleted(lab):
    case,_=lab;policy(case);plan=approved(case,['original_audio'])
    source=case.root/PATHS['original_audio'];before=source.read_bytes()
    source.write_bytes(b'not the public fixture')
    with pytest.raises(FixtureError,match='ARTIFACT_CHANGED'):case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())
    assert source.read_bytes()==b'not the public fixture'
    source.write_bytes(before)
    foreign=case.root/'artifacts'/'unknown.txt';foreign.write_text('generated test-only marker',encoding='utf-8')
    with pytest.raises(FixtureError,match='UNKNOWN_ARTIFACT'):case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())
    foreign.unlink()
    other=case.root/PATHS['temporary_audio'];other.unlink();os.link(source,other)
    with pytest.raises(FixtureError,match='ARTIFACT_CHANGED'):case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())
    other.unlink();other.write_bytes(before)
    source.unlink()
    with pytest.raises(FixtureError,match='UNEXPLAINED_MISSING_ARTIFACT'):case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())


def test_reconciliation_never_deletes_with_hold_and_can_abort_or_observe_absence(lab):
    case,clock=lab;policy(case);plan=approved(case,['original_audio','temporary_audio']);identifier=uuid4()
    def crash(point,category):
        if point=='after_intent':raise RuntimeError('interrupt before unlink')
    case.fault=crash
    with pytest.raises(RuntimeError):case.execute_one(ADMIN,plan['id'],plan['revision'],identifier)
    restarted=FixtureRetention(case.root,clock=lambda:clock[0]);restarted.set_hold(OWNER,0,True)
    result=restarted.reconcile(ADMIN,plan['id'],identifier)
    assert result['no_file_removed'] and restarted.read_artifact(OWNER,'original_audio')
    assert restarted.get(OWNER,plan['id'])['state']=='PAUSED'
    assert restarted.execute_one(ADMIN,plan['id'],plan['revision'],identifier)==result
    current=restarted.get(OWNER,plan['id']);restarted.withdraw(OWNER,plan['id'],current['revision'])
    restarted.set_hold(OWNER,1,False);plan=approved(restarted,['original_audio','temporary_audio']);identifier=uuid4()
    def crash_after(point,category):
        if point=='after_unlink':raise RuntimeError('interrupt after unlink')
    restarted.fault=crash_after
    with pytest.raises(RuntimeError):restarted.execute_one(ADMIN,plan['id'],plan['revision'],identifier)
    final=FixtureRetention(case.root,clock=lambda:clock[0]);final.set_hold(OWNER,2,True)
    observed=final.reconcile(ADMIN,plan['id'],identifier)
    assert observed['receipt']['observation']=='ABSENT_AFTER_RECORDED_INTENT'
    assert final.read_artifact(OWNER,'temporary_audio')


def test_scope_permissions_revisions_leases_withdrawal_and_lock_are_enforced(lab,tmp_path):
    case,_=lab;policy(case)
    with pytest.raises(FixtureError,match='NOT_A_DISPOSABLE_FIXTURE_ROOT'):FixtureRetention(tmp_path)
    with pytest.raises(FixtureError,match='NOT_FIXTURE_OWNER'):case.preview(OTHER,['original_audio'])
    plan=approved(case,['original_audio']);other=requested(case,['original_audio'])
    preview=case.approval_preview(ADMIN,other['id'])
    with pytest.raises(FixtureError,match='ARTIFACT_LEASED'):case.approve(ADMIN,other['id'],1,preview['preview_sha256'],PURPOSE)
    with pytest.raises(FixtureError,match='FORBIDDEN'):case.execute_one(OWNER,plan['id'],plan['revision'],uuid4())
    with pytest.raises(FixtureError,match='REVISION_CONFLICT'):case.execute_one(ADMIN,plan['id'],0,uuid4())
    with file_lock(case.control/'lock'):
        with pytest.raises(FixtureError,match='BUSY'):case.get(OWNER,plan['id'])
    current=case.withdraw(OWNER,plan['id'],plan['revision'])
    with pytest.raises(FixtureError,match='EXECUTION_NOT_APPROVED'):case.execute_one(ADMIN,plan['id'],current['revision'],uuid4())
    assert case.read_artifact(OWNER,'original_audio')


def test_state_manifest_and_event_corruption_never_reaches_file_removal(lab):
    case,_=lab;policy(case);plan=approved(case,['original_audio'])
    path=case.control/'state.json';saved=path.read_bytes();envelope=json.loads(saved)
    envelope['payload']['events'][0]['kind']='FORGED'
    envelope['sha256']=digest(envelope['payload']);path.write_text(json.dumps(envelope),encoding='utf-8')
    with pytest.raises(FixtureError,match='STATE_INTEGRITY_FAILED'):case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())
    path.write_bytes(saved)
    manifest=case.control/'fixture.json';value=json.loads(manifest.read_bytes());value['auth_mode']='firebase';manifest.write_text(json.dumps(value),encoding='utf-8')
    with pytest.raises(FixtureError,match='INVALID_PUBLIC_FIXTURE'):case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())
    assert (case.root/PATHS['original_audio']).is_file()


@pytest.mark.parametrize('point',['after_intent','after_unlink'])
def test_abrupt_process_exit_releases_os_lock_and_recovers_recorded_intent(lab,point):
    case,clock=lab;policy(case);plan=approved(case,['original_audio']);identifier=uuid4()
    code="""import os,sys
from app.services.retention_fixture import FixtureRetention,ADMIN
def interrupt(stage,category):
    if stage==sys.argv[5]:os._exit(17)
case=FixtureRetention(sys.argv[1],clock=lambda:float(sys.argv[6]),fault=interrupt)
case.execute_one(ADMIN,sys.argv[2],int(sys.argv[3]),sys.argv[4])
"""
    result=subprocess.run([sys.executable,'-c',code,str(case.root),plan['id'],str(plan['revision']),str(identifier),point,str(clock[0])],
                          cwd=Path(__file__).resolve().parents[1],capture_output=True,timeout=20)
    assert result.returncode==17
    restarted=FixtureRetention(case.root,clock=lambda:clock[0])
    response=restarted.execute_one(ADMIN,plan['id'],plan['revision'],identifier)
    assert response['state']=='COMPLETED' and not restarted.get(OWNER,plan['id'])['pending_intents']


def test_linked_artifact_is_rejected_without_touching_external_target(lab,tmp_path):
    case,_=lab;policy(case);plan=approved(case,['original_audio'])
    source=case.root/PATHS['original_audio'];body=source.read_bytes()
    outside=tmp_path/'outside-synthetic.audio';outside.write_bytes(body)
    source.unlink()
    try:
        try:source.symlink_to(outside)
        except OSError:pytest.skip('Windows symbolic-link privilege is unavailable; CI covers this case.')
        with pytest.raises(FixtureError,match='LINK_NOT_ALLOWED'):case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())
        assert outside.read_bytes()==body
    finally:
        if source.is_symlink():source.unlink()
        if not source.exists():source.write_bytes(body)
