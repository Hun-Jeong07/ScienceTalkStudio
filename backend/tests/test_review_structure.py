import csv
import io
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.contracts import normalize
from test_review import completed, edit
from test_uploads import ADMIN, OTHER, OWNER, setup


def split_payload(transcript, **changes):
    s = transcript["segments"][0]
    return {"request_id": str(uuid4()), "structure_revision": transcript["structure_revision"], "segment_id": s["id"],
            "revision": s["revision"], "text_offset": 7, "split_ms": 500, **changes}


def merge_payload(transcript, **changes):
    a,b = transcript["segments"][:2]
    return {"request_id": str(uuid4()), "structure_revision": transcript["structure_revision"], "left_id": a["id"], "right_id": b["id"],
            "left_revision": a["revision"], "right_revision": b["revision"], "separator": "", "speaker": a["speaker"], **changes}


def split(client, path, data):
    response = client.post(path + "/split", headers=OWNER, json=data)
    assert response.status_code == 200, response.text
    return response.json()["transcript"]


def test_split_merge_preserves_originals_audit_exports_and_restart(setup, monkeypatch):
    client, app, path, settings, job, run = completed(setup, monkeypatch)
    raw = app.state.transcription.folder(job["id"],run["id"])/"cloudflare.json"
    original_bytes = raw.read_bytes()
    original = client.get(path, headers=OWNER).json()
    saved,_ = edit(client,path,original["segments"][0],text="  가🙂 나 다  ")
    original = client.get(path,headers=OWNER).json()
    payload = split_payload(original,text_offset=5)
    result = split(client,path,payload)
    assert result["structure_revision"] == 1 and len(result["segments"]) == 2
    a,b = result["segments"]
    assert a["text"] + b["text"] == saved.json()["text"]
    assert a["text"] == "  가🙂 "
    assert (a["start_ms"],a["end_ms"],b["start_ms"],b["end_ms"]) == (0,500,500,1000)
    assert all(s["status"] == "NEEDS_REVIEW" and s["reviewed_by"] is None for s in [a,b])
    assert a["source_segment_ids"] == b["source_segment_ids"] == [payload["segment_id"]]
    assert a["timestamp_source"] == "researcher" and a["original_end_ms"] == 1000
    assert len(client.get(path+"/history",headers=OWNER).json()["items"]) == 2
    assert client.post(path+"/split",headers=OWNER,json=payload).json()["transcript"] == result
    assert len(client.get(path+"/history",headers=OWNER).json()["items"]) == 2
    assert edit(client,path,original["segments"][0])[0].status_code == 409
    merge = merge_payload(result)
    response = client.post(path+"/merge",headers=OWNER,json=merge)
    assert response.status_code == 200, response.text
    merged = response.json()["transcript"]
    assert len(merged["segments"]) == 1 and merged["structure_revision"] == 2
    s = merged["segments"][0]
    assert s["text"] == original["segments"][0]["text"]
    assert s["source_segment_ids"] == [payload["segment_id"]]
    assert len(s["source_segments"]) == 1 and s["parent_ids"] == [a["id"],b["id"]]
    assert client.post(path+"/merge",headers=OWNER,json=merge).json()["transcript"] == merged
    exported = client.get(path+"/export?format=json",headers=OWNER).json()
    assert len(exported["edits"]) == 3
    assert {e.get("operation") for e in exported["edits"]} == {None,"SPLIT","MERGE"}
    assert all(e["segment_id"] in exported["all_segment_revisions"] for e in exported["edits"])
    rows = list(csv.DictReader(io.StringIO(client.get(path+"/export?format=csv",headers=OWNER).text.lstrip("\ufeff"))))
    assert len(rows) == 1 and rows[0]["transcript"] == s["text"]
    assert TestClient(create_app(settings)).get(path,headers=OWNER).json() == merged
    assert raw.read_bytes() == original_bytes
    assert app.state.transcription.repo.get(job["project_id"],job["id"],run["id"])["external_asr_calls"] == 1
    assert edit(client,path,s,text="수정한 새 발화")[0].status_code == 200
    assert client.post(path+"/merge",headers=OWNER,json=merge).status_code == 409


@pytest.mark.parametrize("change", [{"text_offset":0},{"text_offset":10000},{"text_offset":1}, {"split_ms":0},{"split_ms":1000},{"split_ms":None},{"text_offset":True},{"split_ms":1.5}])
def test_invalid_split_is_atomic(setup, monkeypatch, change):
    client, app, path, _, _, run = completed(setup,monkeypatch)
    before=client.get(path,headers=OWNER).json()
    response=client.post(path+"/split",headers=OWNER,json=split_payload(before,**change))
    assert response.status_code == 422
    assert client.get(path,headers=OWNER).json() == before
    assert app.state.review.repo.segments(run) == {}


def test_unknown_times_and_new_segment_timing_keep_source_provenance(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup,monkeypatch)
    original=client.get(path,headers=OWNER).json()["segments"][0]
    assert edit(client,path,original,timing={"start_ms":None,"end_ms":None})[0].status_code == 200
    unknown=client.get(path,headers=OWNER).json()
    assert client.post(path+"/split",headers=OWNER,json=split_payload(unknown)).status_code == 422
    result=split(client,path,split_payload(unknown,split_ms=None))
    assert all(s["start_ms"] is None and s["timestamp_source"] == "unknown" for s in result["segments"])
    a=result["segments"][0]
    changed,_=edit(client,path,a,timing={"start_ms":100,"end_ms":400})
    assert changed.status_code == 200
    assert changed.json()["original_start_ms"] == 0 and changed.json()["original_end_ms"] == 1000


def three_parts(_):
    raw={"success":True,"result":{"text":"가 나 다", "segments":[{"text":t,"start":i*.5,"end":(i+1)*.5} for i,t in enumerate(["첫 발화","둘째 발화","셋째 발화"])]}}
    return raw,normalize("cloudflare","test",raw)


def test_adjacency_speaker_separator_and_recursive_order(setup, monkeypatch):
    client,_,path,_,_,_=completed(setup,monkeypatch,three_parts)
    original=client.get(path,headers=OWNER).json()
    bad=merge_payload(original,right_id=original["segments"][2]["id"])
    assert client.post(path+"/merge",headers=OWNER,json=bad).status_code == 422
    split_result=split(client,path,split_payload(original,text_offset=1,split_ms=250))
    nested=split_payload(split_result,segment_id=split_result["segments"][1]["id"],revision=1,text_offset=1,split_ms=350)
    assert client.post(path+"/split",headers=OWNER,json=nested).status_code == 422
    split_again=split(client,path,{**nested,"request_id":str(uuid4()),"text_offset":2})
    assert [s["text"] for s in split_again["segments"]] == ["첫"," 발","화","둘째 발화","셋째 발화"]
    response=client.post(path+"/merge",headers=OWNER,json=merge_payload(split_again,separator="\n",speaker="병합 화자"))
    assert response.status_code == 200
    merged=response.json()["transcript"]
    assert merged["segments"][0]["text"] == "첫\n 발"
    assert merged["segments"][0]["speaker"] == "병합 화자"
    response=client.post(path+"/merge",headers=OWNER,json=merge_payload(merged))
    assert response.status_code == 200
    assert [s["text"] for s in response.json()["transcript"]["segments"]] == ["첫\n 발화","둘째 발화","셋째 발화"]
    assert len(response.json()["transcript"]["segments"][0]["source_segment_ids"]) == 1


def test_revision_conflicts_and_idempotency_key_reuse(setup,monkeypatch):
    client,_,path,_,_,_=completed(setup,monkeypatch)
    original=client.get(path,headers=OWNER).json()
    payload=split_payload(original)
    assert edit(client,path,original["segments"][0],text="새 원고 충분한 길이")[0].status_code == 200
    assert client.post(path+"/split",headers=OWNER,json=payload).status_code == 409
    fresh=client.get(path,headers=OWNER).json()
    fresh_payload=split_payload(fresh,text_offset=3)
    result=split(client,path,fresh_payload)
    assert client.post(path+"/split",headers=OWNER,json={**fresh_payload,"text_offset":4}).status_code == 409
    assert client.post(path+"/split",headers=OWNER,json=split_payload(result,structure_revision=0,split_ms=200,text_offset=1)).status_code == 409
    assert client.post(path+"/merge",headers=OWNER,json=merge_payload(result,request_id=fresh_payload["request_id"])).status_code == 409


def test_concurrent_split_has_one_atomic_winner(setup,monkeypatch):
    client,_,path,_,_,_=completed(setup,monkeypatch)
    original=client.get(path,headers=OWNER).json()
    payloads=[split_payload(original) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes=list(pool.map(lambda p:client.post(path+"/split",headers=OWNER,json=p).status_code,payloads))
    assert sorted(codes) == [200,409]
    assert len(client.get(path,headers=OWNER).json()["segments"]) == 2
    assert len(client.get(path+"/history",headers=OWNER).json()["items"]) == 1


def test_edit_between_snapshot_and_structure_transaction_conflicts(setup,monkeypatch):
    client,app,path,_,_,_=completed(setup,monkeypatch)
    original=client.get(path,headers=OWNER).json()
    commit=app.state.review.repo.restructure
    def concurrent_edit(*args,**kwargs):
        assert edit(client,path,original["segments"][0],text="다른 창 수정 유지")[0].status_code==200
        return commit(*args,**kwargs)
    monkeypatch.setattr(app.state.review.repo,"restructure",concurrent_edit)
    assert client.post(path+"/split",headers=OWNER,json=split_payload(original)).status_code==409
    after=client.get(path,headers=OWNER).json()
    assert len(after["segments"])==1 and after["segments"][0]["text"]=="다른 창 수정 유지"
    assert after["structure_revision"]==0


def test_merge_different_sources_preserves_all_provenance_and_length_limit(setup,monkeypatch):
    client,_,path,_,_,_=completed(setup,monkeypatch,three_parts)
    original=client.get(path,headers=OWNER).json()
    response=client.post(path+"/merge",headers=OWNER,json=merge_payload(original,separator=" ",speaker="연구 화자"))
    assert response.status_code==200
    merged=response.json()["transcript"]
    first=merged["segments"][0]
    assert first["source_segment_ids"]==[s["id"] for s in original["segments"][:2]]
    assert len(first["source_segments"])==len(first["candidates"])==2
    assert first["start_ms"]==0 and first["end_ms"]==1000
    assert edit(client,path,first,text="가"*5000)[0].status_code==200
    fresh=client.get(path,headers=OWNER).json()
    assert client.post(path+"/merge",headers=OWNER,json=merge_payload(fresh)).status_code==422


def test_access_revoke_archive_and_structure_limit(setup,monkeypatch):
    client,app,path,_,job,run=completed(setup,monkeypatch)
    original=client.get(path,headers=OWNER).json()
    payload=split_payload(original)
    assert client.post(path+"/split",json=payload).status_code == 401
    for headers in [OTHER,ADMIN]:
        assert client.post(path+"/split",headers=headers,json=payload).status_code == 404
    profile=client.get("/api/v1/me",headers=OTHER).json()
    project=f"/api/v1/projects/{job['project_id']}"
    client.post(project+"/collaborators",headers=OWNER,json={"email":profile["email"],"revision":1})
    assert client.get(path,headers=OTHER).status_code == 200
    assert client.post(path+"/split",headers=OTHER,json=payload).status_code == 404
    archive=client.request("DELETE",project,headers=OWNER,json={"revision":2})
    assert archive.status_code == 200
    assert client.post(path+"/split",headers=OWNER,json=payload).status_code == 409
    client.post(project+"/restore",headers=OWNER,json={"revision":3})
    repo=app.state.review.repo
    with repo.repo.lock:
        data=repo.repo.read()
        repo.records(data,run)["structure"]={"revision":200,"source_result_sha256":original["source"]["result_sha256"]}
        repo.repo.write(data)
    assert client.post(path+"/split",headers=OWNER,json={**payload,"structure_revision":200}).status_code == 422
