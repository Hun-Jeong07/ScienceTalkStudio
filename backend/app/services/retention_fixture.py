"""Disposable public-fixture execution only. Deliberately absent from app state/routes.

No user-selected source file, application storage root, real identity, or cloud adapter
can be passed to the factory. This is a laboratory for the F1 execution protocol,
not an activation of the application's metadata-only deletion approvals.
"""
import asyncio
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import time
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL
import wave

from fastapi import HTTPException
from app.providers.mock_asr import MockASRProvider, PROVIDERS
from app.schemas.retention import CATEGORIES, RetentionPolicy
from app.services.audio_storage import file_lock
from app.services.export import export_transcript

PREFIX='sciencetalk-retention-fixture-'
PURPOSE='disposable_fixture_execution'
OWNER='fixture-owner'
ADMIN='fixture-admin'
OTHER='fixture-other'
PATHS={
    'original_audio':'artifacts/audio/original.audio',
    'temporary_audio':'artifacts/temp/decoded.wav',
    'asr_original':'artifacts/asr/cloudflare.json',
    'reviewed_transcript':'artifacts/review/transcript.json',
    'edit_history':'artifacts/history/history.json',
}


class FixtureError(Exception):
    def __init__(self,code):self.code=code;super().__init__(code)


def encoded(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')


def digest(value):return hashlib.sha256(encoded(value)).hexdigest()
def content_hash(value):return hashlib.sha256(value).hexdigest()


def public_artifacts():
    output=io.BytesIO()
    with wave.open(output,'wb') as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(16000);audio.writeframes(b'\0\0'*(36*16000))
    sound=output.getvalue()
    canonical=asyncio.run(MockASRProvider(PROVIDERS[0]).transcribe('agreement')).model_dump()
    raw={'mode':'mock','audio_processed':False,'transcript':canonical}
    segments=[{'id':part['id'],'text':part['text'],'original_text':part['text'],'speaker':'합성 화자',
               'start_ms':part['start_ms'],'end_ms':part['end_ms'],'timestamp_source':'mock','revision':1,
               'status':'REVIEWED','reviewed_by':OWNER,'candidates':[],'agreement':'SINGLE_PROVIDER'} for part in canonical['segments']]
    before=deepcopy(segments[0]);segments[0].update(text=segments[0]['text']+' [합성 수정본]',revision=2)
    review={'id':'public-fixture-run','run_id':'public-fixture-run','title':'보존 실행 합성 자료','mode':'mock','writable':False,
            'source':{'provider':'cloudflare','model':canonical['model'],'source_sha256':content_hash(sound),'result_sha256':digest(raw)},
            'segments':segments,'edits':[]}
    history={'schema_version':1,'mode':'mock','items':[{'id':'public-fixture-edit','before':before,'after':segments[0],
              'source_result_sha256':digest(raw),'actor_uid':OWNER,'created_at':'2000-01-01T00:00:00+00:00'}]}
    return {'original_audio':sound,'temporary_audio':sound,'asr_original':encoded(raw),
            'reviewed_transcript':encoded(review),'edit_history':encoded(history)}


def _plain(path):
    if path.is_symlink() or getattr(path,'is_junction',lambda:False)():raise FixtureError('LINK_NOT_ALLOWED')


class FixtureRetention:
    def __init__(self,root,clock=time.time,fault=None):
        root=Path(root)
        _plain(root)
        if root.resolve().parent!=Path(tempfile.gettempdir()).resolve() or not root.name.startswith(PREFIX):
            raise FixtureError('NOT_A_DISPOSABLE_FIXTURE_ROOT')
        self.root=root.resolve();self.control=self.root/'control';self.clock=clock;self.fault=fault or (lambda point,category:None)
        self.expected=public_artifacts()
        self.manifest=self._manifest()

    def _manifest(self):
        for path in (self.root,self.control,self.root/'artifacts',self.control/'fixture.json',self.control/'state.json',self.control/'lock'):_plain(path)
        try:
            value=json.loads((self.control/'fixture.json').read_text(encoding='utf-8'))
            UUID(value['id'])
            valid=(value['purpose']==PURPOSE and value['auth_mode']=='mock' and value['app_env']=='test' and
                   value['root_sha256']==digest(str(self.root)) and type(value['created_ms']) is int and value['created_ms']>=0 and
                   value['artifacts']=={category:{'path':PATHS[category],'bytes':len(body),'sha256':content_hash(body)} for category,body in self.expected.items()})
        except (OSError,ValueError,KeyError,TypeError):valid=False
        if not valid:raise FixtureError('INVALID_PUBLIC_FIXTURE')
        return value

    @contextmanager
    def _locked(self):
        if self._manifest()!=self.manifest:raise FixtureError('MANIFEST_CHANGED')
        try:
            with file_lock(self.control/'lock'):
                if self._manifest()!=self.manifest:raise FixtureError('MANIFEST_CHANGED')
                state=self._load();yield state
        except HTTPException as error:
            if error.status_code==409:raise FixtureError('BUSY') from None
            raise

    def _load(self):
        try:
            data=(self.control/'state.json').read_bytes()
            if len(data)>4*1024*1024:raise ValueError()
            envelope=json.loads(data);state=envelope['payload']
            if digest(state)!=envelope['sha256'] or state['fixture_id']!=self.manifest['id']:raise ValueError()
            previous='0'*64
            for index,event in enumerate(state['events'],1):
                if event['sequence']!=index or event['previous']!=previous or digest({k:v for k,v in event.items() if k!='sha256'})!=event['sha256']:raise ValueError()
                previous=event['sha256']
            if len(state['events'])>1000 or len(state['requests'])>200 or len(state['plans'])>30:raise ValueError()
            return state
        except (OSError,ValueError,KeyError,TypeError):raise FixtureError('STATE_INTEGRITY_FAILED') from None

    def _save(self,state):
        data=encoded({'payload':state,'sha256':digest(state)})
        if len(data)>4*1024*1024:raise FixtureError('STATE_LIMIT')
        temporary=self.control/'state.tmp';_plain(temporary)
        with temporary.open('wb') as handle:
            handle.write(data);handle.flush();os.fsync(handle.fileno())
        temporary.replace(self.control/'state.json')

    def _event(self,state,kind,actor,plan=None,**details):
        stamp=int(self.clock()*1000)
        if state['events'] and stamp<state['events'][-1]['at_ms']:raise FixtureError('CLOCK_MOVED_BACKWARDS')
        if len(state['events'])>=1000:raise FixtureError('EVENT_LIMIT')
        value={'sequence':len(state['events'])+1,'previous':state['events'][-1]['sha256'] if state['events'] else '0'*64,
               'at_ms':stamp,'kind':kind,'actor':actor,'plan_id':plan,'details':details}
        value['sha256']=digest(value);state['events'].append(value)

    @staticmethod
    def _actor(state,uid,admin=False):
        profile=state['principals'].get(uid,{})
        if profile.get('approved') is not True or profile.get('role') not in ({'admin'} if admin else {'researcher','admin'}):raise FixtureError('FORBIDDEN')

    @classmethod
    def _owner_or_admin(cls,state,uid):
        cls._actor(state,uid)
        if uid!=OWNER and state['principals'][uid]['role']!='admin':raise FixtureError('NOT_FIXTURE_OWNER')

    @staticmethod
    def _revision(expected,actual):
        if type(expected) is not int or expected!=actual:raise FixtureError('REVISION_CONFLICT')

    @staticmethod
    def _categories(categories):
        if not isinstance(categories,list) or not categories or len(categories)>5 or len(set(categories))!=len(categories) or set(categories)-set(CATEGORIES):raise FixtureError('INVALID_SELECTION')
        return sorted(categories)

    def _path(self,category):
        path=self.root/PATHS[category]
        for item in [self.root,*reversed(list(path.parents)[:len(path.relative_to(self.root).parts)-1]),path]:_plain(item)
        if not path.resolve().is_relative_to(self.root/'artifacts'):raise FixtureError('OUTSIDE_FIXTURE')
        return path

    def _inventory(self,state):
        allowed=set(PATHS.values());seen=set();pending={item['category'] for item in state['requests'].values() if item['status']=='PENDING'}
        stack=[self.root/'artifacts'];count=0
        while stack:
            folder=stack.pop();_plain(folder)
            for path in folder.iterdir():
                _plain(path);count+=1
                if count>100:raise FixtureError('INVENTORY_LIMIT')
                if path.is_dir():stack.append(path)
                else:
                    relative=path.relative_to(self.root).as_posix()
                    if relative not in allowed:raise FixtureError('UNKNOWN_ARTIFACT')
                    seen.add(relative)
        result={}
        for category,body in self.expected.items():
            path=self._path(category);exists=PATHS[category] in seen
            if exists:
                value=path.stat()
                if value.st_nlink!=1 or value.st_size!=len(body) or content_hash(path.read_bytes())!=content_hash(body):raise FixtureError('ARTIFACT_CHANGED')
                if category in state['deleted']:raise FixtureError('ARTIFACT_REAPPEARED')
            elif category not in state['deleted'] and category not in pending:raise FixtureError('UNEXPLAINED_MISSING_ARTIFACT')
            result[category]={'present':exists,'recorded_deleted':category in state['deleted'],'pending_intent':category in pending,
                              **self.manifest['artifacts'][category]}
        return result

    def _facts(self,state,categories):
        inventory=self._inventory(state);policy=state['policy'];stamp=int(self.clock()*1000)
        due={category:None if policy['days'][category] is None else self.manifest['created_ms']+policy['days'][category]*86400000<=stamp for category in categories}
        return {'fixture_id':self.manifest['id'],'categories':categories,'inventory':inventory,'due':due,
                'policy_revision':policy['revision'],'hold_revision':state['hold']['revision'],'hold_active':state['hold']['active']}

    def preview(self,uid,categories):
        categories=self._categories(categories)
        with self._locked() as state:
            self._owner_or_admin(state,uid)
            value=self._facts(state,categories)
            return {**value,'preview_sha256':digest(value),'execution_scope':PURPOSE}

    def set_policy(self,uid,revision,days,authority):
        policy=RetentionPolicy.model_validate({'days':days,'authority':authority,'automatic_execution':False})
        with self._locked() as state:
            self._actor(state,uid,True);self._revision(revision,state['policy']['revision'])
            if len(state['events'])>=990:raise FixtureError('EVENT_LIMIT')
            state['policy']={**policy.model_dump(),'revision':revision+1}
            self._event(state,'POLICY',uid,policy_revision=revision+1);self._save(state)
            return deepcopy(state['policy'])

    def set_hold(self,uid,revision,active):
        if type(active) is not bool:raise FixtureError('INVALID_HOLD')
        with self._locked() as state:
            self._owner_or_admin(state,uid)
            self._revision(revision,state['hold']['revision'])
            if len(state['events'])>=990:raise FixtureError('EVENT_LIMIT')
            state['hold']={'active':active,'revision':revision+1}
            self._event(state,'HOLD',uid,active=active);self._save(state)
            return deepcopy(state['hold'])

    def set_principal(self,uid,target,approved,role):
        if type(approved) is not bool or role not in {'admin','researcher','pending'}:raise FixtureError('INVALID_PRINCIPAL')
        with self._locked() as state:
            self._actor(state,uid,True)
            if target not in state['principals'] or len(state['events'])>=990:raise FixtureError('INVALID_PRINCIPAL')
            state['principals'][target]={'approved':approved,'role':role}
            self._event(state,'PRINCIPAL',uid,target=target);self._save(state)

    def request(self,uid,request_id,categories,preview_sha256,reason):
        request_id=str(UUID(str(request_id)));categories=self._categories(categories)
        if not isinstance(reason,str) or not 1<=len(reason.strip())<=300:raise FixtureError('INVALID_REASON')
        identifier=str(uuid5(NAMESPACE_URL,self.manifest['id']+':'+uid+':'+request_id))
        fingerprint=digest([categories,preview_sha256,reason.strip()])
        with self._locked() as state:
            self._actor(state,uid)
            if uid!=OWNER:raise FixtureError('NOT_FIXTURE_OWNER')
            if identifier in state['plans']:
                old=state['plans'][identifier]
                if old['request_fingerprint']!=fingerprint:raise FixtureError('REQUEST_CONFLICT')
                return deepcopy(old)
            facts=self._facts(state,categories)
            if digest(facts)!=preview_sha256:raise FixtureError('STALE_PREVIEW')
            if facts['hold_active']:raise FixtureError('HOLD_ACTIVE')
            if any(facts['due'][key] is not True for key in categories):raise FixtureError('PERIOD_NOT_DUE')
            if any(facts['inventory'][key]['recorded_deleted'] or facts['inventory'][key]['pending_intent'] for key in categories):raise FixtureError('ALREADY_REMOVED_OR_PENDING')
            if len(state['plans'])>=30 or len(state['events'])>=990:raise FixtureError('PLAN_LIMIT')
            plan={'id':identifier,'revision':1,'state':'REQUESTED','categories':categories,'requester':uid,'reason':reason.strip(),
                  'request_fingerprint':fingerprint,'approval':None,'completed_proof':None}
            state['plans'][identifier]=plan;self._event(state,'REQUEST',uid,identifier,categories=categories);self._save(state)
            return deepcopy(plan)

    def approval_preview(self,uid,plan_id):
        with self._locked() as state:
            self._actor(state,uid,True);plan=state['plans'][str(UUID(plan_id))]
            facts=self._facts(state,plan['categories']);value={**facts,'plan_id':plan['id'],'plan_revision':plan['revision']}
            return {**value,'preview_sha256':digest(value),'required_purpose':PURPOSE}

    def approve(self,uid,plan_id,revision,preview_sha256,purpose):
        if purpose!=PURPOSE:raise FixtureError('METADATA_APPROVAL_IS_NOT_EXECUTION')
        with self._locked() as state:
            self._actor(state,uid,True);plan=state['plans'][str(UUID(plan_id))];self._revision(revision,plan['revision'])
            if plan['state'] in {'COMPLETED','WITHDRAWN'}:raise FixtureError('PLAN_TERMINAL')
            value={**self._facts(state,plan['categories']),'plan_id':plan['id'],'plan_revision':plan['revision']}
            if digest(value)!=preview_sha256:raise FixtureError('STALE_PREVIEW')
            if value['hold_active']:raise FixtureError('HOLD_ACTIVE')
            if any(value['due'][key] is not True for key in plan['categories']):raise FixtureError('PERIOD_NOT_DUE')
            if any(key in state['deleted'] and state['deleted'][key]['plan_id']!=plan['id'] for key in plan['categories']):raise FixtureError('ALREADY_REMOVED')
            if any(state['leases'].get(key) not in {None,plan['id']} for key in plan['categories']):raise FixtureError('ARTIFACT_LEASED')
            if len(state['events'])>=990:raise FixtureError('EVENT_LIMIT')
            stamp=int(self.clock()*1000)
            plan.update(state='APPROVED',revision=revision+1,approval={'purpose':PURPOSE,'actor':uid,'at_ms':stamp,'expires_ms':stamp+600000,
                        'policy_revision':value['policy_revision'],'hold_revision':value['hold_revision']})
            for key in plan['categories']:
                if key not in state['deleted']:state['leases'][key]=plan['id']
            self._event(state,'APPROVE',uid,plan['id'],purpose=PURPOSE);self._save(state)
            return deepcopy(plan)

    def _execution_guard(self,state,uid,plan):
        self._actor(state,uid,True)
        self._actor(state,plan['requester'])
        if plan['state'] not in {'APPROVED','RUNNING'} or not plan['approval']:raise FixtureError('EXECUTION_NOT_APPROVED')
        approval=plan['approval'];stamp=int(self.clock()*1000)
        if state['hold']['active']:raise FixtureError('HOLD_ACTIVE')
        if approval['policy_revision']!=state['policy']['revision'] or approval['hold_revision']!=state['hold']['revision']:raise FixtureError('APPROVAL_GUARD_CHANGED')
        if not approval['at_ms']<=stamp<=approval['expires_ms']:raise FixtureError('APPROVAL_EXPIRED')

    def _finish(self,state,plan,action,uid,observation,reconciled=False):
        category=action['category']
        receipt={'id':str(uuid4()),'plan_id':plan['id'],'category':category,'expected_sha256':self.manifest['artifacts'][category]['sha256'],
                 'observation':observation,'absent':True,'intent_request_id':action['id']}
        state['deleted'][category]=receipt;state['leases'].pop(category,None)
        plan['revision']+=1
        if reconciled:plan['state']='PAUSED'
        if all(key in state['deleted'] for key in plan['categories']):
            plan['state']='COMPLETED';inventory=self._inventory(state)
            plan['completed_proof']={'selected_absent':plan['categories'],'kept_sha256':digest({k:v for k,v in inventory.items() if v['present']}),
                                     'manifest_sha256':digest(self.manifest),'receipts_sha256':digest([state['deleted'][key] for key in plan['categories']])}
        self._event(state,'DELETE_RECEIPT',uid,plan['id'],receipt=receipt)
        response={'plan_id':plan['id'],'revision':plan['revision'],'state':plan['state'],'receipt':receipt,
                  'remaining':sum(key not in state['deleted'] for key in plan['categories'])}
        action.update(status='DONE',response=response);self._save(state)
        self.fault('after_receipt',category)
        return deepcopy(response)

    def execute_one(self,uid,plan_id,revision,request_id):
        request_id=str(UUID(str(request_id)));plan_id=str(UUID(plan_id));fingerprint=digest([uid,plan_id,revision])
        with self._locked() as state:
            self._actor(state,uid,True);plan=state['plans'][plan_id];old=state['requests'].get(request_id)
            if old:
                if old['fingerprint']!=fingerprint:raise FixtureError('REQUEST_CONFLICT')
                if old['status'] in {'DONE','ABORTED'}:return deepcopy(old['response'])
                action=old
            else:
                self._revision(revision,plan['revision'])
                if len(state['requests'])>=200 or len(state['events'])>=990:raise FixtureError('EXECUTION_LIMIT')
                if any(a['status']=='PENDING' and a['plan_id']==plan_id for a in state['requests'].values()):raise FixtureError('PENDING_INTENT_MUST_RESUME')
                remaining=[key for key in plan['categories'] if key not in state['deleted']]
                if not remaining:raise FixtureError('PLAN_TERMINAL')
                action={'id':request_id,'plan_id':plan_id,'category':remaining[0],'fingerprint':fingerprint,'status':'PENDING'}
            self._execution_guard(state,uid,plan);inventory=self._inventory(state);category=action['category']
            if state['leases'].get(category)!=plan_id:raise FixtureError('ARTIFACT_LEASE_LOST')
            if not old:
                state['requests'][request_id]=action;plan.update(state='RUNNING',revision=plan['revision']+1)
                self._event(state,'DELETE_INTENT',uid,plan_id,category=category,request_id=request_id,expected_sha256=inventory[category]['sha256'])
                self._save(state)
            self.fault('after_intent',category)
            path=self._path(category)
            if path.exists():
                # Re-check immediately before unlink; all supported writers use this case lock.
                self._inventory(state);self.fault('before_unlink',category);path.unlink();self.fault('after_unlink',category)
                observation='REMOVED_IN_THIS_STEP'
            else:observation='ABSENT_AFTER_RECORDED_INTENT'
            return self._finish(state,plan,action,uid,observation)

    def reconcile(self,uid,plan_id,request_id):
        """Read-only filesystem reconciliation; never unlinks, even with an active hold."""
        with self._locked() as state:
            self._actor(state,uid,True);plan=state['plans'][str(UUID(plan_id))];action=state['requests'][str(UUID(str(request_id)))]
            if action['plan_id']!=plan['id']:raise FixtureError('REQUEST_CONFLICT')
            if action['status']!='PENDING':return deepcopy(action['response'])
            inventory=self._inventory(state);category=action['category']
            if not inventory[category]['present']:return self._finish(state,plan,action,uid,'ABSENT_AFTER_RECORDED_INTENT',True)
            plan.update(state='PAUSED',revision=plan['revision']+1)
            action.update(status='ABORTED',response={'plan_id':plan['id'],'revision':plan['revision'],'state':'INTENT_ABORTED','no_file_removed':True})
            self._event(state,'INTENT_ABORTED',uid,plan['id'],request_id=action['id']);self._save(state)
            return deepcopy(action['response'])

    def withdraw(self,uid,plan_id,revision):
        with self._locked() as state:
            self._owner_or_admin(state,uid);plan=state['plans'][str(UUID(plan_id))]
            self._revision(revision,plan['revision'])
            if any(a['plan_id']==plan['id'] and a['status']=='PENDING' for a in state['requests'].values()):raise FixtureError('RECONCILE_PENDING_INTENT_FIRST')
            if plan['state']=='COMPLETED':raise FixtureError('PLAN_TERMINAL')
            plan.update(state='WITHDRAWN',revision=plan['revision']+1)
            for key in plan['categories']:
                if state['leases'].get(key)==plan['id']:state['leases'].pop(key)
            self._event(state,'WITHDRAW',uid,plan['id']);self._save(state);return deepcopy(plan)

    def get(self,uid,plan_id):
        with self._locked() as state:
            self._owner_or_admin(state,uid)
            plan=deepcopy(state['plans'][str(UUID(plan_id))])
            plan['pending_intents']=[{'request_id':a['id'],'category':a['category']} for a in state['requests'].values() if a['plan_id']==plan['id'] and a['status']=='PENDING']
            plan['completed_categories']=[key for key in plan['categories'] if key in state['deleted']]
            return plan

    def audit(self,uid):
        with self._locked() as state:
            self._owner_or_admin(state,uid)
            return deepcopy(state['events'])

    def read_artifact(self,uid,category):
        if category not in PATHS:raise FixtureError('INVALID_SELECTION')
        with self._locked() as state:
            self._owner_or_admin(state,uid)
            path=self._path(category)
            if category in state['deleted'] or not path.is_file():raise FixtureError('ARTIFACT_UNAVAILABLE')
            value=path.read_bytes()
            if value!=self.expected[category]:raise FixtureError('ARTIFACT_CHANGED')
            return value

    def export_review(self,uid,format):
        if format not in {'txt','csv','json'}:raise FixtureError('INVALID_FORMAT')
        return export_transcript(json.loads(self.read_artifact(uid,'reviewed_transcript')),format)


@contextmanager
def disposable_fixture(clock=time.time):
    """Only constructor: fresh OS temporary directory and built-in public payloads."""
    temporary=tempfile.TemporaryDirectory(prefix=PREFIX);root=Path(temporary.name).resolve()
    assert root.parent==Path(tempfile.gettempdir()).resolve() and root.name.startswith(PREFIX)
    try:
        control=root/'control';control.mkdir(mode=0o700)
        artifacts=public_artifacts()
        for category,body in artifacts.items():
            path=root/PATHS[category];path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);path.write_bytes(body)
        manifest={'id':str(uuid4()),'purpose':PURPOSE,'app_env':'test','auth_mode':'mock','created_ms':int(clock()*1000),
                  'root_sha256':digest(str(root)),'artifacts':{key:{'path':PATHS[key],'bytes':len(body),'sha256':content_hash(body)} for key,body in artifacts.items()}}
        (control/'fixture.json').write_bytes(encoded(manifest));(control/'lock').write_bytes(b'0')
        state={'fixture_id':manifest['id'],'principals':{OWNER:{'approved':True,'role':'researcher'},ADMIN:{'approved':True,'role':'admin'},OTHER:{'approved':True,'role':'researcher'}},
               'policy':{'revision':0,'days':{key:None for key in CATEGORIES},'authority':'','automatic_execution':False},'hold':{'revision':0,'active':False},
               'plans':{},'requests':{},'leases':{},'deleted':{},'events':[]}
        (control/'state.json').write_bytes(encoded({'payload':state,'sha256':digest(state)}))
        yield FixtureRetention(root,clock=clock)
    finally:
        # Verify the exact generated target before TemporaryDirectory's recursive cleanup.
        _plain(root)
        if root.parent!=Path(tempfile.gettempdir()).resolve() or not root.name.startswith(PREFIX):raise FixtureError('UNSAFE_FIXTURE_CLEANUP')
        temporary.cleanup()
