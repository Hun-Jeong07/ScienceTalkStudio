"""Lifecycle policy, bounded impact previews and audited requests. No artifact deletion."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import time
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from app.repositories.retention import RetentionRepository
from app.schemas.models import now
from app.schemas.retention import CATEGORIES, RetentionPolicy

POLICY = 'operational_settings/retention'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, default=str).encode()).hexdigest()


def public(row):
    if isinstance(row,list): return [public(v) for v in row]
    if isinstance(row,dict): return {k:public(v) for k,v in row.items() if k not in {'fingerprint','creation_fingerprint'}}
    return row


class RetentionService:
    def __init__(self, repo, jobs, operations, clock=time.time):
        self.repo=RetentionRepository(repo); self.jobs=jobs; self.operations=operations; self.clock=clock
        self.key=hashlib.sha256(b'retention-v1:'+operations.cursor_key).digest()

    @staticmethod
    def paths(pid,jid):
        try: pid,jid=str(UUID(pid)),str(UUID(jid))
        except (ValueError,TypeError): raise HTTPException(404,'작업을 찾을 수 없습니다.') from None
        base=f'projects/{pid}/jobs/{jid}'
        return f'projects/{pid}',base,base+'/retention/control'

    @staticmethod
    def profile(row, admin=False):
        if not row or row.get('approved') is not True or row.get('role') not in ({'admin'} if admin else {'admin','researcher'}):
            raise HTTPException(403,'관리자 권한이 필요합니다.' if admin else '승인된 소유자 권한이 필요합니다.')

    @staticmethod
    def owner(profile,project,job,uid):
        if not project or not job or project.get('owner_uid')!=uid:
            raise HTTPException(404,'작업을 찾을 수 없습니다.')
        RetentionService.profile(profile)

    def authorize(self,pid,jid,actor):
        project,job,_=self.paths(pid,jid)
        self.owner(self.repo.get('users/'+actor.uid),self.repo.get(project),self.repo.get(job),actor.uid)

    @staticmethod
    def policy_value(row):
        try:
            if row and (type(row.get('revision')) is not int or row['revision']<1): raise ValueError()
            value=RetentionPolicy.model_validate(row['policy']) if row else RetentionPolicy()
        except (ValidationError,KeyError,TypeError,ValueError): raise HTTPException(503,'보존 정책을 확인할 수 없습니다.') from None
        return {'revision':(row or {}).get('revision',0),'policy':value.model_dump(),
                'updated_at':(row or {}).get('created_at'),'execution_available':False}

    @staticmethod
    def hold_value(row):
        if row is None: return {'revision':0,'active':False}
        if type(row.get('revision')) is not int or row['revision']<1 or type(row.get('active')) is not bool:
            raise HTTPException(503,'보존 보호 설정을 확인할 수 없습니다.')
        return row

    def policy(self): return self.policy_value(self.repo.get(POLICY))

    def save_policy(self,payload,actor):
        event_path=POLICY+'/events/'+str(payload.request_id)
        event={'request_id':str(payload.request_id),'revision':payload.expected_revision+1,'parent_revision':payload.expected_revision,
               'policy':payload.policy.model_dump(),'reason':payload.reason,'actor_uid':actor.uid,'created_at':now()}
        event['fingerprint']=digest({k:v for k,v in event.items() if k not in {'request_id','created_at','revision'}})
        def change(rows):
            self.profile(rows['users/'+actor.uid],True)
            old=rows[event_path]
            if old:
                if old['fingerprint']!=event['fingerprint'] or old['actor_uid']!=actor.uid: raise HTTPException(409,'같은 요청 ID의 내용이 다릅니다.')
                return self.policy_value(old),[]
            current=self.policy_value(rows[POLICY])
            if current['revision']!=payload.expected_revision: raise HTTPException(409,'보존 정책이 바뀌었습니다. 다시 불러오세요.')
            return self.policy_value(event),[(event_path,event,True),(POLICY,event,False)]
        return self.repo.atomic(['users/'+actor.uid,POLICY,event_path],change)

    def history(self,actor,cursor='',pid=None,jid=None):
        prefix=POLICY+'/events'
        if pid:
            self.authorize(pid,jid,actor); prefix=self.paths(pid,jid)[2]+'/events'
        else: self.profile(self.repo.get('users/'+actor.uid),True)
        kind='retention-history:'+prefix
        after=self.operations.decode_cursor(cursor,kind,actor.uid)
        rows=self.repo.list(prefix,after or '',20)
        return {'items':[public(v) for _,v in rows[:20]],'next_cursor':self.operations.encode_cursor(kind,rows[19][0],actor.uid) if len(rows)>20 else None}

    def set_hold(self,pid,jid,payload,actor):
        project,job,control=self.paths(pid,jid); event_path=control+'/events/'+str(payload.request_id)
        event={'request_id':str(payload.request_id),'revision':payload.expected_revision+1,'active':payload.active,
               'reason':payload.reason,'actor_uid':actor.uid,'created_at':now()}
        event['fingerprint']=digest({'expected_revision':payload.expected_revision,'active':payload.active,'reason':payload.reason})
        def change(rows):
            self.owner(rows['users/'+actor.uid],rows[project],rows[job],actor.uid)
            old=rows[event_path]
            if old:
                if old['fingerprint']!=event['fingerprint'] or old['actor_uid']!=actor.uid: raise HTTPException(409,'같은 요청 ID의 내용이 다릅니다.')
                return public(old),[]
            if (rows[control] or {}).get('revision',0)!=payload.expected_revision: raise HTTPException(409,'보존 보호 설정이 바뀌었습니다.')
            return public(event),[(event_path,event,True),(control,event,False)]
        return self.repo.atomic(['users/'+actor.uid,project,job,control,event_path],change)

    def sign(self,data):
        body=base64.urlsafe_b64encode(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).decode().rstrip('=')
        return body+'.'+hmac.new(self.key,body.encode(),hashlib.sha256).hexdigest()

    def verify(self,token,actor,purpose):
        try:
            body,signature=token.rsplit('.',1)
            if not hmac.compare_digest(signature,hmac.new(self.key,body.encode(),hashlib.sha256).hexdigest()): raise ValueError()
            data=json.loads(base64.urlsafe_b64decode(body+'='*(-len(body)%4)))
            if data['uid']!=actor.uid or data['purpose']!=purpose or type(data['expires']) is not int or data['expires']<self.clock(): raise ValueError()
            return data
        except (AttributeError,KeyError,TypeError,ValueError,UnicodeError): raise HTTPException(409,'미리보기가 만료되었거나 다릅니다. 다시 확인하세요.') from None

    def inventory(self,pid,jid,categories):
        _,job_path,control_path=self.paths(pid,jid); job=self.repo.get(job_path)
        if not job: raise HTTPException(404,'작업을 찾을 수 없습니다.')
        policy=self.policy(); hold=self.hold_value(self.repo.get(control_path))
        runs,complete=self.repo.material(pid,jid)
        stats={k:{'local_files':0,'local_bytes':0,'metadata_records':0,'retention_days':policy['policy']['days'][k],
                  'due_at':None,'due':None} for k in CATEGORIES}; files=[]
        folder=self.jobs.storage.folder(jid); root=self.jobs.storage.root.resolve()
        if not folder.resolve().is_relative_to(root) or folder.is_symlink() or getattr(folder,'is_junction',lambda:False)():
            raise HTTPException(409,'이 서버의 자료 경로를 확인할 수 없습니다.')
        def collect(path,kind):
            nonlocal complete
            if len(files)>=3000: complete=False; return
            if path.is_symlink() or getattr(path,'is_junction',lambda:False)(): raise HTTPException(409,'자료 경로에 연결 파일이 있습니다.')
            if not path.is_file(): return
            value=path.stat(); stats[kind]['local_files']+=1; stats[kind]['local_bytes']+=value.st_size
            files.append((str(path.relative_to(folder)),value.st_size,value.st_mtime_ns,kind))
        try:
            for i,path in enumerate(folder.iterdir()):
                if i>=3100: complete=False; break
                if path.name=='original.audio': collect(path,'original_audio')
                elif path.suffix in {'.part','.wav','.pcm'} or path.name in {'assembling.audio','original.pending'} or path.name.startswith(('waveform-','speech-','coverage-','rms-','sound-')):
                    collect(path,'temporary_audio')
            run_folder=folder/'runs'
            if run_folder.exists():
                if run_folder.is_symlink() or getattr(run_folder,'is_junction',lambda:False)(): raise HTTPException(409,'자료 경로에 연결 폴더가 있습니다.')
                for i,directory in enumerate(run_folder.iterdir()):
                    if i>=100: complete=False; break
                    if directory.is_symlink() or getattr(directory,'is_junction',lambda:False)(): raise HTTPException(409,'자료 경로에 연결 폴더가 있습니다.')
                    if not directory.is_dir(): continue
                    for j,path in enumerate(directory.iterdir()):
                        if j>=1000: complete=False; break
                        if path.name in {'cloudflare.json','google.json','openrouter.json'} or path.name.startswith('chunk-') and path.suffix=='.json': collect(path,'asr_original')
                        elif path.suffix in {'.wav','.pcm','.tmp'}: collect(path,'temporary_audio')
        except OSError: raise HTTPException(503,'로컬 자료 목록을 확인할 수 없습니다. 삭제하지 않았습니다.') from None
        for row in runs:
            stats['reviewed_transcript']['metadata_records']+=len(row['segments'])
            stats['edit_history']['metadata_records']+=len(row['edits'])+bool(row['structure'])
            stats['edit_history']['metadata_records']+=len(row.get('study_sessions',[]))+len(row.get('study_events',[]))+len(row.get('evaluation_reports',[]))+len(row.get('validation_reports',[]))+len(row.get('evaluation_evidence',[]))
        snapshots={sid:value for row in runs for sid,value in row.get('snapshots',[])}
        try:
            snapshot_folder=folder/'snapshots'
            if snapshot_folder.exists():
                if snapshot_folder.is_symlink() or getattr(snapshot_folder,'is_junction',lambda:False)(): raise HTTPException(409,'보존 자료 경로를 확인할 수 없습니다.')
                seen=set()
                for i,directory in enumerate(snapshot_folder.iterdir()):
                    if i>=2000: complete=False; break
                    if directory.is_symlink() or getattr(directory,'is_junction',lambda:False)(): raise HTTPException(409,'보존 자료 경로를 확인할 수 없습니다.')
                    if not directory.is_dir(): complete=False; continue
                    descriptor=snapshots.get(directory.name); seen.add(directory.name)
                    if not descriptor: complete=False
                    ready=descriptor and descriptor.get('state')=='READY'
                    for j,path in enumerate(directory.iterdir()):
                        if j>=20: complete=False; break
                        if path.name=='.lock': continue
                        kind={'transcript.json':'reviewed_transcript','history.json':'edit_history'}.get(path.name) if ready else None
                        collect(path,kind or 'temporary_audio')
                    if ready and any(not (directory/name).is_file() for name in ('transcript.json','history.json')): complete=False
                if any(v.get('state')=='READY' and k not in seen for k,v in snapshots.items()): complete=False
            elif any(v.get('state')=='READY' for v in snapshots.values()): complete=False
        except OSError: raise HTTPException(503,'보존 자료 목록을 확인할 수 없습니다.') from None
        if any(v.get('state') not in {'READY','PREPARING','CANCELLED'} for v in snapshots.values()): complete=False
        # A duration is an institutional choice; missing periods/dates stay explicitly unknown.
        anchors={'original_audio':job.get('created_at'),'temporary_audio':job.get('created_at'),
                 'asr_original':max((r['run'].get('completed_at') or '' for r in runs),default='') or None,
                 'reviewed_transcript':None,'edit_history':None}
        for kind in ('reviewed_transcript','edit_history'):
            source='segments' if kind=='reviewed_transcript' else 'edits'
            anchors[kind]=max((v.get('updated_at') or v.get('created_at') or '' for r in runs for _,v in r[source]),default='') or None
            anchors[kind]=max([anchors[kind] or '', *(v.get('captured_at') or '' for v in snapshots.values() if v.get('state')=='READY')]) or None
            if kind=='edit_history': anchors[kind]=max([anchors[kind] or '',*(v.get('updated_at') or v.get('created_at') or '' for r in runs for key in ('study_sessions','study_events','evaluation_reports','validation_reports','evaluation_evidence') for _,v in r.get(key,[]))]) or None
        temporary_times=[stamp for _,_,stamp,kind in files if kind=='temporary_audio']
        if temporary_times: anchors['temporary_audio']=datetime.fromtimestamp(max(temporary_times)/1_000_000_000,timezone.utc).isoformat()
        for kind,item in stats.items():
            item['anchor_at']=anchors[kind]
            if item['retention_days'] is not None and anchors[kind]:
                try:
                    date=datetime.fromisoformat(anchors[kind])
                    if date.tzinfo is None: raise ValueError()
                    due=date+timedelta(days=item['retention_days']); item.update(due_at=due.isoformat(),due=due.timestamp()<=self.clock())
                except (ValueError,TypeError,OverflowError): complete=False
        if (job.get('status') not in {'UPLOADING','VALIDATING','READY','FAILED','CANCELLED','EXPIRED'}
                or type(job.get('revision')) is not int or job['revision']<1
                or any(r['run'].get('status') not in {'QUEUED','RUNNING','SUCCEEDED','PARTIAL','FAILED','CANCELLED'}
                       or type(r['run'].get('revision')) is not int or r['run']['revision']<1 for r in runs)): complete=False
        active=job['status'] in {'UPLOADING','VALIDATING'} or any(r['run']['status'] in {'QUEUED','RUNNING'} for r in runs) or any(v.get('state')=='PREPARING' for v in snapshots.values())
        sessions=[v for r in runs for _,v in r.get('study_sessions',[])]
        if any(v.get('state') not in {'RUNNING','PAUSED','COMPLETED','EXCLUDED'} or type(v.get('revision')) is not int or v['revision']<1 for v in sessions):complete=False
        active=active or any(v.get('state')=='RUNNING' for v in sessions)
        revision={'policy':policy['revision'],'hold':hold['revision'],'job':job['revision']}
        fingerprint=digest({'job_revision':job['revision'],'runs':runs,'files':sorted(files),'revision':revision})
        return {'project_id':pid,'job_id':jid,'categories':list(categories),'artifacts':stats,'complete':complete,'active_work':active,'hold':public(hold),
                'policy_revision':policy['revision'],'job_revision':job['revision'],'fingerprint':fingerprint,
                'execution_available':False,'external_provider_copies':'unknown','scope':'this_server_and_project_metadata',
                'editor_depends_on_asr_original':True,'observed_at':now()}

    def preview(self,pid,jid,categories,actor,request_id=None):
        request=None
        if request_id:
            self.profile(self.repo.get('users/'+actor.uid),True)
            request=self.repo.get(self.paths(pid,jid)[1]+'/deletion_requests/'+request_id)
            if not request: raise HTTPException(404,'삭제 요청을 찾을 수 없습니다.')
            categories=request['categories']
        else: self.authorize(pid,jid,actor)
        with self.jobs.storage.lock(jid): result=self.inventory(pid,jid,categories)
        binding={k:result[k] for k in ('fingerprint','policy_revision','job_revision','categories')}
        binding.update(uid=actor.uid,pid=pid,jid=jid,hold_revision=result['hold']['revision'],
                       purpose='approval' if request else 'request',expires=int(self.clock())+600,
                       request_id=request_id,request_revision=request['revision'] if request else None)
        return {**result,'request_id':request_id,'request_revision':request['revision'] if request else None,'preview_token':self.sign(binding)}

    def requests(self,actor,cursor='',pid=None,jid=None):
        if pid: self.authorize(pid,jid,actor)
        else: self.profile(self.repo.get('users/'+actor.uid),True)
        kind=f'retention-requests:{pid or "admin"}:{jid or ""}'; after=self.operations.decode_cursor(cursor,kind,actor.uid)
        prefix=self.paths(pid,jid)[1]+'/deletion_requests' if pid else ''
        rows=self.repo.list(prefix,after or '',20,group=not bool(pid))
        return {'items':[public(v) for _,v in rows[:20]],'next_cursor':self.operations.encode_cursor(kind,rows[19][0],actor.uid) if len(rows)>20 else None}

    def state(self,pid,jid,actor):
        self.authorize(pid,jid,actor); control=self.paths(pid,jid)[2]
        return {'project_id':pid,'job_id':jid,'policy':self.policy(),'hold':public(self.hold_value(self.repo.get(control))),
                'execution_available':False,**self.requests(actor,pid=pid,jid=jid)}

    def create_request(self,pid,jid,payload,actor):
        self.authorize(pid,jid,actor); project,job,control=self.paths(pid,jid)
        path=job+'/deletion_requests/'+str(payload.request_id); event_path=path+'/events/'+str(payload.request_id)
        contents={'categories':payload.categories,'reason':payload.reason,'reference':payload.reference,'requester_uid':actor.uid}
        fingerprint=digest(contents); previous=self.repo.get(path)
        if previous:
            if previous['creation_fingerprint']!=fingerprint: raise HTTPException(409,'같은 요청 ID의 내용이 다릅니다.')
            return public(previous)
        token=self.verify(payload.preview_token,actor,'request')
        with self.jobs.storage.lock(jid): current=self.inventory(pid,jid,payload.categories)
        if any(token.get(k)!=v for k,v in {'pid':pid,'jid':jid,'categories':payload.categories,'fingerprint':current['fingerprint']}.items()):
            raise HTTPException(409,'자료 또는 선택이 바뀌었습니다. 미리보기를 다시 확인하세요.')
        row={'id':str(payload.request_id),'project_id':pid,'job_id':jid,**contents,'status':'REQUESTED','revision':1,
             'creation_fingerprint':fingerprint,'approval_scope':'metadata_review_only','created_at':now(),'updated_at':now(),'preview_fingerprint':current['fingerprint'],
             'policy_revision':current['policy_revision'],'hold_revision':current['hold']['revision'],'execution_available':False}
        def change(rows):
            self.owner(rows['users/'+actor.uid],rows[project],rows[job],actor.uid)
            if rows[path]:
                if rows[path]['creation_fingerprint']!=fingerprint: raise HTTPException(409,'같은 요청 ID의 내용이 다릅니다.')
                return public(rows[path]),[]
            if ((rows[control] or {}).get('revision',0)!=current['hold']['revision'] or self.policy_value(rows[POLICY])['revision']!=current['policy_revision']
                    or rows[job]['revision']!=current['job_revision']): raise HTTPException(409,'보존 설정 또는 자료가 바뀌었습니다.')
            event={**row,'action':'request','actor_uid':actor.uid}
            return public(row),[(path,row,True),(event_path,event,True)]
        return self.repo.atomic(['users/'+actor.uid,project,job,control,POLICY,path],change)

    def decide(self,pid,jid,rid,payload,actor):
        project,job,control=self.paths(pid,jid); path=job+'/deletion_requests/'+rid; event_path=path+'/events/'+str(payload.request_id)
        request=self.repo.get(path)
        if not request: raise HTTPException(404,'삭제 요청을 찾을 수 없습니다.')
        fingerprint=digest(payload.model_dump(mode='json',exclude={'request_id','preview_token'})); current=None
        previous=self.repo.get(event_path)
        if payload.action=='approve' and not previous:
            self.profile(self.repo.get('users/'+actor.uid),True)
            token=self.verify(payload.preview_token,actor,'approval')
            with self.jobs.storage.lock(jid): current=self.inventory(pid,jid,request['categories'])
            if any(token.get(k)!=v for k,v in {'pid':pid,'jid':jid,'request_id':rid,'request_revision':request['revision'],'fingerprint':current['fingerprint']}.items()):
                raise HTTPException(409,'미리보기 또는 요청이 바뀌었습니다.')
            if current['hold'].get('active') or current['active_work'] or not current['complete']:
                raise HTTPException(409,'보존 보호·진행 작업·불완전 목록을 먼저 확인하세요.')
        def change(rows):
            if payload.action=='withdraw': self.owner(rows['users/'+actor.uid],rows[project],rows[job],actor.uid)
            else: self.profile(rows['users/'+actor.uid],True)
            row=rows[path]; old=rows[event_path]
            if old:
                if old['actor_uid']!=actor.uid or old.get('fingerprint')!=fingerprint: raise HTTPException(409,'같은 요청 ID의 내용이 다릅니다.')
                return public(old['after']),[]
            if not row or row['revision']!=payload.expected_revision: raise HTTPException(409,'삭제 요청 상태가 바뀌었습니다.')
            if payload.action=='withdraw' and row['requester_uid']!=actor.uid: raise HTTPException(403,'요청자만 철회할 수 있습니다.')
            if row['status'] not in ({'REQUESTED'} if payload.action=='approve' else {'REQUESTED','APPROVED'}): raise HTTPException(409,'이미 종료된 삭제 요청입니다.')
            if current:
                self.owner(rows['users/'+request['requester_uid']],rows[project],rows[job],request['requester_uid'])
                if ((rows[control] or {}).get('revision',0)!=current['hold']['revision'] or (rows[control] or {}).get('active')
                        or self.policy_value(rows[POLICY])['revision']!=current['policy_revision'] or rows[job]['revision']!=current['job_revision']):
                    raise HTTPException(409,'승인 중 보존 설정 또는 자료가 바뀌었습니다.')
            after={**row,'status':{'approve':'APPROVED','reject':'REJECTED','withdraw':'WITHDRAWN'}[payload.action],
                   'revision':row['revision']+1,'updated_at':now(),'decision_reason':payload.reason,'decision_actor_uid':actor.uid}
            if current: after['approved_preview']={**{k:current[k] for k in ('fingerprint','policy_revision','job_revision','artifacts','observed_at')},'hold_revision':current['hold']['revision']}
            event={'request_id':str(payload.request_id),'actor_uid':actor.uid,'action':payload.action,'fingerprint':fingerprint,
                   'created_at':now(),'reason':payload.reason,'before_status':row['status'],'after':after}
            return public(after),[(path,after,False),(event_path,event,True)]
        return self.repo.atomic(['users/'+actor.uid,'users/'+request['requester_uid'],project,job,control,POLICY,path,event_path],change)

    def request_history(self,pid,jid,rid,actor,admin=False):
        if admin: self.profile(self.repo.get('users/'+actor.uid),True)
        else: self.authorize(pid,jid,actor)
        path=self.paths(pid,jid)[1]+'/deletion_requests/'+rid
        if not self.repo.get(path): raise HTTPException(404,'삭제 요청을 찾을 수 없습니다.')
        rows=self.repo.list(path+'/events',limit=50)
        return {'items':[public(v) for _,v in rows[:50]],'truncated':len(rows)>50}
