from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import csv
import io

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from test_review import completed, edit
from test_review_structure import split, split_payload, merge_payload, three_parts
from test_uploads import ADMIN, OTHER, OWNER, setup


def undo_payload(transcript, **changes):
    return {"request_id":str(uuid4()),"structure_revision":transcript["structure_revision"],
            "target_event_id":transcript["structure_undo"]["event_id"],**changes}


def undo(client,path,transcript):
    payload=undo_payload(transcript)
    response=client.post(path+"/undo",headers=OWNER,json=payload)
    assert response.status_code==200,response.text
    return response.json()["transcript"],payload


def test_split_undo_restores_ids_review_status_and_monotonic_revisions(setup,monkeypatch):
    client,app,path,settings,job,run=completed(setup,monkeypatch)
    original=client.get(path,headers=OWNER).json()
    edited,_=edit(client,path,original["segments"][0],text="  가🙂 아니야. 3 kg  ")
    baseline=client.get(path,headers=OWNER).json()
    parent=baseline["segments"][0]
    file=app.state.transcription.folder(job["id"],run["id"])/"cloudflare.json"
    raw=file.read_bytes()
    divided=split(client,path,split_payload(baseline,text_offset=5))
    event_before=app.state.review.repo.event(run,divided["structure_undo"]["event_id"])
    assert divided["structure_undo"]["can_undo"]
    restored,payload=undo(client,path,divided)
    current=restored["segments"][0]
    for key in ["id","text","speaker","start_ms","end_ms","status","reviewed_by","timestamp_source"]:
        assert current[key]==parent[key]
    assert current["revision"]==parent["revision"]+2 and restored["structure_revision"]==2
    assert restored["structure_undo"] is None
    assert app.state.review.repo.event(run,event_before["id"])==event_before
    assert client.post(path+"/undo",headers=OWNER,json=payload).json()["transcript"]==restored
    assert len(client.get(path+"/history",headers=OWNER).json()["items"])==3
    assert edit(client,path,parent)[0].status_code==409
    assert TestClient(create_app(settings)).get(path,headers=OWNER).json()==restored
    exported=client.get(path+"/export?format=json",headers=OWNER).json()
    assert {e.get("operation") for e in exported["edits"]}=={None,"SPLIT","UNDO"}
    assert next(e for e in exported["edits"] if e.get("operation")=="UNDO")["undo_of_event_id"]==event_before["id"]
    rows=list(csv.DictReader(io.StringIO(client.get(path+"/export?format=csv",headers=OWNER).text.lstrip("\ufeff"))))
    assert len(rows)==1 and rows[0]["segment_id"]==parent["id"] and rows[0]["transcript"]==parent["text"]
    assert file.read_bytes()==raw
    assert edit(client,path,current,text="이후 수정")[0].status_code==200
    assert client.post(path+"/undo",headers=OWNER,json=payload).status_code==409


def test_merge_undo_restores_each_speaker_and_unknown_time(setup,monkeypatch):
    client,_,path,_,_,_=completed(setup,monkeypatch,three_parts)
    first=client.get(path,headers=OWNER).json()
    edit(client,path,first["segments"][1],speaker="다른 화자",status="UNRESOLVED",timing={"start_ms":None,"end_ms":None})
    baseline=client.get(path,headers=OWNER).json()
    merged=client.post(path+"/merge",headers=OWNER,json=merge_payload(baseline,speaker="병합 화자",separator="\n")).json()["transcript"]
    assert merged["segments"][0]["start_ms"] is None
    restored,_=undo(client,path,merged)
    for old,new in zip(baseline["segments"],restored["segments"]):
        for key in ["id","text","speaker","start_ms","end_ms","status","reviewed_by"]:
            assert old[key]==new[key]


def test_nested_undo_and_new_branch_do_not_resurrect_old_revision(setup,monkeypatch):
    client,_,path,_,_,_=completed(setup,monkeypatch)
    original=client.get(path,headers=OWNER).json()
    divided=split(client,path,split_payload(original))
    merged=client.post(path+"/merge",headers=OWNER,json=merge_payload(divided)).json()["transcript"]
    once,_=undo(client,path,merged)
    assert [s["id"] for s in once["segments"]]==[s["id"] for s in divided["segments"]]
    assert once["structure_undo"]["can_undo"]
    final,_=undo(client,path,once)
    assert final["segments"][0]["id"]==original["segments"][0]["id"]
    assert final["structure_revision"]==4 and final["segments"][0]["revision"]==3
    branch=split(client,path,split_payload(final))
    assert set(s["id"] for s in branch["segments"]).isdisjoint(s["id"] for s in divided["segments"])
    final_again,_=undo(client,path,branch)
    assert final_again["segments"][0]["revision"]==5


def test_disjoint_operations_rebase_only_revisions_changed_by_undo(setup,monkeypatch):
    client,_,path,_,_,_=completed(setup,monkeypatch,three_parts)
    original=client.get(path,headers=OWNER).json()
    a=split(client,path,split_payload(original,text_offset=1,split_ms=250))
    b=split(client,path,split_payload(a,segment_id=original["segments"][1]["id"],revision=1,text_offset=1,split_ms=750))
    merged=client.post(path+"/merge",headers=OWNER,json=merge_payload(b)).json()["transcript"]
    for _ in range(3):
        assert merged["structure_undo"]["can_undo"]
        merged,_=undo(client,path,merged)
    assert [s["id"] for s in merged["segments"]]==[s["id"] for s in original["segments"]]


@pytest.mark.parametrize("changes", [{"text":"수정한 내용"},{"speaker":"다른 화자"},{"status":"REVIEWED"},{"timing":{"start_ms":100,"end_ms":400}}])
def test_later_target_edits_block_undo_without_losing_content(setup,monkeypatch,changes):
    client,_,path,_,_,_=completed(setup,monkeypatch)
    original=client.get(path,headers=OWNER).json()
    divided=split(client,path,split_payload(original))
    s=divided["segments"][0]
    payload={"request_id":str(uuid4()),"revision":s["revision"],"text":s["text"],"speaker":s["speaker"],"status":s["status"],**changes}
    assert client.patch(f"{path}/segments/{s['id']}",headers=OWNER,json=payload).status_code==200
    before=client.get(path,headers=OWNER).json()
    assert not before["structure_undo"]["can_undo"]
    assert client.post(path+"/undo",headers=OWNER,json=undo_payload(divided)).status_code==409
    assert client.get(path,headers=OWNER).json()==before


def test_edits_before_merge_are_not_lost_by_earlier_split_undo(setup,monkeypatch):
    client,_,path,_,_,_=completed(setup,monkeypatch)
    first=client.get(path,headers=OWNER).json()
    divided=split(client,path,split_payload(first))
    edit(client,path,divided["segments"][0],text="분할 뒤 추가 수정")
    fresh=client.get(path,headers=OWNER).json()
    merged=client.post(path+"/merge",headers=OWNER,json=merge_payload(fresh)).json()["transcript"]
    restored,_=undo(client,path,merged)
    assert restored["segments"][0]["text"]=="분할 뒤 추가 수정"
    assert not restored["structure_undo"]["can_undo"]
    assert client.post(path+"/undo",headers=OWNER,json=undo_payload(restored)).status_code==409


def test_unrelated_edit_and_noop_save_do_not_block_undo(setup,monkeypatch):
    client,_,path,_,_,_=completed(setup,monkeypatch,three_parts)
    original=client.get(path,headers=OWNER).json()
    divided=split(client,path,split_payload(original,text_offset=1,split_ms=250))
    s=divided["segments"][0]
    edit(client,path,s,text=s["text"],speaker=s["speaker"],status=s["status"])
    other=divided["segments"][-1]
    edit(client,path,other,text="다른 구간 수정 유지")
    fresh=client.get(path,headers=OWNER).json()
    assert fresh["structure_undo"]["can_undo"]
    restored,_=undo(client,path,fresh)
    assert restored["segments"][-1]["text"]=="다른 구간 수정 유지"


def test_legacy_stack_is_reconstructed_without_read_writes(setup,monkeypatch):
    client,app,path,_,_,run=completed(setup,monkeypatch)
    first=client.get(path,headers=OWNER).json()
    divided=split(client,path,split_payload(first))
    repo=app.state.review.repo
    with repo.repo.lock:
        data=repo.repo.read();meta=repo.records(data,run)["structure"]
        meta.pop("undo_stack");meta.pop("forward_operations");repo.repo.write(data)
    before=repo.repo.read()
    legacy=client.get(path,headers=OWNER).json()
    assert legacy["structure_undo"]["can_undo"]
    assert repo.repo.read()==before
    restored,_=undo(client,path,legacy)
    assert restored["segments"][0]["id"]==first["segments"][0]["id"]


def test_concurrent_undo_has_one_winner_and_stale_target_is_rejected(setup,monkeypatch):
    client,_,path,_,_,_=completed(setup,monkeypatch)
    divided=split(client,path,split_payload(client.get(path,headers=OWNER).json()))
    payloads=[undo_payload(divided) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes=list(pool.map(lambda p:client.post(path+"/undo",headers=OWNER,json=p).status_code,payloads))
    assert sorted(codes)==[200,409]
    assert len(client.get(path+"/history",headers=OWNER).json()["items"])==2


def test_edit_between_read_and_undo_transaction_conflicts(setup,monkeypatch):
    client,app,path,_,_,_=completed(setup,monkeypatch)
    divided=split(client,path,split_payload(client.get(path,headers=OWNER).json()))
    real=app.state.review.repo.undo
    def concurrent(*args,**kwargs):
        edit(client,path,divided["segments"][0],text="경합 수정 유지")
        return real(*args,**kwargs)
    monkeypatch.setattr(app.state.review.repo,"undo",concurrent)
    assert client.post(path+"/undo",headers=OWNER,json=undo_payload(divided)).status_code==409
    assert client.get(path,headers=OWNER).json()["segments"][0]["text"]=="경합 수정 유지"


def test_undo_permissions_keys_limits_and_original_hash(setup,monkeypatch):
    client,app,path,_,job,run=completed(setup,monkeypatch)
    original=client.get(path,headers=OWNER).json()
    assert original["structure_undo"] is None
    assert client.post(path+"/undo",headers=OWNER,json={"request_id":str(uuid4()),"structure_revision":0,"target_event_id":str(uuid4())}).status_code==409
    divided=split(client,path,split_payload(original))
    payload=undo_payload(divided)
    assert client.post(path+"/undo",json=payload).status_code==401
    for user in [OTHER,ADMIN]:assert client.post(path+"/undo",headers=user,json=payload).status_code==404
    assert client.post(path+"/undo",headers=OWNER,json={**payload,"structure_revision":True}).status_code==422
    assert client.post(path+"/undo",headers=OWNER,json={**payload,"target_event_id":"../wrong"}).status_code==422
    assert client.post(path+"/undo",headers=OWNER,json={**payload,"target_event_id":divided["structure_undo"]["event_id"],"request_id":divided["structure_undo"]["event_id"]}).status_code==409
    repo=app.state.review.repo
    with repo.repo.lock:
        data=repo.repo.read();repo.records(data,run)["structure"]["forward_operations"]=200;repo.repo.write(data)
    restored,_=undo(client,path,divided)  # Reaching the forward-operation cap must not trap edits.
    assert restored["structure_undo"] is None
    assert client.post(path+"/split",headers=OWNER,json=split_payload(restored)).status_code==422
    assert app.state.transcription.repo.get(job["project_id"],job["id"],run["id"])["external_asr_calls"]==1
