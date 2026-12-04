"""Explicit lifecycle metadata only. This repository never deletes research artifacts."""
from copy import deepcopy
from fastapi import HTTPException
from firebase_admin import firestore


class RetentionRepository:
    def __init__(self, repo): self.repo = repo

    @staticmethod
    def local_get(data, path):
        parts = path.split('/')
        if parts[0] == 'users' and len(parts) == 2: return data.get('users', {}).get(parts[1])
        if parts[0] == 'projects' and len(parts) == 2:
            return next((p for p in data.get('projects', []) if p['id'] == parts[1]), None)
        if parts[0] == 'projects' and len(parts) == 4 and parts[2] == 'jobs':
            return data.get('jobs', {}).get(parts[1], {}).get(parts[3])
        if parts[0] == 'projects' and len(parts) == 6 and parts[2] == 'jobs' and parts[4] == 'runs':
            return data.get('transcription_runs', {}).get(parts[1], {}).get(parts[3], {}).get(parts[5])
        return data.get('retention_documents', {}).get(path)

    def get(self, path):
        if hasattr(self.repo, 'db'): return self.repo.db.document(path).get().to_dict()
        with self.repo.lock: return deepcopy(self.local_get(self.repo.read(), path))

    def atomic(self, paths, change):
        paths = list(dict.fromkeys(paths))
        if hasattr(self.repo, 'db'):
            @firestore.transactional
            def write(tx):
                rows = {d.reference.path: d.to_dict() for d in self.repo.db.get_all([self.repo.db.document(p) for p in paths], transaction=tx)}
                result, updates = change(rows)
                for path, value, create in updates:
                    (tx.create if create else tx.set)(self.repo.db.document(path), value)
                return result
            return write(self.repo.db.transaction())
        with self.repo.lock:
            data = self.repo.read(); rows = {p: deepcopy(self.local_get(data, p)) for p in paths}
            result, updates = change(rows)
            docs = data.setdefault('retention_documents', {})
            for path, value, create in updates:
                if create and path in docs: raise HTTPException(409, '이미 저장된 요청입니다.')
                docs[path] = deepcopy(value)
            if updates: self.repo.write(data)
            return deepcopy(result)

    def list(self, prefix, after='', limit=50, group=False):
        if hasattr(self.repo, 'db'):
            query = self.repo.db.collection_group('deletion_requests') if group else self.repo.db.collection(prefix)
            query = query.order_by('__name__')
            if after: query = query.start_after({'__name__': self.repo.db.document(after)})
            return [(d.reference.path, d.to_dict()) for d in query.limit(limit+1).stream()]
        with self.repo.lock:
            docs = self.repo.read().get('retention_documents', {})
            return deepcopy(sorted((p, v) for p, v in docs.items() if p>after and
                (p.split('/')[-2]=='deletion_requests' if group else p.rsplit('/', 1)[0]==prefix))[:limit+1])

    def material(self, pid, jid):
        """Read bounded revisions/counts, never emit text, source hashes or filenames."""
        complete = True; rows = []; budget = 2000
        if hasattr(self.repo, 'db'):
            runs = self.repo.db.collection(f'projects/{pid}/jobs/{jid}/runs')
            sources = [(d.id, d.to_dict()) for d in runs.select(['revision','status','created_at','completed_at','updated_at']).order_by('__name__').limit(101).stream()]
            if len(sources)>100: complete=False
            for rid, run in sources[:100]:
                details = {}
                for kind, fields in [('segments',['revision','active','updated_at']), ('edits',['after_structure_revision','created_at','after.revision']), ('snapshots',['id','state','revision','captured_at','transcript_sha256','history_sha256','transcript_bytes','history_bytes']), ('study_sessions',['state','revision','updated_at']), ('evaluation_reports',['id','revision','created_at','report_sha256','bytes','validation_evidence_sha256']), ('validation_reports',['id','revision','created_at','report_sha256','bytes'])]:
                    if budget<=0: complete=False; details[kind]=[]; continue
                    docs = [(d.id,d.to_dict()) for d in runs.document(rid).collection(kind).select(fields).order_by('__name__').limit(budget+1).stream()]
                    if len(docs)>budget: complete=False
                    details[kind]=docs[:budget]; budget-=len(details[kind])
                details['study_events']=[]
                for sid,_ in details['study_sessions']:
                    if budget<=0: complete=False; break
                    docs=[(sid+'/'+d.id,d.to_dict()) for d in runs.document(rid).collection('study_sessions').document(sid).collection('events').select(['after_revision','created_at']).order_by('__name__').limit(budget+1).stream()]
                    if len(docs)>budget: complete=False
                    details['study_events'].extend(docs[:budget]);budget-=min(len(docs),budget)
                details['evaluation_evidence']=[]
                for eid,value in details['evaluation_reports']:
                    if not value.get('validation_evidence_sha256'): continue
                    if budget<=0: complete=False; break
                    docs=[(eid+'/'+d.id,d.to_dict()) for d in runs.document(rid).collection('evaluation_reports').document(eid).collection('evidence').select(['revision','created_at','copy_sha256','bytes']).order_by('__name__').limit(budget+1).stream()]
                    if len(docs)!=1 or not docs or docs[0][0]!=eid+'/validation' or len(docs)>budget: complete=False
                    details['evaluation_evidence'].extend(docs[:budget]);budget-=min(len(docs),budget)
                meta = runs.document(rid).collection('review_metadata').document('structure').get(field_paths=['revision']).to_dict()
                rows.append({'id':rid,'run':run,**details,'structure':meta})
        else:
            with self.repo.lock:
                data=self.repo.read(); sources=sorted(data.get('transcription_runs',{}).get(pid,{}).get(jid,{}).items())
                if len(sources)>100: complete=False
                for rid, run in sources[:100]:
                    records=data.get('reviews',{}).get(f'{pid}:{jid}:{rid}',{}); details={}
                    for kind in ('segments','edits','snapshots','study_sessions','evaluation_reports','validation_reports'):
                        prefix=f'projects/{pid}/jobs/{jid}/runs/{rid}/{kind}'
                        source=sorted((p.rsplit('/',1)[-1],v) for p,v in data.get('retention_documents',{}).items() if p.rsplit('/',1)[0]==prefix) if kind in {'snapshots','study_sessions','evaluation_reports','validation_reports'} else sorted(records.get(kind,{}).items())
                        if len(source)>budget: complete=False
                        details[kind]=[(k,{f:v[f] for f in ('revision','active','updated_at','created_at','after_structure_revision','id','state','captured_at','transcript_sha256','history_sha256','transcript_bytes','history_bytes','report_sha256','bytes','validation_evidence_sha256') if f in v}) for k,v in source[:budget]]
                        budget-=len(details[kind])
                    details['study_events']=[]
                    for sid,_ in details['study_sessions']:
                        prefix=f'projects/{pid}/jobs/{jid}/runs/{rid}/study_sessions/{sid}/events'
                        source=sorted((sid+'/'+p.rsplit('/',1)[-1],v) for p,v in data.get('retention_documents',{}).items() if p.rsplit('/',1)[0]==prefix)
                        if len(source)>budget:complete=False
                        details['study_events'].extend((k,{f:v[f] for f in ('after_revision','created_at') if f in v}) for k,v in source[:budget]);budget-=min(len(source),budget)
                    details['evaluation_evidence']=[]
                    for eid,value in details['evaluation_reports']:
                        if not value.get('validation_evidence_sha256'): continue
                        prefix=f'projects/{pid}/jobs/{jid}/runs/{rid}/evaluation_reports/{eid}/evidence'
                        source=sorted((eid+'/'+p.rsplit('/',1)[-1],v) for p,v in data.get('retention_documents',{}).items() if p.rsplit('/',1)[0]==prefix)
                        if len(source)!=1 or not source or source[0][0]!=eid+'/validation' or len(source)>budget: complete=False
                        details['evaluation_evidence'].extend((k,{f:v[f] for f in ('revision','created_at','copy_sha256','bytes') if f in v}) for k,v in source[:budget]);budget-=min(len(source),budget)
                    rows.append({'id':rid,'run':{k:run.get(k) for k in ('revision','status','created_at','completed_at','updated_at')},
                                 **details,'structure':{'revision':records['structure']['revision']} if records.get('structure') else None})
        return rows, complete
