"""Execute only built-in public fixtures in a newly generated temporary directory."""
import json
from pathlib import Path
import sys
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.services.retention_fixture import ADMIN,OWNER,PATHS,PURPOSE,disposable_fixture


def verify():
    with disposable_fixture() as case:
        before={key:case.read_artifact(OWNER,key) for key in PATHS}
        case.set_policy(ADMIN,0,{key:0 for key in PATHS},'Public synthetic execution check only; not a real retention policy')
        preview=case.preview(OWNER,['asr_original'])
        plan=case.request(OWNER,uuid4(),['asr_original'],preview['preview_sha256'],'Generated public fixture only')
        preview=case.approval_preview(ADMIN,plan['id'])
        plan=case.approve(ADMIN,plan['id'],plan['revision'],preview['preview_sha256'],PURPOSE)
        identifier=uuid4();receipt=case.execute_one(ADMIN,plan['id'],plan['revision'],identifier)
        assert receipt['state']=='COMPLETED'
        assert case.execute_one(ADMIN,plan['id'],plan['revision'],identifier)==receipt
        for key in PATHS:
            if key!='asr_original':assert case.read_artifact(OWNER,key)==before[key]
        for extension in ('txt','csv','json'):assert case.export_review(OWNER,extension)[0]
        remaining=[key for key in PATHS if key!='asr_original']
        preview=case.preview(OWNER,remaining);plan=case.request(OWNER,uuid4(),remaining,preview['preview_sha256'],'Generated public fixture only')
        preview=case.approval_preview(ADMIN,plan['id']);plan=case.approve(ADMIN,plan['id'],plan['revision'],preview['preview_sha256'],PURPOSE)
        while plan['state']!='COMPLETED':
            case.execute_one(ADMIN,plan['id'],plan['revision'],uuid4());plan=case.get(OWNER,plan['id'])
        inventory=case.preview(OWNER,list(PATHS))['inventory']
        assert all(not item['present'] and item['recorded_deleted'] for item in inventory.values())
        assert len([event for event in case.audit(OWNER) if event['kind']=='DELETE_RECEIPT'])==5
        print(json.dumps({'retention_fixture_execution':'verified','public_categories':5,'independent_review_exports':3,
                          'receipt_count':5,'real_application_data_touched':False,'external_calls':0}))


if __name__=='__main__':verify()
