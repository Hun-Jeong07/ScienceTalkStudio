"""Explicit manual timing. Confirmed server intervals are measurements, not efficacy evidence."""
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import time
from uuid import UUID, uuid5, NAMESPACE_URL
from fastapi import HTTPException
from app.repositories.retention import RetentionRepository

CONDITIONS = ('cloudflare', 'google', 'openrouter', 'consensus', 'assisted_review')
MAX_GAP_MS = 90000


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


class StudyTiming:
    def __init__(self, repo, jobs, operations, clock=time.time):
        self.repo=RetentionRepository(repo); self.jobs=jobs; self.operations=operations; self.clock=clock

    def milliseconds(self):
        value=self.clock()
        if type(value) not in {int,float} or not math.isfinite(value) or not 0 < value < 253402300799:
            raise HTTPException(503,'서버 시각을 확인할 수 없습니다.')
        return int(value*1000)

    @staticmethod
    def stamp(value): return datetime.fromtimestamp(value/1000,timezone.utc).isoformat()

    @staticmethod
    def paths(pid,jid,rid):
        try: pid,jid,rid=(str(UUID(v)) for v in (pid,jid,rid))
        except (ValueError,TypeError): raise HTTPException(404,'측정 기록을 찾을 수 없습니다.') from None
        base=f'projects/{pid}/jobs/{jid}/runs/{rid}'
        return 'projects/'+pid,base,base+'/study_sessions'

    @staticmethod
    def pointer(uid): return 'users/'+uid+'/study_state/active'

    @staticmethod
    def profile(row,creator=False):
        roles={'admin','researcher'} if creator else {'admin','researcher','collaborator'}
        if not row or row.get('approved') is not True or row.get('role') not in roles:
            raise HTTPException(403,'승인된 사용자 권한이 필요합니다.')

    def authorize(self,pid,user,write=False,active_project=False):
        profile=self.repo.get('users/'+user.uid); self.profile(profile)
        project=self.jobs.projects.get_project(user.uid,pid)
        if write:
            if project['owner_uid']!=user.uid: raise HTTPException(404,'측정 기록을 찾을 수 없습니다.')
            self.profile(profile,True)
        if active_project and project.get('archived'): raise HTTPException(409,'보관한 프로젝트에서는 새 측정을 시작하지 않습니다.')
        return project

    @staticmethod
    def available(run):
        succeeded=[p for p in ('cloudflare','google','openrouter') if run.get('providers',{}).get(p,{}).get('status')=='SUCCEEDED']
        return [p for p in CONDITIONS if p in succeeded or p=='consensus' and len(succeeded)>=2 or p=='assisted_review' and 'cloudflare' in succeeded]

    def public(self,row,own_only=False):
        if not row: return None
        result={k:v for k,v in row.items() if k not in {'creation_fingerprint','last_seen_ms','started_ms','updated_ms','finished_ms'}}
        result['needs_confirmation']=row['state']=='RUNNING' and (self.milliseconds()-row['last_seen_ms']>MAX_GAP_MS or self.milliseconds()<row['last_seen_ms'])
        result['measurement']='manual_server_confirmed_intervals'
        if own_only:
            for key in ('reference','owner_name','last_reason'): result.pop(key,None)
        return result

    def own_active(self,user):
        self.profile(self.repo.get('users/'+user.uid))
        pointer=self.repo.get(self.pointer(user.uid)) or {}; path=pointer.get('path')
        if not path: return None
        self.validate_session_path(path)
        row=self.repo.get(path)
        if not row: return None
        if row.get('owner_uid')!=user.uid: raise HTTPException(409,'측정 소유 정보를 확인할 수 없습니다.')
        if row['state']!='RUNNING': return None
        # Own timer metadata may be paused even if its former project access was revoked.
        return self.public(row,True)

    @staticmethod
    def validate_session_path(path):
        if not isinstance(path,str) or not re.fullmatch(r'projects/[a-f0-9-]{36}/jobs/[a-f0-9-]{36}/runs/[a-f0-9-]{36}/study_sessions/[a-f0-9-]{36}',path):
            raise HTTPException(409,'측정 참조를 확인할 수 없습니다.')

    def listing(self,pid,jid,rid,user,cursor=''):
        project=self.authorize(pid,user); _,base,prefix=self.paths(pid,jid,rid)
        run=self.repo.get(base)
        if not run: raise HTTPException(404,'전사 실행을 찾을 수 없습니다.')
        kind='study-sessions:'+prefix; after=self.operations.decode_cursor(cursor,kind,user.uid)
        rows=self.repo.list(prefix,after or '',20)
        return {'items':[self.public(row) for _,row in rows[:20]],
                'next_cursor':self.operations.encode_cursor(kind,rows[19][0],user.uid) if len(rows)>20 else None,
                'can_measure':project['owner_uid']==user.uid and user.role in {'admin','researcher'} and not project.get('archived'),
                'can_manage':project['owner_uid']==user.uid and user.role in {'admin','researcher'},
                'available_conditions':self.available(run),'own_active':self.own_active(user),
                'heartbeat_seconds':30,'maximum_gap_seconds':MAX_GAP_MS//1000}

    def start(self,pid,jid,rid,payload,user):
        self.authorize(pid,user,True,True); project,base,prefix=self.paths(pid,jid,rid)
        sid=str(uuid5(NAMESPACE_URL,f'study:v1:{pid}:{jid}:{rid}:{user.uid}:{payload.request_id}'))
        path=prefix+'/'+sid; job_path=base.rsplit('/runs/',1)[0]; pointer=self.pointer(user.uid); observed=self.repo.get(pointer) or {}; old_path=observed.get('path')
        if old_path: self.validate_session_path(old_path)
        fingerprint=digest({'condition':payload.condition,'uid':user.uid})
        clock=self.milliseconds(); event_path=path+'/events/'+str(payload.request_id)
        def change(rows):
            p=rows[project]; profile=rows['users/'+user.uid]; run=rows[base]; row=rows[path]; active=rows[pointer] or {}
            self.profile(profile,True)
            if not p or p['owner_uid']!=user.uid: raise HTTPException(404,'측정 기록을 찾을 수 없습니다.')
            if row:
                if row['creation_fingerprint']!=fingerprint or row['owner_uid']!=user.uid: raise HTTPException(409,'같은 측정 요청 ID의 내용이 다릅니다.')
                return self.public(row),[]
            if p.get('archived'): raise HTTPException(409,'보관한 프로젝트에서는 새 측정을 시작하지 않습니다.')
            if active.get('path')!=old_path: raise HTTPException(409,'다른 측정 상태가 바뀌었습니다. 다시 불러오세요.')
            old=rows.get(old_path) if old_path else None
            if old and (old.get('owner_uid')!=user.uid or old['state']=='RUNNING'):
                raise HTTPException(409,'진행 중인 측정을 먼저 일시정지하세요.')
            if not run or run.get('status') in {'QUEUED','RUNNING'} or payload.condition not in self.available(run):
                raise HTTPException(409,'완료된 제공자 결과가 있는 조건만 측정할 수 있습니다.')
            if not rows[job_path] or rows[job_path]['sha256']!=run['source_sha256']: raise HTTPException(409,'녹음과 전사 실행의 원본 참조가 다릅니다.')
            row={'id':sid,'project_id':pid,'job_id':jid,'run_id':rid,'owner_uid':user.uid,'owner_name':profile['display_name'],
                 'condition':payload.condition,'state':'RUNNING','revision':1,'active_ms':0,'excluded_gap_ms':0,'interruption_count':0,
                 'started_at':self.stamp(clock),'updated_at':self.stamp(clock),'started_ms':clock,'updated_ms':clock,'last_seen_ms':clock,
                 'reference':{'mode':run['mode'],'source_sha256':run['source_sha256'],
                              'result_hashes':{p:s['result_sha256'] for p,s in run['providers'].items() if s['status']=='SUCCEEDED'},
                              'run_revision':run['revision']},'creation_fingerprint':fingerprint}
            event={'id':str(payload.request_id),'session_id':sid,'action':'start','actor_uid':user.uid,'created_at':self.stamp(clock),
                   'fingerprint':fingerprint,'before_revision':0,'after_revision':1,'credited_ms':0,'excluded_gap_ms':0,'reason':''}
            return self.public(row),[(path,row,True),(pointer,{'path':path},False),(event_path,event,True)]
        paths=['users/'+user.uid,project,job_path,base,path,pointer,event_path]+([old_path] if old_path else [])
        return self.repo.atomic(paths,change)

    def change(self,pid,jid,rid,sid,payload,user,own_pause=False):
        project,base,prefix=self.paths(pid,jid,rid); path=prefix+'/'+str(UUID(sid)); pointer=self.pointer(user.uid)
        if not own_pause: self.authorize(pid,user,True)
        event_path=path+'/events/'+str(payload.request_id); clock=self.milliseconds()
        fingerprint=digest(payload.model_dump(mode='json',exclude={'request_id'}))
        def mutate(rows):
            profile=rows['users/'+user.uid]; row=rows[path]; p=rows[project]; active=rows[pointer] or {}
            self.profile(profile,not own_pause)
            if not row or row.get('owner_uid')!=user.uid or not own_pause and (not p or p['owner_uid']!=user.uid):
                raise HTTPException(404,'측정 기록을 찾을 수 없습니다.')
            old=rows[event_path]
            if old:
                if old['fingerprint']!=fingerprint or old['actor_uid']!=user.uid: raise HTTPException(409,'같은 측정 요청 ID의 내용이 다릅니다.')
                return self.public(row,own_pause),[]
            if own_pause and (payload.action!='pause' or active.get('path')!=path): raise HTTPException(409,'진행 중 측정이 바뀌었습니다.')
            if row['revision']!=payload.expected_revision: raise HTTPException(409,'다른 창에서 측정이 바뀌었습니다. 다시 불러오세요.')
            allowed={'heartbeat':{'RUNNING'},'pause':{'RUNNING'},'resume':{'PAUSED'},'finish':{'RUNNING','PAUSED'},
                     'exclude':{'RUNNING','PAUSED','COMPLETED'},'include':{'EXCLUDED'}}
            if row['state'] not in allowed[payload.action]: raise HTTPException(409,'현재 상태에서는 이 측정 작업을 할 수 없습니다.')
            if payload.action=='heartbeat' and active.get('path')!=path: raise HTTPException(409,'현재 진행 중 측정 참조가 다릅니다.')
            if clock<row['updated_ms']: raise HTTPException(409,'서버 시각이 이전 기록보다 이릅니다. 시간을 확인하세요.')
            credited=gap=0; state=row['state']
            if state=='RUNNING':
                delta=clock-row['last_seen_ms']
                if delta>MAX_GAP_MS: gap=delta; state='PAUSED'
                else: credited=delta
            if payload.action=='resume':
                if active.get('path') not in {None,path}: raise HTTPException(409,'진행 중인 다른 측정을 먼저 일시정지하세요.')
                if not p or p.get('archived') or not rows[base] or row['condition'] not in self.available(rows[base]):
                    raise HTTPException(409,'이 조건에서 측정을 이어갈 수 없습니다.')
                current=rows[base]; reference=row['reference']
                if (reference['source_sha256']!=current['source_sha256'] or reference['mode']!=current['mode']
                    or reference['result_hashes']!={p:s['result_sha256'] for p,s in current['providers'].items() if s['status']=='SUCCEEDED'}):
                    raise HTTPException(409,'전사 결과 참조가 바뀌었습니다. 새 측정으로 구분하세요.')
                state='RUNNING'
            elif payload.action=='pause': state='PAUSED'
            elif payload.action in {'finish','include'}: state='COMPLETED'
            elif payload.action=='exclude': state='EXCLUDED'
            after={**row,'state':state,'revision':row['revision']+1,'active_ms':row['active_ms']+credited,
                   'excluded_gap_ms':row['excluded_gap_ms']+gap,'interruption_count':row['interruption_count']+bool(gap),
                   'updated_ms':clock,'updated_at':self.stamp(clock),'last_seen_ms':clock if state=='RUNNING' else None,
                   'last_reason':payload.reason}
            if state in {'COMPLETED','EXCLUDED'} and not row.get('finished_at'): after.update(finished_ms=clock,finished_at=self.stamp(clock))
            event={'id':str(payload.request_id),'session_id':sid,'action':payload.action,'actor_uid':user.uid,'created_at':self.stamp(clock),
                   'fingerprint':fingerprint,'before_revision':row['revision'],'after_revision':after['revision'],
                   'credited_ms':credited,'excluded_gap_ms':gap,'reason':payload.reason,'state':state}
            updates=[(path,after,False),(event_path,event,True)]
            if state=='RUNNING' and active.get('path')!=path: updates.append((pointer,{'path':path},False))
            elif state!='RUNNING' and active.get('path')==path: updates.append((pointer,{'path':None},False))
            return self.public(after,own_pause),updates
        return self.repo.atomic(['users/'+user.uid,project,base,path,pointer,event_path],mutate)

    def history(self,pid,jid,rid,sid,user,cursor=''):
        self.authorize(pid,user); _,_,prefix=self.paths(pid,jid,rid); prefix+='/'+str(UUID(sid))
        if not self.repo.get(prefix): raise HTTPException(404,'측정 기록을 찾을 수 없습니다.')
        kind='study-history:'+prefix; after=self.operations.decode_cursor(cursor,kind,user.uid)
        event_prefix=prefix+'/events'; revision=0
        if after:
            if after.rsplit('/',1)[0]!=event_prefix: raise HTTPException(422,'측정 이력 커서 범위가 다릅니다.')
            anchor=self.repo.get(after)
            if not anchor or type(anchor.get('after_revision')) is not int: raise HTTPException(409,'이력 위치가 바뀌었습니다. 다시 불러오세요.')
            revision=anchor['after_revision']
        if hasattr(self.repo.repo,'db'):
            query=self.repo.repo.db.collection(event_prefix).order_by('after_revision')
            if after: query=query.start_after({'after_revision':revision})
            rows=[(d.reference.path,d.to_dict()) for d in query.limit(51).stream()]
        else:
            with self.repo.repo.lock:
                docs=self.repo.repo.read().get('retention_documents',{})
                rows=[(p,v) for p,v in docs.items() if p.rsplit('/',1)[0]==event_prefix]
                if any(type(v.get('after_revision')) is not int for _,v in rows): raise HTTPException(503,'측정 이력 버전을 확인할 수 없습니다.')
                rows=sorted(((p,v) for p,v in rows if v['after_revision']>revision),key=lambda item:(item[1]['after_revision'],item[0]))[:51]
        return {'items':[{k:v for k,v in e.items() if k!='fingerprint'} for _,e in rows[:50]],
                'next_cursor':self.operations.encode_cursor(kind,rows[49][0],user.uid) if len(rows)>50 else None}
