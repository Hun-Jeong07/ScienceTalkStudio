import os
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from firebase_admin import auth

from app.config import Settings
from app.main import create_app
from app.services.firebase import firebase_app

pytestmark=pytest.mark.skipif(os.getenv("RUN_FIREBASE_EMULATOR_TESTS")!="1", reason="Firebase Emulator 통합 테스트 전용")


def test_auth_approval_firestore_projects_and_isolation(tmp_path):
    settings=Settings(_env_file=None,app_env="test",auth_mode="emulator",firebase_project_id="demo-sciencetalk",firebase_auth_emulator_host="127.0.0.1:9099",firestore_emulator_host="127.0.0.1:8080",local_data_dir=tmp_path,
        access_audit_enabled=True,access_audit_key='ef'*32,access_audit_retention_days=7,access_audit_authority='Emulator 합성 접근 기록 검증 전용')
    sdk=firebase_app(settings)
    def identity(label):
        email=f"{label}-{uuid4().hex}@example.invalid"
        user=auth.create_user(email=email,email_verified=True,password="local-test-password-123",display_name=label,app=sdk)
        response=httpx.post("http://127.0.0.1:9099/identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=emulator-only",json={"email":email,"password":"local-test-password-123","returnSecureToken":True})
        response.raise_for_status()
        return user.uid,email,{"Authorization":"Bearer "+response.json()["idToken"]}
    admin_uid,_,admin=identity("admin");uid,email,researcher=identity("researcher");_,_,outsider=identity("outsider")
    settings.bootstrap_admin_uids=[admin_uid]
    client=TestClient(create_app(settings))
    assert client.get("/api/v1/me",headers=admin).json()["role"] == "admin"
    assert client.get("/api/v1/me",headers=researcher).json()["role"] == "pending"
    assert client.post("/api/v1/jobs",headers=researcher).status_code == 403
    assert client.patch(f"/api/v1/admin/users/{uid}",json={"role":"researcher"},headers=admin).status_code == 200
    p=client.post("/api/v1/projects",json={"title":"Emulator 연구","description":"합성 테스트"},headers=researcher)
    assert p.status_code == 201
    pid=p.json()["id"]
    # 새 앱 인스턴스에서도 같은 Firestore 데이터를 읽는다.
    restarted=TestClient(create_app(settings))
    assert restarted.get(f"/api/v1/projects/{pid}",headers=researcher).json()["title"] == "Emulator 연구"
    outsider_uid=client.get("/api/v1/me",headers=outsider).json()["uid"]
    client.patch(f"/api/v1/admin/users/{outsider_uid}",json={"role":"collaborator"},headers=admin)
    assert client.get(f"/api/v1/projects/{pid}",headers=outsider).status_code == 404
    project=client.patch(f"/api/v1/projects/{pid}",json={"title":"수정","revision":1},headers=researcher)
    assert project.status_code == 200 and project.json()["revision"] == 2
    assert client.patch(f"/api/v1/projects/{pid}",json={"title":"충돌","revision":1},headers=researcher).status_code == 409
    outsider_profile=client.get("/api/v1/me",headers=outsider).json()
    shared=client.post(f"/api/v1/projects/{pid}/collaborators",json={"email":outsider_profile["email"],"revision":2},headers=researcher)
    assert shared.status_code == 200
    assert client.get(f"/api/v1/projects/{pid}",headers=outsider).status_code == 200
    # 실제 SDK를 통해 프로젝트 하위 작업 문서와 큐/디스크를 함께 검증한다.
    import hashlib
    import io
    import wave
    output=io.BytesIO()
    with wave.open(output,"wb") as sound:
        sound.setnchannels(1); sound.setsampwidth(2); sound.setframerate(16000); sound.writeframes(b"\0\0"*16000)
    audio=output.getvalue()
    jobs=f"/api/v1/projects/{pid}/jobs"
    job=client.post(jobs,headers=researcher,json={"request_id":str(uuid4()),"file_name":"emulator-synthetic.wav","size_bytes":len(audio),"sha256":hashlib.sha256(audio).hexdigest(),"consent":"authorized_non_student","participant_count":4})
    assert job.status_code == 201
    jid=job.json()["id"]
    assert client.put(f"{jobs}/{jid}/audio?offset=0",headers={**researcher,"Content-Type":"application/octet-stream"},content=audio).status_code == 200
    assert client.post(f"{jobs}/{jid}/complete",headers=researcher).status_code == 202
    recovered_app=create_app(settings)
    for marker in recovered_app.state.jobs.storage.root.glob("*/queue.json"):
        recovered_app.state.jobs.process_one(marker)
    recovered=TestClient(recovered_app)
    assert recovered.get(f"{jobs}/{jid}",headers=researcher).json()["status"] == "READY"
    audio_metadata=recovered.get(f'{jobs}/{jid}',headers=researcher).json()
    assert audio_metadata['participant_count']==4 and audio_metadata['audio']['stream_bitrate_bps']==256000
    assert audio_metadata['audio']['container_bitrate_bps']>256000
    assert TestClient(create_app(settings)).get(f'{jobs}/{jid}',headers=researcher).json()==audio_metadata
    pre_asr_vad=recovered.post(f'{jobs}/{jid}/speech-analysis',headers=researcher,json={})
    assert pre_asr_vad.status_code==200,pre_asr_vad.text
    assert pre_asr_vad.json()['speech_interval_count']==0 and not pre_asr_vad.json()['segmentation']['applied_to_asr']
    assert recovered.post(f'{jobs}/{jid}/speech-analysis',headers=outsider,json={}).json()==pre_asr_vad.json()
    assert recovered.post(f'{jobs}/{jid}/speech-analysis',headers=admin,json={}).status_code==404
    assert TestClient(create_app(settings)).post(f'{jobs}/{jid}/speech-analysis',headers=researcher,json={}).json()==pre_asr_vad.json()
    assert recovered.get(f'{jobs}/{jid}',headers=researcher).json()==audio_metadata
    assert recovered.get(f'{jobs}/{jid}/runs',headers=researcher).json()['items']==[]
    assert recovered.get(f"{jobs}/{jid}/audio",headers=researcher).content == audio
    runs=f"{jobs}/{jid}/runs"
    run=recovered.post(runs,headers=researcher,json={"request_id":str(uuid4()),"scenario":"partial_failure"})
    assert run.status_code == 202
    rid=run.json()["id"]
    for marker in recovered_app.state.jobs.storage.root.glob("*/runs/*/queue.json"):
        recovered_app.state.transcription.process_one(marker)
    assert recovered.get(f"{runs}/{rid}",headers=researcher).json()["status"] == "PARTIAL"
    assert recovered.get(f"{runs}/{rid}/results/cloudflare",headers=researcher).json()["mode"] == "mock"
    comparison=recovered.post(f"{runs}/{rid}/comparison",headers=researcher,json={})
    assert comparison.status_code == 200 and len(comparison.json()["successful_providers"]) == 2
    assert all(s["status"] == "PARTIAL_AGREEMENT" for s in comparison.json()["segments"])
    assert recovered.post(f"{runs}/{rid}/comparison",headers=outsider,json={}).status_code == 200
    assert recovered.get(runs,headers=outsider).status_code == 200
    assert recovered.post(runs,headers=outsider,json={"request_id":str(uuid4()),"scenario":"success"}).status_code == 404
    assert recovered.get(jobs,headers=outsider).status_code == 200
    assert recovered.post(f"{jobs}/{jid}/cancel",headers=outsider).status_code == 404
    # 모의 결과도 동일한 SDK 수정본/이력 경로를 사용하고 합성 출처를 보존한다.
    mock_review=f'{runs}/{rid}/transcript'
    mock_original=recovered.get(mock_review,headers=researcher)
    assert mock_original.status_code==200,mock_original.text
    mock_segment=mock_original.json()['segments'][0]
    mock_payload={'request_id':str(uuid4()),'revision':mock_segment['revision'],'text':'합성 체험 수정본',
                  'speaker':'체험 화자','status':'REVIEWED'}
    assert recovered.patch(mock_review+'/segments/'+mock_segment['id'],headers=outsider,json=mock_payload).status_code==404
    mock_saved=recovered.patch(mock_review+'/segments/'+mock_segment['id'],headers=researcher,json=mock_payload)
    assert mock_saved.status_code==200,mock_saved.text
    mock_restarted=TestClient(create_app(settings))
    mock_loaded=mock_restarted.get(mock_review,headers=researcher).json()
    assert mock_loaded['mode']=='mock' and mock_loaded['segments'][0]==mock_saved.json()
    assert mock_loaded['segments'][0]['original_text']==mock_segment['text']
    assert mock_restarted.get(mock_review,headers=outsider).json()['writable'] is False
    assert len(mock_restarted.get(mock_review+'/history',headers=researcher).json()['items'])==1
    assert 'MOCK' in mock_restarted.get(mock_review+'/export?format=txt',headers=researcher).text
    assert mock_restarted.get(f'{runs}/{rid}',headers=researcher).json()['external_asr_calls']==0
    # Source-bound synthetic evaluation uses real Firestore transactions, no new ASR.
    evaluation_base=f'{runs}/{rid}/evaluation'
    evaluation_sources=mock_restarted.get(evaluation_base+'/sources',headers=researcher)
    assert evaluation_sources.status_code==200,evaluation_sources.text
    evaluation_capture=evaluation_sources.json()
    evaluation_input={'request_id':str(uuid4()),'source_fingerprint':evaluation_capture['source_fingerprint'],
        'label':'Emulator 합성 평가','reference_basis':'독립 합성 기준 · 연구 효과 근거 아님','reference_kind':'synthetic_example',
        'reference_checked':True,'reference_independent':False,'consent':'authorized_non_student_reference',
        'units':[{'id':'u1','text':'검증용 독립 합성 발화'}],'assessments':{}}
    evaluation_preview=mock_restarted.post(evaluation_base+'/preview',headers=researcher,json=evaluation_input)
    assert evaluation_preview.status_code==200,evaluation_preview.text
    assert evaluation_preview.json()['conditions']['google']['available'] is False
    assert evaluation_preview.json()['five_condition_design_complete'] is False
    assert mock_restarted.post(evaluation_base+'/reports',headers=outsider,json=evaluation_input).status_code==404
    evaluation_saved=mock_restarted.post(evaluation_base+'/reports',headers=researcher,json=evaluation_input)
    assert evaluation_saved.status_code==201,evaluation_saved.text
    evaluation_row=evaluation_saved.json();evaluation_url=evaluation_base+'/reports/'+evaluation_row['id']
    evaluation_restarted=TestClient(create_app(settings))
    assert evaluation_restarted.get(evaluation_url,headers=researcher).json()==evaluation_row
    assert evaluation_restarted.get(evaluation_url,headers=outsider).json()==evaluation_row
    assert evaluation_restarted.get(evaluation_url,headers=admin).status_code==404
    assert evaluation_restarted.post(evaluation_base+'/reports',headers=researcher,json=evaluation_input).json()==evaluation_row
    assert evaluation_restarted.get(evaluation_base+'/reports',headers=researcher).json()['items'][0]['id']==evaluation_row['id']
    assert evaluation_restarted.get(evaluation_url+'/export?format=csv',headers=outsider).status_code==200
    assert evaluation_restarted.get(mock_review,headers=researcher).json()==mock_loaded
    assert evaluation_restarted.get(f'{runs}/{rid}',headers=researcher).json()['external_asr_calls']==0
    # Six-stage reports preserve source versions and selected local reanalysis in SDK storage.
    pipeline_base=f'{runs}/{rid}/validation'
    pipeline_preview=mock_restarted.post(pipeline_base+'/preview',headers=researcher,json={})
    assert pipeline_preview.status_code==200,pipeline_preview.text
    pipeline_value=pipeline_preview.json()
    assert pipeline_value['result']['vad_reason']=='MOCK_TEXT_NOT_FROM_AUDIO'
    assert pipeline_value['result']['summary']['human_confirmed']==1
    pipeline_input={'request_id':str(uuid4()),'label':'Emulator 통합 검증',
        'source_fingerprint':pipeline_value['result']['source_fingerprint'],'expected_result_sha256':pipeline_value['result_sha256']}
    assert mock_restarted.post(pipeline_base+'/reports',headers=outsider,json=pipeline_input).status_code==404
    pipeline_saved=mock_restarted.post(pipeline_base+'/reports',headers=researcher,json=pipeline_input)
    assert pipeline_saved.status_code==201,pipeline_saved.text
    pipeline_row=pipeline_saved.json();pipeline_url=pipeline_base+'/reports/'+pipeline_row['id']
    pipeline_restarted=TestClient(create_app(settings))
    assert pipeline_restarted.get(pipeline_url,headers=outsider).json()==pipeline_row
    assert pipeline_restarted.get(pipeline_url,headers=admin).status_code==404
    assert pipeline_restarted.post(pipeline_base+'/reports',headers=researcher,json=pipeline_input).json()==pipeline_row
    assert pipeline_restarted.get(pipeline_base+'/reports',headers=researcher).json()['items'][0]['id']==pipeline_row['id']
    selected_check=pipeline_restarted.post(pipeline_base+'/preview',headers=researcher,json={'parent_report_id':pipeline_row['id'],'selected_units':['v1']})
    assert selected_check.status_code==200,selected_check.text
    assert selected_check.json()['result']['units'][0]['stages']['additional']['independent_evidence_added'] is False
    assert pipeline_restarted.get(pipeline_url+'/export?format=csv',headers=outsider).status_code==200
    assert pipeline_restarted.get(mock_review,headers=researcher).json()==mock_loaded
    linked_sources=pipeline_restarted.get(evaluation_base+'/sources',headers=researcher,params={'validation_report_id':pipeline_row['id']})
    assert linked_sources.status_code==200,linked_sources.text
    linked_input={**evaluation_input,'request_id':str(uuid4()),'validation_report_id':pipeline_row['id'],'source_fingerprint':linked_sources.json()['source_fingerprint']}
    linked_saved=pipeline_restarted.post(evaluation_base+'/reports',headers=researcher,json=linked_input)
    assert linked_saved.status_code==201,linked_saved.text
    linked_url=evaluation_base+'/reports/'+linked_saved.json()['id']
    assert TestClient(create_app(settings)).get(linked_url+'/validation-evidence',headers=outsider).json()==pipeline_row
    assert pipeline_restarted.get(linked_url+'/export?format=zip',headers=researcher).status_code==200
    assert pipeline_restarted.post(evaluation_base+'/reports',headers=researcher,json=linked_input).json()==linked_saved.json()
    # 전체 사용자 컬렉션을 훑지 않고 현재 공유 프로젝트 안의 작업/실행을 페이지로 읽는다.
    dashboard='/api/v1/dashboard/work'
    dashboard_rows=[]; dashboard_cursor=''
    for _ in range(10):
        response=mock_restarted.get(dashboard,headers=researcher,params={'limit':1,'cursor':dashboard_cursor})
        assert response.status_code==200,response.text
        data=response.json();dashboard_rows.extend(data['items']);dashboard_cursor=data['next_cursor']
        if not dashboard_cursor: break
    assert not dashboard_cursor and len(dashboard_rows)==2
    dashboard_run=next(row for row in dashboard_rows if row['kind']=='run')
    assert dashboard_run['review']=={'state':'NEEDS_REVIEW','total_segments':6,'reviewed_segments':1,'reason':None}
    assert dashboard_run['mode']=='mock' and dashboard_run['can_open_review']
    shared_dashboard=mock_restarted.get(dashboard,headers=outsider).json()
    assert len(shared_dashboard['items'])==2 and all(row['shared'] for row in shared_dashboard['items'])
    assert mock_restarted.get(dashboard,headers=admin).json()['items']==[]
    cursor=mock_restarted.get(dashboard,headers=researcher,params={'limit':1}).json()['next_cursor']
    assert mock_restarted.get(dashboard,headers=outsider,params={'cursor':cursor}).status_code==409
    assert TestClient(create_app(settings)).get(dashboard,headers=researcher,params={'cursor':cursor}).status_code==409
    assert mock_restarted.get(mock_review,headers=researcher).json()==mock_loaded
    # 실제 모드 경로를 가짜 HTTP 응답으로 완료하고 수정본/이력 트랜잭션을 SDK로 검증한다.
    from pydantic import SecretStr
    from app.providers.contracts import normalize
    settings.asr_mode="cloudflare"
    settings.cloudflare_account_id="a"*32
    settings.cloudflare_api_token=SecretStr("emulator-test-only")
    raw={"success":True,"result":{"text":"어, 3 kg이 아니야.","segments":[{"text":"어, 3 kg이 아니야.","start":0,"end":1}]}}
    recovered_app.state.transcription.live.call=lambda _: (raw, normalize("cloudflare","test",raw))
    vad_estimate=recovered.get(f'{jobs}/{jid}/cloudflare-estimate?segmentation_strategy=webrtc_boundary&vad_mode=1',headers=researcher)
    assert vad_estimate.status_code==200,vad_estimate.text
    frozen_plan=vad_estimate.json()['segmentation_plan']
    live_payload={"request_id":str(uuid4()),"consent":"cloudflare_authorized_non_student","segmentation_strategy":"webrtc_boundary","vad_mode":1,"plan_sha256":frozen_plan['sha256']}
    assert recovered.post(runs+'/cloudflare',headers=outsider,json=live_payload).status_code==404
    live=recovered.post(runs+"/cloudflare",headers=researcher,json=live_payload)
    assert live.status_code == 202
    live_id=live.json()["id"]
    assert live.json()['segmentation_plan']==frozen_plan
    assert TestClient(create_app(settings)).get(f'{runs}/{live_id}',headers=researcher).json()['segmentation_plan']==frozen_plan
    assert recovered.post(runs+'/cloudflare',headers=researcher,json=live_payload).json()['id']==live_id
    assert recovered.post(runs+'/cloudflare',headers=researcher,json={**live_payload,'vad_mode':2}).status_code==409
    for marker in recovered_app.state.jobs.storage.root.glob("*/runs/*/queue.json"):
        recovered_app.state.transcription.process_one(marker)
    review=f"{runs}/{live_id}/transcript"
    source=recovered.get(review,headers=researcher).json()
    segment=source["segments"][0]
    payload={"request_id":str(uuid4()),"revision":1,"text":"  어, 3 kg이 아니야.  ","speaker":"화자 A","status":"REVIEWED","timing":{"start_ms":100,"end_ms":900}}
    saved=recovered.patch(f"{review}/segments/{segment['id']}",headers=researcher,json=payload)
    assert saved.status_code == 200 and saved.json()["revision"] == 2
    assert saved.json()["start_ms"] == 100 and saved.json()["original_start_ms"] == 0
    assert saved.json()["timestamp_source"] == "researcher"
    assert recovered.patch(f"{review}/segments/{segment['id']}",headers=researcher,json=payload).json() == saved.json()
    review_restarted=TestClient(create_app(settings))
    assert review_restarted.get(review,headers=researcher).json()["segments"][0] == saved.json()
    assert len(review_restarted.get(review+"/history",headers=researcher).json()["items"]) == 1
    exported=review_restarted.get(review+"/export?format=json",headers=researcher).json()
    assert exported["segments"][0]["text"] == payload["text"] and exported["segments"][0]["original_text"] == segment["text"]
    assert exported["source"]["result_sha256"] == source["source"]["result_sha256"]
    assert review_restarted.get(review,headers=outsider).json()["writable"] is False
    assert review_restarted.patch(f"{review}/segments/{segment['id']}",headers=outsider,json=payload).status_code == 404
    # 구성 변경과 관련 발화·이력을 하나의 실제 SDK 트랜잭션으로 저장한다.
    split_payload={"request_id":str(uuid4()),"structure_revision":0,"segment_id":segment["id"],"revision":2,"text_offset":4,"split_ms":500}
    assert review_restarted.post(review+"/split",headers=outsider,json=split_payload).status_code == 404
    divided=review_restarted.post(review+"/split",headers=researcher,json=split_payload)
    assert divided.status_code == 200, divided.text
    parts=divided.json()["transcript"]["segments"]
    assert len(parts)==2 and parts[0]["text"]+parts[1]["text"]==payload["text"]
    assert all(s["status"]=="NEEDS_REVIEW" and s["original_start_ms"]==0 for s in parts)
    assert review_restarted.post(review+"/split",headers=researcher,json=split_payload).json()==divided.json()
    assert review_restarted.patch(f"{review}/segments/{segment['id']}",headers=researcher,json=payload).status_code==409
    merge_payload={"request_id":str(uuid4()),"structure_revision":1,"left_id":parts[0]["id"],"right_id":parts[1]["id"],"left_revision":1,"right_revision":1,"separator":"","speaker":"화자 A"}
    merged=review_restarted.post(review+"/merge",headers=researcher,json=merge_payload)
    assert merged.status_code==200, merged.text
    final=merged.json()["transcript"]
    assert final["segments"][0]["text"]==payload["text"] and final["structure_revision"]==2
    newest=TestClient(create_app(settings))
    assert newest.get(review,headers=researcher).json()==final
    history=newest.get(review+"/export?format=json",headers=researcher).json()
    assert len(history["edits"])==3 and {e.get("operation") for e in history["edits"]}=={None,"SPLIT","MERGE"}
    # 0.14의 스택 없는 기존 구성도 조회만으로 쓰지 않고 되돌린다.
    metadata_ref=newest.app.state.review.repo.structure_ref({"project_id":pid,"job_id":jid,"id":live_id})
    metadata=metadata_ref.get().to_dict();metadata.pop("undo_stack");metadata.pop("forward_operations");metadata_ref.set(metadata)
    undoable=newest.get(review,headers=researcher).json()
    assert undoable["structure_undo"]["can_undo"] and "undo_stack" not in metadata_ref.get().to_dict()
    undo_merge={"request_id":str(uuid4()),"structure_revision":2,"target_event_id":undoable["structure_undo"]["event_id"]}
    assert newest.post(review+"/undo",headers=outsider,json=undo_merge).status_code==404
    once=newest.post(review+"/undo",headers=researcher,json=undo_merge)
    assert once.status_code==200,once.text
    assert len(once.json()["transcript"]["segments"])==2
    assert newest.post(review+"/undo",headers=researcher,json=undo_merge).json()==once.json()
    undo_split={"request_id":str(uuid4()),"structure_revision":3,"target_event_id":once.json()["transcript"]["structure_undo"]["event_id"]}
    twice=newest.post(review+"/undo",headers=researcher,json=undo_split)
    assert twice.status_code==200,twice.text
    restored=twice.json()["transcript"]
    assert restored["structure_revision"]==4 and restored["structure_undo"] is None
    assert restored["segments"][0]["id"]==segment["id"] and restored["segments"][0]["revision"]==4
    assert restored["segments"][0]["status"]=="REVIEWED" and restored["segments"][0]["reviewed_by"]==uid
    assert TestClient(create_app(settings)).get(review,headers=researcher).json()==restored
    assert len(newest.get(review+"/export?format=json",headers=researcher).json()["edits"])==5
    # 0.15 UNDO tail: reconstruct redo without a migration write, then replay through SDK transactions.
    metadata=metadata_ref.get().to_dict();metadata.pop("redo_stack");metadata_ref.set(metadata)
    restored=newest.get(review,headers=researcher).json()
    assert restored["structure_redo"]["can_redo"] and "redo_stack" not in metadata_ref.get().to_dict()
    for expected_operation in ["SPLIT","MERGE"]:
        assert restored["structure_redo"]["operation"]==expected_operation
        redo_payload={"request_id":str(uuid4()),"structure_revision":restored["structure_revision"],"target_event_id":restored["structure_redo"]["event_id"]}
        assert newest.post(review+"/redo",headers=outsider,json=redo_payload).status_code==404
        replayed=newest.post(review+"/redo",headers=researcher,json=redo_payload)
        assert replayed.status_code==200,replayed.text
        assert newest.post(review+"/redo",headers=researcher,json=redo_payload).json()==replayed.json()
        restored=replayed.json()["transcript"]
    assert restored["structure_revision"]==6 and restored["structure_redo"] is None
    assert restored["segments"][0]["id"]==final["segments"][0]["id"]
    assert restored["segments"][0]["text"]==final["segments"][0]["text"]
    assert TestClient(create_app(settings)).get(review,headers=researcher).json()==restored
    for _ in range(2):
        request={"request_id":str(uuid4()),"structure_revision":restored["structure_revision"],"target_event_id":restored["structure_undo"]["event_id"]}
        result=newest.post(review+"/undo",headers=researcher,json=request)
        assert result.status_code==200,result.text
        restored=result.json()["transcript"]
    assert restored["structure_revision"]==8 and restored["segments"][0]["status"]=="REVIEWED"
    assert len(newest.get(review+"/export?format=json",headers=researcher).json()["edits"])==9
    merged_segment=restored["segments"][0]
    revised={"request_id":str(uuid4()),"revision":merged_segment["revision"],"text":merged_segment["text"],"speaker":"화자 A","status":"NEEDS_REVIEW","timing":{"start_ms":200,"end_ms":800}}
    update=newest.patch(f"{review}/segments/{merged_segment['id']}",headers=researcher,json=revised)
    assert update.status_code==200 and update.json()["original_start_ms"]==0
    assert update.json()["source_segment_ids"]==[segment["id"]]
    # Local audio analysis must keep Firestore state/audit unchanged, including shared read-only access.
    before_coverage=newest.get(review,headers=researcher).json()
    history_before=newest.get(review+"/history",headers=researcher).json()
    coverage=newest.post(review+"/coverage",headers=researcher,json={})
    vad_coverage=newest.post(review+'/coverage',headers=researcher,json={'method':'webrtc_vad','vad_mode':1})
    assert vad_coverage.status_code==200,vad_coverage.text
    assert vad_coverage.json()['method']=='webrtc_vad' and vad_coverage.json()['engine']['version']=='2.0.14.post1'
    assert vad_coverage.json()['source_sha256']==source['source']['source_sha256']
    assert before_coverage['audio']['participant_count']==4
    assert coverage.status_code==200,coverage.text
    assert coverage.json()["method"]=="rms_sound_intervals" and coverage.json()["candidate_count"]==0
    assert coverage.json()["source_sha256"]==source["source"]["source_sha256"]
    assert newest.post(review+"/coverage",headers=outsider,json={}).json()==coverage.json()
    assert newest.get(review,headers=researcher).json()==before_coverage
    assert newest.get(review+"/history",headers=researcher).json()==history_before
    addition={"request_id":str(uuid4()),"structure_revision":before_coverage["structure_revision"],
              "segment_revisions":{s["id"]:s["revision"] for s in before_coverage["segments"]},
              "text":"  직접 추가 검증  ","speaker":"수동 화자","start_ms":850,"end_ms":990}
    assert newest.post(review+"/insert",headers=outsider,json=addition).status_code==404
    inserted=newest.post(review+"/insert",headers=researcher,json=addition)
    assert inserted.status_code==200,inserted.text
    inserted=inserted.json()
    assert newest.post(review+"/insert",headers=researcher,json=addition).json()==inserted
    manual=next(s for s in inserted["transcript"]["segments"] if s.get("manually_added"))
    assert manual["source_segment_ids"]==[] and manual["original_text"]=="" and manual["status"]=="NEEDS_REVIEW"
    assert TestClient(create_app(settings)).get(review,headers=researcher).json()==inserted["transcript"]
    remove={"request_id":str(uuid4()),"structure_revision":inserted["transcript"]["structure_revision"],"target_event_id":inserted["operation_id"]}
    removed=newest.post(review+"/undo",headers=researcher,json=remove)
    assert removed.status_code==200,removed.text
    assert removed.json()["transcript"]["segments"]==before_coverage["segments"]
    replay={"request_id":str(uuid4()),"structure_revision":removed.json()["transcript"]["structure_revision"],"target_event_id":removed.json()["operation_id"]}
    reapplied=newest.post(review+"/redo",headers=researcher,json=replay)
    assert reapplied.status_code==200,reapplied.text
    assert next(s for s in reapplied.json()["transcript"]["segments"] if s["id"]==manual["id"])["revision"]==3
    # Recoverable explicit delete also works after prior edits and INSERT replay.
    current=reapplied.json()["transcript"]
    delete_payload={"request_id":str(uuid4()),"structure_revision":current["structure_revision"],"segment_id":manual["id"],"revision":3}
    assert newest.post(review+"/delete",headers=outsider,json=delete_payload).status_code==404
    deletion=newest.post(review+"/delete",headers=researcher,json=delete_payload)
    assert deletion.status_code==200,deletion.text
    assert deletion.json()["transcript"]["segments"]==before_coverage["segments"]
    assert newest.post(review+"/delete",headers=researcher,json=delete_payload).json()==deletion.json()
    assert TestClient(create_app(settings)).get(review,headers=researcher).json()==deletion.json()["transcript"]
    current=deletion.json()["transcript"]
    for direction, expected_revision in [("undo",5),("redo",6),("undo",7)]:
        event=current["structure_"+direction]["event_id"]
        request={"request_id":str(uuid4()),"structure_revision":current["structure_revision"],"target_event_id":event}
        replayed=newest.post(review+"/"+direction,headers=researcher,json=request)
        assert replayed.status_code==200,replayed.text
        assert newest.post(review+"/"+direction,headers=researcher,json=request).json()==replayed.json()
        current=replayed.json()["transcript"]
        records=newest.app.state.review.repo.segments({"project_id":pid,"job_id":jid,"id":live_id})
        assert records[manual["id"]]["revision"]==expected_revision
        assert records[manual["id"]]["active"]==(direction=="undo")
    restored_manual=next(s for s in current["segments"] if s["id"]==manual["id"])
    assert restored_manual["text"]==manual["text"] and restored_manual["manually_added"]
    assert TestClient(create_app(settings)).get(review,headers=researcher).json()==current
    # Explicit deleted-list restore, shared read-only access, SDK restart, and replay.
    delete_payload={"request_id":str(uuid4()),"structure_revision":current["structure_revision"],"segment_id":manual["id"],"revision":7}
    deletion=newest.post(review+"/delete",headers=researcher,json=delete_payload)
    assert deletion.status_code==200,deletion.text
    deleted_list=newest.get(review+"/deleted",headers=researcher).json()
    assert len(deleted_list["items"])==1 and deleted_list["items"][0]["segment"]["revision"]==8
    assert newest.get(review+"/deleted",headers=outsider).json()==deleted_list
    chosen=deleted_list["items"][0]
    restore_payload={"request_id":str(uuid4()),"structure_revision":deleted_list["structure_revision"],"segment_revisions":deleted_list["segment_revisions"],
                     "segment_id":manual["id"],"revision":8,"deletion_event_id":chosen["deletion_event_id"]}
    assert newest.post(review+"/restore",headers=outsider,json=restore_payload).status_code==404
    selected=newest.post(review+"/restore",headers=researcher,json=restore_payload)
    assert selected.status_code==200,selected.text
    assert newest.post(review+"/restore",headers=researcher,json=restore_payload).json()==selected.json()
    current=selected.json()["transcript"]
    assert next(s for s in current["segments"] if s["id"]==manual["id"])["revision"]==9
    assert newest.get(review+"/deleted",headers=researcher).json()["items"]==[]
    assert TestClient(create_app(settings)).get(review,headers=researcher).json()==current
    for direction in ["undo","redo"]:
        request={"request_id":str(uuid4()),"structure_revision":current["structure_revision"],"target_event_id":current["structure_"+direction]["event_id"]}
        replayed=newest.post(review+"/"+direction,headers=researcher,json=request)
        assert replayed.status_code==200,replayed.text
        current=replayed.json()["transcript"]
        assert len(newest.get(review+"/deleted",headers=researcher).json()["items"])==(1 if direction=="undo" else 0)
    # Batch restore two distinct deleted intervals in one SDK transaction and one audit event.
    extra={"request_id":str(uuid4()),"structure_revision":current["structure_revision"],"segment_revisions":{s["id"]:s["revision"] for s in current["segments"]},
           "text":"두 번째 묶음 검증","speaker":"수동 화자","start_ms":50,"end_ms":150}
    inserted_extra=newest.post(review+"/insert",headers=researcher,json=extra)
    assert inserted_extra.status_code==200,inserted_extra.text
    current=inserted_extra.json()["transcript"]
    ids=[s["id"] for s in current["segments"] if s.get("manually_added")]
    for segment_id in ids:
        segment=next(s for s in current["segments"] if s["id"]==segment_id)
        delete_request={"request_id":str(uuid4()),"structure_revision":current["structure_revision"],"segment_id":segment_id,"revision":segment["revision"]}
        deleted_response=newest.post(review+"/delete",headers=researcher,json=delete_request)
        assert deleted_response.status_code==200,deleted_response.text
        current=deleted_response.json()["transcript"]
    data=newest.get(review+"/deleted",headers=researcher).json()
    assert len(data["items"])==2
    batch_payload={"request_id":str(uuid4()),"structure_revision":data["structure_revision"],"segment_revisions":data["segment_revisions"],"items":[
        {"segment_id":i["segment"]["id"],"revision":i["segment"]["revision"],"deletion_event_id":i["deletion_event_id"]} for i in data["items"]]}
    assert newest.post(review+"/restore-batch",headers=outsider,json=batch_payload).status_code==404
    batch_response=newest.post(review+"/restore-batch",headers=researcher,json=batch_payload)
    assert batch_response.status_code==200,batch_response.text
    assert newest.post(review+"/restore-batch",headers=researcher,json=batch_payload).json()==batch_response.json()
    current=batch_response.json()["transcript"]
    assert len(current["segments"])==3 and newest.get(review+"/deleted",headers=researcher).json()["items"]==[]
    assert TestClient(create_app(settings)).get(review,headers=researcher).json()==current
    for direction in ["undo","redo"]:
        request={"request_id":str(uuid4()),"structure_revision":current["structure_revision"],"target_event_id":current["structure_"+direction]["event_id"]}
        replayed=newest.post(review+"/"+direction,headers=researcher,json=request)
        assert replayed.status_code==200,replayed.text
        current=replayed.json()["transcript"]
        assert len(newest.get(review+"/deleted",headers=researcher).json()["items"])==(2 if direction=="undo" else 0)
    # Local Kiwi uses a coherent SDK snapshot and adds no review writes or audit events.
    for index, segment in enumerate(current["segments"]):
        payload={"request_id":str(uuid4()),"revision":segment["revision"],
                 "text":["질량 질량 에너지","질량 속도",segment["text"]][index],
                 "speaker":["화자 A","화자 B",segment["speaker"]][index],
                 "status":"REVIEWED" if index<2 else "NEEDS_REVIEW"}
        saved_term=newest.patch(review+"/segments/"+segment["id"],headers=researcher,json=payload)
        assert saved_term.status_code==200,saved_term.text
    before_terms=newest.get(review,headers=researcher).json()
    assert before_terms["review_metrics"]["segment_count"]==3
    assert before_terms["review_metrics"]["statuses"]["REVIEWED"]==2
    assert newest.get(review+"/export?format=json",headers=researcher).json()["review_metrics"]==before_terms["review_metrics"]
    before_term_history=newest.get(review+"/history",headers=researcher).json()
    term_response=newest.post(review+"/term-statistics",headers=researcher,json={})
    assert term_response.status_code==200,term_response.text
    term_result=term_response.json()
    assert term_result["counts"]["analyzed"]==2 and term_result["included_tokens"]==5
    assert term_result["terms"][0]["term"]=="질량" and term_result["terms"][0]["count"]==3
    assert term_result["speakers"][0]["terms"][0]["per_1000"]==666.667
    assert len(term_result["evidence"])==len(term_result["similarity"]["documents"])==2
    assert term_result["cooccurrence"]["pairs"] and term_result["topic_model"]["status"]=="disabled"
    research_response=newest.post(review+"/term-statistics",headers=researcher,json={"topic_count":2})
    assert research_response.status_code==200,research_response.text
    research_result=research_response.json()
    assert research_result["topic_model"]["status"]=="ready"
    assert all(abs(sum(d["weights"])-1)<1e-6 for d in research_result["topic_model"]["documents"])
    assert newest.post(review+"/term-statistics",headers=outsider,json={"topic_count":2}).json()==research_result
    assert term_result["tfidf"]["document_unit"]=="utterance" and term_result["tfidf"]["document_count"]==2
    assert next(t for t in term_result["tfidf"]["terms"] if t["term"]=="질량")["idf"]==1
    assert all(t["document_frequency"]==1 for t in term_result["tfidf"]["terms"] if t["term"]!="질량")
    speaker_terms=newest.post(review+"/term-statistics",headers=researcher,json={"tfidf_unit":"speaker"}).json()
    assert speaker_terms["tfidf"]["document_count"]==2 and speaker_terms["tfidf"]["document_unit"]=="speaker"
    assert newest.post(review+"/term-statistics",headers=outsider,json={"tfidf_unit":"speaker"}).json()==speaker_terms
    assert newest.post(review+"/term-statistics",headers=outsider,json={}).json()==term_result
    assert TestClient(create_app(settings)).post(review+"/term-statistics",headers=researcher,json={}).json()==term_result
    assert newest.get(review,headers=researcher).json()==before_terms
    assert newest.get(review+"/history",headers=researcher).json()==before_term_history
    # Global reference material is admin-managed; matching keeps transcript access checks.
    import json
    base="/api/v1/admin/science-terms"
    catalog_source={"title":"SDK 합성 용어 자료","version":"test-1","url":"https://example.invalid/sdk","usagePermission":"테스트 전용, 공식 자료 아님","rightsConfirmed":True}
    file={"file_name":"sdk-synthetic.json","file_text":json.dumps({"terms":[{"term":"질량"}]},ensure_ascii=False),"source":catalog_source}
    assert newest.get("/api/v1/science-terms",headers=researcher).json()["revision"]==0
    assert newest.post(base+"/preview",headers=researcher,json=file).status_code==403
    preview=newest.post(base+"/preview",headers=admin,json=file)
    assert preview.status_code==200,preview.text
    assert not newest.app.state.repo.db.collection("reference_catalogs").document("science").get().exists
    body={**file,"request_id":str(uuid4()),**{k:preview.json()[k] for k in ("expected_revision","preview_sha256","preview_token")}}
    receipt=newest.post(base+"/import",headers=admin,json=body)
    assert receipt.status_code==200,receipt.text
    assert receipt.json()["revision"]==1
    catalog_restarted=TestClient(create_app(settings))
    assert catalog_restarted.post(base+"/import",headers=admin,json=body).json()==receipt.json()
    current_catalog=catalog_restarted.get("/api/v1/science-terms",headers=researcher).json()
    assert current_catalog["source"]==catalog_source and current_catalog["term_count"]==1
    assert catalog_restarted.get(base+"/history",headers=admin).json()["items"][0]["content_sha256"]==current_catalog["content_sha256"]
    assert catalog_restarted.get(base+"/export?format=json",headers=admin).json()==current_catalog
    matched=catalog_restarted.post(review+"/science-terms",headers=researcher,json={})
    assert matched.status_code==200,matched.text
    assert matched.json()["matched_terms"][0]["saved_occurrences"]==3
    assert catalog_restarted.post(review+"/science-terms",headers=outsider,json={}).json()==matched.json()
    assert catalog_restarted.post(review+"/science-terms",headers=admin,json={}).status_code==404
    restoring={"request_id":str(uuid4()),"expected_revision":1,"version_id":receipt.json()["version_id"]}
    restored=catalog_restarted.post(base+"/restore",headers=admin,json=restoring)
    assert restored.status_code==200,restored.text
    assert restored.json()["revision"]==2
    assert TestClient(create_app(settings)).post(base+"/restore",headers=admin,json=restoring).json()==restored.json()
    assert newest.post(base+"/import",headers=admin,json=body).json()==receipt.json()
    assert newest.get("/api/v1/science-terms",headers=researcher).json()["revision"]==2
    assert newest.get(review,headers=researcher).json()==before_terms
    assert newest.get(review+"/history",headers=researcher).json()==before_term_history
    # Boundary decisions exercise actual SDK transactions using synthetic 31s audio and fake ASR only.
    output=io.BytesIO()
    with wave.open(output,"wb") as sound:
        sound.setnchannels(1);sound.setsampwidth(2);sound.setframerate(16000);sound.writeframes(b"\0\0"*16000*31)
    duplicate_audio=output.getvalue()
    duplicate_job=newest.post(jobs,headers=researcher,json={"request_id":str(uuid4()),"file_name":"sdk-boundary-synthetic.wav","size_bytes":len(duplicate_audio),"sha256":hashlib.sha256(duplicate_audio).hexdigest(),"consent":"authorized_non_student"})
    assert duplicate_job.status_code==201,duplicate_job.text
    duplicate_jid=duplicate_job.json()['id'];duplicate_base=f'{jobs}/{duplicate_jid}'
    assert newest.put(duplicate_base+'/audio?offset=0',headers={**researcher,"Content-Type":"application/octet-stream"},content=duplicate_audio).status_code==200
    assert newest.post(duplicate_base+'/complete',headers=researcher).status_code==202
    for marker in newest.app.state.jobs.storage.root.glob('*/queue.json'):newest.app.state.jobs.process_one(marker)
    assert newest.post(duplicate_base+'/speech-analysis',headers=researcher,json={}).status_code==200
    duplicate_plan=newest.get(duplicate_base+'/cloudflare-estimate?segmentation_strategy=webrtc_boundary',headers=researcher).json()['segmentation_plan']
    dispatched=[]
    def duplicate_caller(audio):
        index=len(dispatched);dispatched.append(1);piece=duplicate_plan['chunks'][index]
        text='앞 설명 3 kg이 아니야' if index==0 else '3 kg이 아니야 뒤 설명'
        raw={'success':True,'result':{'text':text,'segments':[{'text':text,'start':(piece['end_ms']-200)/1000 if index==0 else 0,'end':piece['end_ms']/1000 if index==0 else 0.2}]}}
        return raw,normalize('cloudflare','sdk-fake-only',raw)
    newest.app.state.transcription.live.call=duplicate_caller
    duplicate_run=newest.post(duplicate_base+'/runs/cloudflare',headers=researcher,json={'request_id':str(uuid4()),'consent':'cloudflare_authorized_non_student','segmentation_strategy':'webrtc_boundary','vad_mode':1,'plan_sha256':duplicate_plan['sha256']})
    assert duplicate_run.status_code==202,duplicate_run.text
    duplicate_rid=duplicate_run.json()['id']
    for marker in newest.app.state.jobs.storage.root.glob('*/runs/*/queue.json'):newest.app.state.transcription.process_one(marker)
    duplicate_review=duplicate_base+'/runs/'+duplicate_rid+'/transcript'
    duplicate_snapshot=newest.get(duplicate_review,headers=researcher).json()
    duplicate_listing=newest.get(duplicate_review+'/duplicates',headers=researcher).json();candidate=duplicate_listing['items'][0]
    assert len(duplicate_listing['items'])==1 and not duplicate_listing['automatically_removed']
    assert newest.get(duplicate_review+'/duplicates',headers=outsider).status_code==200
    assert newest.get(duplicate_review+'/duplicates',headers=admin).status_code==404
    decision={'request_id':str(uuid4()),'structure_revision':0,'result_sha256':duplicate_listing['result_sha256'],'candidate_id':candidate['candidate_id'],'remove_from':'right','left_revision':1,'right_revision':1}
    assert newest.post(duplicate_review+'/duplicates/resolve',headers=outsider,json=decision).status_code==404
    decision_saved=newest.post(duplicate_review+'/duplicates/resolve',headers=researcher,json=decision)
    assert decision_saved.status_code==200,decision_saved.text
    duplicate_restarted=TestClient(create_app(settings))
    assert duplicate_restarted.post(duplicate_review+'/duplicates/resolve',headers=researcher,json=decision).json()==decision_saved.json()
    stale={**decision,'request_id':str(uuid4())}
    assert duplicate_restarted.post(duplicate_review+'/duplicates/resolve',headers=researcher,json=stale).status_code==409
    after=duplicate_restarted.get(duplicate_review,headers=researcher).json()
    assert after['segments'][-1]['text']==' 뒤 설명' and after['structure_undo']['operation']=='DEDUPLICATE'
    listing=duplicate_restarted.get(duplicate_review+'/duplicates',headers=researcher).json();excluded=listing['excluded'][0]
    restore_duplicate={'request_id':str(uuid4()),'structure_revision':listing['structure_revision'],'segment_revisions':listing['segment_revisions'],'result_sha256':listing['result_sha256'],'segment_id':excluded['segment']['id'],'revision':excluded['segment']['revision'],'exclusion_event_id':excluded['exclusion_event_id']}
    restored_duplicate=duplicate_restarted.post(duplicate_review+'/duplicates/restore',headers=researcher,json=restore_duplicate)
    assert restored_duplicate.status_code==200,restored_duplicate.text
    restored_state=restored_duplicate.json()['transcript']
    assert [s['text'] for s in restored_state['segments']]==[s['text'] for s in duplicate_snapshot['segments']]
    undo_duplicate=duplicate_restarted.post(duplicate_review+'/undo',headers=researcher,json={'request_id':str(uuid4()),'structure_revision':restored_state['structure_revision'],'target_event_id':restored_state['structure_undo']['event_id']})
    assert undo_duplicate.status_code==200,undo_duplicate.text
    undone_state=undo_duplicate.json()['transcript']
    redo_duplicate=duplicate_restarted.post(duplicate_review+'/redo',headers=researcher,json={'request_id':str(uuid4()),'structure_revision':undone_state['structure_revision'],'target_event_id':undone_state['structure_redo']['event_id']})
    assert redo_duplicate.status_code==200,redo_duplicate.text
    assert newest.get(duplicate_base+'/audio',headers=researcher).content==duplicate_audio and len(dispatched)==2
    exported_duplicate=duplicate_restarted.get(duplicate_review+'/export?format=json',headers=researcher).json()
    assert any(e.get('duplicate_evidence',{}).get('matched_text')=='3 kg이 아니야' for e in exported_duplicate['edits'])
    # Immutable review/history snapshot uses real SDK transactions; only synthetic data.
    snapshot_path=duplicate_review.removesuffix('/transcript')+'/snapshots'
    for segment in duplicate_restarted.get(duplicate_review,headers=researcher).json()['segments']:
        reviewed=duplicate_restarted.patch(duplicate_review+'/segments/'+segment['id'],headers=researcher,json={
            'request_id':str(uuid4()),'revision':segment['revision'],'text':segment['text'],'speaker':segment['speaker'],'status':'REVIEWED'})
        assert reviewed.status_code==200,reviewed.text
    snapshot_source=duplicate_restarted.get(duplicate_review,headers=researcher).json()
    snapshot_body={'request_id':str(uuid4()),'label':'SDK 합성 확정본','result_sha256':snapshot_source['source']['result_sha256'],
                   'structure_revision':snapshot_source['structure_revision'],'segment_revisions':{s['id']:s['revision'] for s in snapshot_source['segments']}}
    archived=duplicate_restarted.post(snapshot_path,headers=researcher,json=snapshot_body)
    assert archived.status_code==201,archived.text
    snapshot_row=archived.json();snapshot_base=snapshot_path+'/'+snapshot_row['id']
    snapshot_restarted=TestClient(create_app(settings))
    assert snapshot_restarted.post(snapshot_path,headers=researcher,json=snapshot_body).json()==snapshot_row
    frozen=snapshot_restarted.get(snapshot_base,headers=researcher).json()
    assert not frozen['transcript']['writable'] and frozen['transcript']['segments']==snapshot_source['segments']
    assert snapshot_restarted.get(snapshot_base,headers=outsider).json()==frozen
    assert snapshot_restarted.post(snapshot_path,headers=outsider,json=snapshot_body).status_code==404
    assert snapshot_restarted.get(snapshot_base,headers=admin).status_code==404
    assert snapshot_restarted.get(snapshot_base+'/history',headers=researcher).json()['total']==snapshot_row['history_count']
    snapshot_raw=snapshot_restarted.app.state.transcription.folder(duplicate_jid,duplicate_rid)/'cloudflare.json'
    snapshot_offline=snapshot_raw.with_suffix('.offline');snapshot_raw.rename(snapshot_offline)
    try:
        assert snapshot_restarted.get(snapshot_base,headers=researcher).json()==frozen
        assert snapshot_restarted.get(snapshot_base+'/export?format=zip',headers=outsider).status_code==200
    finally:snapshot_offline.rename(snapshot_raw)
    assert snapshot_restarted.get(duplicate_review,headers=researcher).json()==snapshot_source
    # Manual study timing: confirmed intervals, no changes to source/review text.
    timing_path=duplicate_review.removesuffix('/transcript')+'/study-sessions';timing_clock=[1800000000.0]
    snapshot_restarted.app.state.study.clock=lambda:timing_clock[0]
    assert snapshot_restarted.get(timing_path,headers=researcher).json()['items']==[]
    timing_body={'request_id':str(uuid4()),'condition':'assisted_review'}
    measured=snapshot_restarted.post(timing_path,headers=researcher,json=timing_body)
    assert measured.status_code==201,measured.text
    timing_row=measured.json();timing_sid=timing_row['id']
    assert snapshot_restarted.post(timing_path,headers=researcher,json=timing_body).json()==timing_row
    assert snapshot_restarted.post(timing_path,headers=outsider,json=timing_body).status_code==404
    assert snapshot_restarted.get(timing_path,headers=admin).status_code==404
    assert snapshot_restarted.get(timing_path,headers=outsider).json()['can_manage'] is False
    for action,advance in [('heartbeat',30),('pause',15),('resume',300),('finish',20)]:
        timing_clock[0]+=advance
        changed_timing=snapshot_restarted.post(timing_path+'/'+timing_sid,headers=researcher,json={'request_id':str(uuid4()),'expected_revision':timing_row['revision'],'action':action})
        assert changed_timing.status_code==200,changed_timing.text
        timing_row=changed_timing.json()
    assert timing_row['active_ms']==65000 and timing_row['state']=='COMPLETED'
    timing_restarted=TestClient(create_app(settings));timing_restarted.app.state.study.clock=lambda:timing_clock[0]
    assert timing_restarted.get(timing_path,headers=researcher).json()['items'][0]==timing_row
    timing_history=timing_restarted.get(timing_path+'/'+timing_sid+'/history',headers=outsider).json()['items']
    assert [e['after_revision'] for e in timing_history]==[1,2,3,4,5]
    assert sum(e['credited_ms'] for e in timing_history)==65000
    assert snapshot_restarted.get(duplicate_review,headers=researcher).json()==snapshot_source
    assert snapshot_restarted.get(snapshot_base,headers=researcher).json()==frozen
    # Operations expose only bounded metadata, with SDK policy audit/replay and no transcript bypass.
    from datetime import datetime, timezone
    op='/api/v1/admin/operations'
    month=datetime.now(timezone.utc).date().isoformat()[:7]
    assert newest.get(op+'?month='+month,headers=researcher).status_code==403
    current_policy=newest.get(op+'/policy',headers=admin).json()
    assert current_policy['revision']==0 and current_policy['actual_monthly_charge_krw'] is None
    assert not newest.app.state.repo.db.collection('operational_settings').document('usage').get().exists
    for kind in ('jobs','runs'):
        collected=[]; cursor=''
        while True:
            page=newest.get(op+'/pages',headers=admin,params={'kind':kind,'cursor':cursor,'limit':1})
            assert page.status_code==200,page.text
            assert 'file_name' not in page.text and 'source_sha256' not in page.text and 'result_sha256' not in page.text
            collected.extend(page.json()['items']); cursor=page.json()['next_cursor']
            if not cursor: break
        assert any(row['job_id']==jid for row in collected)
    change={'request_id':str(uuid4()),'expected_revision':0,'policy':{**current_policy['policy'],'daily_calls':200,'monthly_budget_krw':400,'cloudflare_paused':True},'reason':'SDK 합성 한도 검증'}
    saved_policy=newest.put(op+'/policy',headers=admin,json=change)
    assert saved_policy.status_code==200,saved_policy.text
    policy_restarted=TestClient(create_app(settings))
    assert policy_restarted.put(op+'/policy',headers=admin,json=change).json()==saved_policy.json()
    assert policy_restarted.get(op+'/policy/history',headers=admin).json()['items'][0]['reason']==change['reason']
    assert policy_restarted.get('/api/v1/system',headers=researcher).json()['monthly_budget_krw']==400
    assert policy_restarted.put(op+'/policy',headers=admin,json={**change,'request_id':str(uuid4())}).status_code==409
    forecast=policy_restarted.get(f'{jobs}/{jid}/cloudflare-estimate',headers=researcher)
    assert forecast.status_code==200 and forecast.json()['reason']=='LOCAL_CALLS_PAUSED'
    assert forecast.json()['estimated_net_charge_krw'] is None
    assert policy_restarted.post(f'{runs}/cloudflare',headers=researcher,json={'request_id':str(uuid4()),'consent':'cloudflare_authorized_non_student'}).status_code==429
    assert newest.get(review,headers=researcher).json()==before_terms
    assert newest.get(review+'/history',headers=researcher).json()==before_term_history
    # Lifecycle policy/request metadata uses SDK transactions; research artifacts remain unchanged.
    retention_client=TestClient(create_app(settings)); retention_job=f'{jobs}/{jid}'
    policy_path='/api/v1/retention-policy'; admin_policy='/api/v1/admin/retention-policy'
    assert retention_client.get(policy_path,headers=researcher).json()['revision']==0
    assert not retention_client.app.state.repo.db.document('operational_settings/retention').get().exists
    retention_preview=retention_client.post(retention_job+'/retention/preview',headers=researcher,json={'categories':['original_audio','edit_history']})
    assert retention_preview.status_code==200,retention_preview.text
    assert retention_preview.json()['complete'] and not retention_preview.json()['execution_available']
    assert retention_preview.json()['artifacts']['edit_history']['metadata_records']>0
    for header in (outsider,admin):assert retention_client.get(retention_job+'/retention',headers=header).status_code==404
    retention_policy={'request_id':str(uuid4()),'expected_revision':0,'reason':'SDK 합성 보존 설정','policy':{'days':{'original_audio':30,'edit_history':90},'authority':'TEST-ONLY, 실제 연구 정책 아님'}}
    policy_saved=retention_client.put(admin_policy,headers=admin,json=retention_policy)
    assert policy_saved.status_code==200,policy_saved.text
    retention_restarted=TestClient(create_app(settings))
    assert retention_restarted.put(admin_policy,headers=admin,json=retention_policy).json()==policy_saved.json()
    assert retention_restarted.get(policy_path,headers=researcher).json()==policy_saved.json()
    stale_request={'request_id':str(uuid4()),'categories':['edit_history','original_audio'],'preview_token':retention_preview.json()['preview_token'],'reason':'research_complete'}
    assert retention_restarted.post(retention_job+'/deletion-requests',headers=researcher,json=stale_request).status_code==409
    fresh_preview=retention_restarted.post(retention_job+'/retention/preview',headers=researcher,json={'categories':['original_audio','edit_history']}).json()
    lifecycle_body={**stale_request,'request_id':str(uuid4()),'preview_token':fresh_preview['preview_token']}
    lifecycle=retention_restarted.post(retention_job+'/deletion-requests',headers=researcher,json=lifecycle_body)
    assert lifecycle.status_code==201,lifecycle.text
    lifecycle_row=lifecycle.json();lifecycle_admin=retention_job.replace('/api/v1/','/api/v1/admin/')+'/deletion-requests/'+lifecycle_row['id']
    assert retention_client.post(retention_job+'/deletion-requests',headers=researcher,json=lifecycle_body).json()==lifecycle_row
    assert retention_client.get('/api/v1/admin/deletion-requests',headers=researcher).status_code==403
    assert any(item['id']==lifecycle_row['id'] for item in retention_client.get('/api/v1/admin/deletion-requests',headers=admin).json()['items'])
    hold={'request_id':str(uuid4()),'expected_revision':0,'reason':'SDK 연구 자료 보호','active':True}
    assert retention_client.put(retention_job+'/retention/hold',headers=researcher,json=hold).status_code==200
    protected_preview=retention_client.post(lifecycle_admin+'/preview',headers=admin).json()
    decision_lifecycle={'request_id':str(uuid4()),'expected_revision':1,'action':'approve','reason':'합성 요청 확인','preview_token':protected_preview['preview_token']}
    assert retention_client.post(lifecycle_admin+'/decision',headers=admin,json=decision_lifecycle).status_code==409
    assert retention_client.put(retention_job+'/retention/hold',headers=researcher,json={**hold,'request_id':str(uuid4()),'expected_revision':1,'active':False}).status_code==200
    approval_preview=retention_client.post(lifecycle_admin+'/preview',headers=admin).json()
    decision_lifecycle['preview_token']=approval_preview['preview_token']
    approved_lifecycle=retention_client.post(lifecycle_admin+'/decision',headers=admin,json=decision_lifecycle)
    assert approved_lifecycle.status_code==200,approved_lifecycle.text
    assert approved_lifecycle.json()['status']=='APPROVED' and not approved_lifecycle.json()['execution_available']
    assert not hasattr(retention_client.app.state,'retention_executor')
    assert retention_client.post(lifecycle_admin+'/execute',headers=admin,json={}).status_code==404
    assert retention_restarted.post(lifecycle_admin+'/decision',headers=admin,json=decision_lifecycle).json()==approved_lifecycle.json()
    withdraw_lifecycle={'request_id':str(uuid4()),'expected_revision':2,'action':'withdraw','reason':'SDK 요청 철회'}
    assert retention_client.post(retention_job+'/deletion-requests/'+lifecycle_row['id']+'/withdraw',headers=researcher,json=withdraw_lifecycle).json()['status']=='WITHDRAWN'
    assert len(retention_client.get(lifecycle_admin+'/history',headers=admin).json()['items'])==3
    assert retention_client.get(review,headers=researcher).json()==before_terms
    assert retention_client.get(review+'/history',headers=researcher).json()==before_term_history
    assert client.get("/api/v1/me",headers={"Authorization":"Bearer mock-admin"}).status_code == 401
    # 실제 Auth 검증 계정의 접근만 가명으로 연결하고 현재 관리자/본인 범위를 재검사한다.
    audit_mine='/api/v1/access-audit/mine';audit_admin='/api/v1/admin/access-audit'
    own=client.get(audit_mine,headers=researcher)
    assert own.status_code==200,own.text
    assert own.json()['items'] and own.json()['policy']['auth_mode']=='emulator'
    actor=client.app.state.access_audit.reference('actor',uid)
    assert all(row['actor_ref']==actor for row in own.json()['items'])
    other_audit=client.get(audit_mine,headers=outsider).json()
    assert all(row['actor_ref']!=actor for row in other_audit['items'])
    assert client.get(audit_admin,headers=researcher).status_code==403
    assert client.get(audit_admin,headers=admin).status_code==200
    cursor=client.get(audit_mine,headers=researcher,params={'limit':1}).json()['next_cursor']
    assert cursor and client.get(audit_mine,headers=outsider,params={'cursor':cursor}).status_code==409
    assert TestClient(create_app(settings)).get(audit_mine,headers=researcher,params={'cursor':cursor}).status_code==409
    assert client.get(audit_mine,headers=researcher,params={'cursor':cursor}).status_code==200
    audit_bytes=client.app.state.access_audit.repo.path.read_bytes()
    assert uid.encode() not in audit_bytes and email.encode() not in audit_bytes and researcher['Authorization'].encode() not in audit_bytes
    assert client.patch(f"/api/v1/admin/users/{uid}",json={"role":"pending"},headers=admin).status_code == 200
    assert client.get(audit_mine,headers=researcher).status_code==403
    assert client.get(audit_admin,headers=researcher).status_code==403
    assert client.get(f"/api/v1/projects/{pid}",headers=researcher).status_code == 403
    assert client.get(f"{jobs}/{jid}/audio",headers=researcher).status_code == 403
    assert recovered.get(f"{runs}/{rid}/results/cloudflare",headers=researcher).status_code == 403
    assert review_restarted.get(review,headers=researcher).status_code == 403
    assert review_restarted.get(review+"/export",headers=researcher).status_code == 403
    assert recovered.post(f"{runs}/{rid}/comparison",headers=researcher,json={}).status_code == 403
    assert newest.post(review+"/merge",headers=researcher,json=merge_payload).status_code==403
    assert newest.post(review+"/undo",headers=researcher,json=undo_split).status_code==403
    assert newest.post(review+"/redo",headers=researcher,json=redo_payload).status_code==403
    assert newest.post(review+"/coverage",headers=researcher,json={}).status_code==403
    assert newest.post(review+"/insert",headers=researcher,json=addition).status_code==403

    assert newest.post(review+"/delete",headers=researcher,json=delete_payload).status_code==403

    assert newest.get(review+"/deleted",headers=researcher).status_code==403
    assert newest.post(review+"/restore",headers=researcher,json=restore_payload).status_code==403

    assert newest.post(review+"/restore-batch",headers=researcher,json=batch_payload).status_code==403
    assert newest.post(review+"/term-statistics",headers=researcher,json={}).status_code==403
    assert newest.post(f'{jobs}/{jid}/speech-analysis',headers=researcher,json={}).status_code==403
    assert newest.get("/api/v1/science-terms",headers=researcher).status_code==403
    assert newest.post(review+"/science-terms",headers=researcher,json={}).status_code==403
    assert newest.get(op+'/policy',headers=researcher).status_code==403
    assert newest.get(op+'/pages?kind=jobs',headers=researcher).status_code==403
    assert newest.get(duplicate_review+'/duplicates',headers=researcher).status_code==403
    assert newest.post(duplicate_review+'/duplicates/resolve',headers=researcher,json=decision).status_code==403
    assert newest.post(duplicate_review+'/duplicates/restore',headers=researcher,json=restore_duplicate).status_code==403
    assert retention_client.get(retention_job+'/retention',headers=researcher).status_code==403
    assert retention_client.post(retention_job+'/retention/preview',headers=researcher,json={'categories':['original_audio']}).status_code==403
    assert snapshot_restarted.get(snapshot_base,headers=researcher).status_code==403
    assert snapshot_restarted.get(snapshot_base+'/export?format=zip',headers=researcher).status_code==403
    assert timing_restarted.get(timing_path,headers=researcher).status_code==403
    assert newest.get('/api/v1/dashboard/work',headers=researcher).status_code==403
    assert timing_restarted.post(timing_path,headers=researcher,json=timing_body).status_code==403
    # Exercise throttling separately from approval assertions; admins have no rate bypass.
    policy=policy_restarted.get(op+'/policy',headers=admin).json()
    limited_policy={**change,'request_id':str(uuid4()),'expected_revision':policy['revision'],'policy':{**policy['policy'],'analysis_per_minute':1}}
    assert policy_restarted.put(op+'/policy',headers=admin,json=limited_policy).status_code==200
    throttled=TestClient(create_app(settings))
    assert throttled.post('/api/v1/evaluation',headers=admin,json={'reference':'합성','hypothesis':'합성'}).status_code==200
    assert throttled.post('/api/v1/evaluation',headers=admin,json={'reference':'합성','hypothesis':'합성'}).status_code==429
