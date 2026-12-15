"""Immutable reviewed transcript/history artifacts, independent of live ASR reads."""
import hashlib
import io
import json
import os
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL
import zipfile
from fastapi import HTTPException
from app.repositories.snapshots import SnapshotRepository, MAX_BYTES, pack
from app.schemas.models import now
from app.services.audio_storage import file_lock
from app.services.export import export_transcript
from app.services.review_metrics import review_metrics
from app.services.review_source import review_source_hash


def sha(data): return hashlib.sha256(data).hexdigest()


class SnapshotService:
    def __init__(self, review, operations):
        self.review = review; self.jobs = review.jobs; self.storage = self.jobs.storage
        self.repo = SnapshotRepository(review); self.operations = operations

    @staticmethod
    def prefix(pid, jid, rid):
        try: pid, jid, rid = (str(UUID(v)) for v in (pid, jid, rid))
        except (ValueError, TypeError): raise HTTPException(404, '보존본을 찾을 수 없습니다.') from None
        return f'projects/{pid}/jobs/{jid}/runs/{rid}/snapshots'

    def authorize(self, pid, user, owner=False):
        profile = self.repo.get('users/'+user.uid)
        if not profile or profile.get('approved') is not True or profile.get('role') not in {'admin','researcher','collaborator'}:
            raise HTTPException(403, '승인된 사용자 권한이 필요합니다.')
        project = self.jobs.projects.get_project(user.uid, pid)
        if owner and (project['owner_uid'] != user.uid or profile['role'] not in {'admin','researcher'}):
            raise HTTPException(404, '보존본을 찾을 수 없습니다.')
        return project

    def public(self, row, user):
        fields = ('id','project_id','job_id','run_id','owner_uid','label','state','revision','created_at','captured_at','ready_at',
                  'cancelled_at','source_sha256','result_sha256','structure_revision','segment_count','history_count',
                  'transcript_sha256','history_sha256','transcript_bytes','history_bytes','capture_digest')
        value = {k:row[k] for k in fields if k in row}
        value.update(read_only=True, contains_normalized_asr_references=True,
                     can_resume=row['state']=='PREPARING' and row['owner_uid']==user.uid)
        return value

    @staticmethod
    def verify_history(originals, metadata, saved, events, result_hash):
        transitions = {}; births = set(); structures = []
        for event in events:
            if event.get('source_result_sha256') != result_hash: raise HTTPException(409, '이력의 원본 참조가 다릅니다.')
            if event.get('operation'):
                structures.append(event['after_structure_revision'])
                for part in event['before_segments']: transitions.setdefault(part['id'], set()).add(part['revision']+1)
                after = event['after_segments']
            else:
                if event['before']['id'] != event['after']['id'] or event['before']['revision']+1 != event['after']['revision']:
                    raise HTTPException(409, '수정 이력의 버전 연결이 다릅니다.')
                after = [event['after']]
            for part in after:
                if part['revision'] == 1: births.add(part['id'])
                else: transitions.setdefault(part['id'], set()).add(part['revision'])
        revision = metadata.get('revision', 0)
        if type(revision) is not int or not 0 <= revision <= 5000 or sorted(structures) != list(range(1, revision+1)):
            raise HTTPException(409, '발화 구성 이력이 누락되었거나 다릅니다.')
        source = {s['id'] for s in originals}
        for key in source | set(saved) | set(transitions) | births:
            row = saved.get(key); current = row.get('revision', 1) if row else 1; changes = transitions.get(key, set())
            if (key not in source and (not row or not row.get('created_base') or key not in births)
                    or type(current) is not int or current<1 or len(changes)!=current-1
                    or changes and (min(changes)!=2 or max(changes)!=current)):
                raise HTTPException(409, '발화 수정 이력의 버전을 확인할 수 없습니다.')

    def build(self, pid, jid, rid, payload, user, sid, captured_at):
        project, job, run, canonical, originals = self.review.source(pid, jid, rid, user)
        if project['owner_uid'] != user.uid: raise HTTPException(404, '보존본을 찾을 수 없습니다.')
        metadata, saved, events = self.repo.capture(run)
        active, _, _ = self.review.repo.project(run, originals, metadata, saved)
        result_hash = review_source_hash(run)
        if (payload.result_sha256 != result_hash or payload.structure_revision != metadata.get('revision', 0)
                or payload.segment_revisions != {s['id']:s['revision'] for s in active}):
            raise HTTPException(409, '저장본이 바뀌었습니다. 저장본을 다시 불러오세요.')
        if not active or any(s['status']!='REVIEWED' or not s['reviewed_by'] or not s['text'].strip() for s in active):
            raise HTTPException(409, '저장된 모든 발화를 검토 완료한 뒤 보존하세요.')
        try: self.verify_history(originals, metadata, saved, events, result_hash)
        except (KeyError, TypeError, ValueError): raise HTTPException(409, '보존 대상 이력의 형식을 확인할 수 없습니다.') from None
        snapshot = {'id':sid,'captured_at':captured_at,'owner_uid':user.uid,'read_only':True,'label':payload.label}
        transcript = {'id':rid,'project_id':pid,'job_id':jid,'run_id':rid,'mode':run['mode'],'title':job['file_name'],
                      'project_title':project['title'],'writable':False,'snapshot':snapshot,'export_scope':'immutable_reviewed_snapshot',
                      'source':{'provider':canonical.provider,'model':canonical.model,
                                'source_sha256':run['source_sha256'],'result_sha256':result_hash},
                      'audio':{**job['audio'],'size_bytes':job['size_bytes'],'participant_count':job.get('participant_count')},
                      'segments':active,'structure_revision':metadata.get('revision',0),
                      'all_segment_revisions':{s['id']:s['revision'] for s in active},'edits':[],
                      'review_metrics':review_metrics(active,job['audio']['duration_seconds'])}
        history = {'version':1,'snapshot_id':sid,'project_id':pid,'job_id':jid,'run_id':rid,'source':transcript['source'],
                   'original_segments':originals,'records':saved,'structure':metadata,'events':events}
        final_bytes, history_bytes = pack(transcript), pack(history)
        if len(final_bytes)+len(history_bytes)>MAX_BYTES: raise HTTPException(413, '보존 파일 합계 32MiB 한도를 초과했습니다.')
        return run, {'transcript.json':final_bytes,'history.json':history_bytes}, len(events)

    def folder(self, jid, sid):
        try: sid=str(UUID(sid))
        except (ValueError, TypeError): raise HTTPException(404, '보존본을 찾을 수 없습니다.') from None
        root=self.storage.root.resolve(); folder=self.storage.folder(jid)
        for part in (folder, folder/'snapshots', folder/'snapshots'/sid):
            if part.is_symlink() or getattr(part,'is_junction',lambda:False)() or not part.resolve().is_relative_to(root):
                raise HTTPException(409, '보존 자료 경로를 확인할 수 없습니다.')
            part.mkdir(exist_ok=True)
        if (folder/'snapshots'/sid/'.lock').is_symlink(): raise HTTPException(409, '보존 잠금 경로를 확인할 수 없습니다.')
        return folder/'snapshots'/sid

    def read_file(self, row, kind):
        path=self.folder(row['job_id'], row['id'])/(kind+'.json')
        if path.is_symlink(): raise HTTPException(409, '보존 파일의 경로가 다릅니다.')
        try:
            if path.stat().st_size != row[kind+'_bytes'] or path.stat().st_size>MAX_BYTES: raise HTTPException(409, '보존 파일의 크기가 다릅니다.')
            data=path.read_bytes()
        except OSError: raise HTTPException(503, '이 서버에서 보존 파일을 읽을 수 없습니다.') from None
        if sha(data)!=row[kind+'_sha256']: raise HTTPException(409, '보존 파일의 해시가 다릅니다.')
        return data

    def write_file(self, target, data):
        if target.exists():
            if target.is_symlink() or target.stat().st_size!=len(data) or target.read_bytes()!=data: raise HTTPException(409, '기존 보존 파일을 덮어쓸 수 없습니다.')
            return
        temporary=target.with_suffix('.'+uuid4().hex+'.tmp')
        try:
            with temporary.open('xb') as output:
                output.write(data); output.flush(); os.fsync(output.fileno())
            temporary.replace(target)
        finally: temporary.unlink(missing_ok=True)

    def state_change(self, path, user, expected, changes):
        project='projects/'+path.split('/')[1]
        def change(rows):
            profile=rows['users/'+user.uid]; row=rows[path]; p=rows[project]
            if not profile or profile.get('approved') is not True or profile.get('role') not in {'admin','researcher'}:
                raise HTTPException(403, '승인된 소유자 권한이 필요합니다.')
            if not p or p['owner_uid']!=user.uid or not row or row['owner_uid']!=user.uid: raise HTTPException(404, '보존본을 찾을 수 없습니다.')
            if row['state']==changes['state']: return row,[]
            if row['state']!='PREPARING' or row['revision']!=expected: raise HTTPException(409, '보존 상태가 바뀌었습니다.')
            after={**row,**changes,'revision':row['revision']+1}
            return after,[(path,after,False)]
        return self.repo.atomic(['users/'+user.uid,project,path],change)

    def materialize(self, path, row, user, data=None):
        from app.schemas.snapshots import SnapshotInput
        folder=self.folder(row['job_id'],row['id'])
        try:
            with file_lock(folder/'.lock'):
                row=self.repo.get(path)
                if row['state']=='CANCELLED': raise HTTPException(409, '취소한 보존 준비입니다. 새 요청으로 생성하세요.')
                if row['state']=='READY':
                    self.read_file(row,'transcript'); self.read_file(row,'history'); return self.public(row,user)
                if any(not (folder/name).exists() for name in ('transcript.json','history.json')):
                    if data is None:
                        _,data,_=self.build(row['project_id'],row['job_id'],row['run_id'],SnapshotInput(**row['request']),user,row['id'],row['captured_at'])
                    if any(sha(data[name+'.json'])!=row[name+'_sha256'] for name in ('transcript','history')):
                        raise HTTPException(409, '보존 준비 이후 저장본이 바뀌었습니다. 일부 파일을 교체하지 않았습니다.')
                    with file_lock(self.storage.root/'.space.lock'):
                        self.storage.check_space(sum(len(v) for v in data.values())+4096)
                        for name,value in data.items(): self.write_file(folder/name,value)
                self.read_file(row,'transcript'); self.read_file(row,'history')
                ready=self.state_change(path,user,row['revision'],{'state':'READY','ready_at':now()})
                return self.public(ready,user)
        except OSError: raise HTTPException(503, '보존 파일 저장을 완료하지 못했습니다. 같은 준비 작업을 재개할 수 있습니다.') from None

    def create(self,pid,jid,rid,payload,user):
        self.authorize(pid,user,True); prefix=self.prefix(pid,jid,rid)
        sid=str(uuid5(NAMESPACE_URL,f'snapshot:v1:{pid}:{jid}:{rid}:{user.uid}:{payload.request_id}'))
        path=prefix+'/'+sid; fingerprint=sha(pack(payload.model_dump(mode='json',exclude={'request_id'})))
        existing=self.repo.get(path)
        if existing:
            if existing['request_fingerprint']!=fingerprint or existing['owner_uid']!=user.uid: raise HTTPException(409, '같은 보존 요청 ID의 내용이 다릅니다.')
            return self.materialize(path,existing,user)
        captured=now(); run,data,count=self.build(pid,jid,rid,payload,user,sid,captured)
        row={'id':sid,'project_id':pid,'job_id':jid,'run_id':rid,'owner_uid':user.uid,'label':payload.label,
             'request':payload.model_dump(mode='json'),'request_fingerprint':fingerprint,'state':'PREPARING','revision':1,
             'created_at':captured,'captured_at':captured,'source_sha256':run['source_sha256'],'result_sha256':payload.result_sha256,
             'structure_revision':payload.structure_revision,'segment_count':len(payload.segment_revisions),'history_count':count,
             **{kind+suffix:sha(data[kind+'.json']) if suffix=='_sha256' else len(data[kind+'.json']) for kind in ('transcript','history') for suffix in ('_sha256','_bytes')}}
        row['capture_digest']=sha(pack({k:v for k,v in row.items() if k!='request'}))
        if len(pack(row))>700000: raise HTTPException(413, '보존 요청의 버전 정보가 너무 큽니다.')
        project='projects/'+pid; run_path=prefix.rsplit('/',1)[0]
        def reserve(rows):
            profile=rows['users/'+user.uid]; p=rows[project]; current=rows[run_path]
            if not profile or profile.get('approved') is not True or profile.get('role') not in {'admin','researcher'}: raise HTTPException(403, '승인된 소유자 권한이 필요합니다.')
            if not p or p['owner_uid']!=user.uid: raise HTTPException(404, '보존본을 찾을 수 없습니다.')
            if rows[path]:
                if rows[path]['request_fingerprint']!=fingerprint: raise HTTPException(409, '같은 요청 ID의 내용이 다릅니다.')
                return rows[path],[]
            # Run metadata is immutable with respect to the ASR result reference.
            if not current or review_source_hash(current)!=payload.result_sha256: raise HTTPException(409, '원본 결과 참조가 바뀌었습니다.')
            return row,[(path,row,True)]
        saved=self.repo.atomic(['users/'+user.uid,project,run_path,path],reserve)
        return self.materialize(path,saved,user,data if saved['capture_digest']==row['capture_digest'] else None)

    def lookup(self,pid,jid,rid,sid,user,ready=True):
        self.authorize(pid,user); path=self.prefix(pid,jid,rid)+'/'+str(UUID(sid)); row=self.repo.get(path)
        if not row or any(row.get(k)!=v for k,v in {'id':sid,'project_id':pid,'job_id':jid,'run_id':rid}.items()): raise HTTPException(404, '보존본을 찾을 수 없습니다.')
        if ready and row['state']!='READY': raise HTTPException(409, '완성된 보존본이 아닙니다.')
        if row['state']!='READY' and row['owner_uid']!=user.uid: raise HTTPException(404, '보존본을 찾을 수 없습니다.')
        return path,row

    def listing(self,pid,jid,rid,user,cursor=''):
        project=self.authorize(pid,user); prefix=self.prefix(pid,jid,rid); kind='snapshots:'+prefix
        after=self.operations.decode_cursor(cursor,kind,user.uid); rows=self.repo.list(prefix,after or '',20)
        return {'project_id':pid,'job_id':jid,'run_id':rid,'can_create':project['owner_uid']==user.uid and user.role in {'admin','researcher'},
                'items':[self.public(v,user) for _,v in rows[:20] if v['state']=='READY' or v['owner_uid']==user.uid],
                'next_cursor':self.operations.encode_cursor(kind,rows[19][0],user.uid) if len(rows)>20 else None}

    def get(self,pid,jid,rid,sid,user):
        _,row=self.lookup(pid,jid,rid,sid,user)
        return {'manifest':self.public(row,user),'transcript':json.loads(self.read_file(row,'transcript'))}

    def resume(self,pid,jid,rid,sid,user):
        path,row=self.lookup(pid,jid,rid,sid,user,False); self.authorize(pid,user,True)
        if row['owner_uid']!=user.uid: raise HTTPException(404, '보존본을 찾을 수 없습니다.')
        return self.materialize(path,row,user)

    def cancel(self,pid,jid,rid,sid,revision,user):
        path,row=self.lookup(pid,jid,rid,sid,user,False); self.authorize(pid,user,True)
        with file_lock(self.folder(jid,sid)/'.lock'):
            result=self.state_change(path,user,revision,{'state':'CANCELLED','cancelled_at':now()})
        return self.public(result,user)

    def history(self,pid,jid,rid,sid,user,offset=0,limit=20):
        _,row=self.lookup(pid,jid,rid,sid,user); data=json.loads(self.read_file(row,'history')); events=data['events']
        return {'items':events[offset:offset+limit],'next_offset':offset+limit if offset+limit<len(events) else None,'snapshot_id':sid,'total':len(events)}

    def export(self,pid,jid,rid,sid,user,format):
        _,row=self.lookup(pid,jid,rid,sid,user)
        final=self.read_file(row,'transcript')
        if format=='zip':
            history=self.read_file(row,'history'); stream=io.BytesIO()
            with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_STORED) as bundle:
                bundle.writestr('manifest.json',pack(self.public(row,user)))
                bundle.writestr('transcript.json',final); bundle.writestr('history.json',history)
            return stream.getvalue(),'application/zip'
        if format=='json': return final,'application/json'
        content,mime=export_transcript(json.loads(final),format)
        return content.encode('utf-8'),mime
