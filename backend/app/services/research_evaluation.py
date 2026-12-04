"""Reproducible, source-bound evaluation. Human judgments stay explicit and unscored is not zero."""
from copy import deepcopy
from datetime import datetime
from importlib.metadata import version
import hashlib
import json
import io
import zipfile
from uuid import UUID,uuid5,NAMESPACE_URL
from fastapi import HTTPException
from rapidfuzz.distance import Levenshtein

from app.providers.contracts import ProviderTranscript
from app.repositories.retention import RetentionRepository
from app.schemas.models import now
from app.schemas.research_evaluation import ConditionAssessment,UnitJudgment
from app.security.permissions import require_approved
from app.services.study_timing import CONDITIONS,StudyTiming
from app.services.validation import analyze_run,tokens
from app.services.export import safe_cell

NORMALIZATION='NFC; character: whitespace removed; word: whitespace split; case/punctuation preserved'


def pack(value): return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def sha(value): return hashlib.sha256(pack(value)).hexdigest()


def input_value(payload,exclude_request=False):
    # Preserve the request fingerprints of reports created before evidence linking existed.
    value=payload.model_dump(mode='json',exclude={'request_id'} if exclude_request else set())
    if value.get('validation_report_id') is None: value.pop('validation_report_id',None)
    return value


def automatic(reference,hypothesis):
    metrics={}
    for name,unit in [('cer','char'),('wer','word')]:
        ref,hyp=tokens(reference,unit),tokens(hypothesis,unit)
        operations=Levenshtein.editops(ref,hyp,processor=None)
        counts={key:sum(op.tag==tag for op in operations) for key,tag in [('substitutions','replace'),('deletions','delete'),('insertions','insert')]}
        metrics[name]={**counts,'errors':len(operations),'reference_units':len(ref),'hypothesis_units':len(hyp),'rate':len(operations)/len(ref) if ref else None}
    return metrics


def assessed(values,eligible):
    scored=[value for value in values if value!='unscored']
    numerator=sum(value in {'error','missing','yes'} for value in scored)
    return {'numerator':numerator,'denominator':len(scored),'eligible':eligible,'unscored':eligible-len(scored),
            'rate':numerator/len(scored) if scored else None,'complete':len(scored)==eligible and eligible>0}


def human_metrics(units,scores):
    if set(scores)-{unit.id for unit in units}: raise HTTPException(422,'기준문에 없는 발화 판정이 있습니다.')
    values={name:[] for name in ('omission','negation','term','speaker','overlap','human_reviewed')}
    for unit in units:
        score=scores.get(unit.id,UnitJudgment())
        if (not unit.negation_check and score.negation!='unscored' or not unit.speaker.strip() and score.speaker!='unscored'
                or not unit.overlap and score.overlap!='unscored' or len(score.terms)>len(unit.terms)):
            raise HTTPException(422,'기준문에 지정하지 않은 검사항목을 판정할 수 없습니다.')
        values['omission'].append(score.presence);values['human_reviewed'].append(score.reviewed)
        if unit.negation_check: values['negation'].append(score.negation)
        if unit.speaker.strip(): values['speaker'].append(score.speaker)
        if unit.overlap: values['overlap'].append(score.overlap)
        values['term'].extend([*score.terms,*(['unscored']*(len(unit.terms)-len(score.terms)))])
    return {name:assessed(items,len(items)) for name,items in values.items()}


class ResearchEvaluation:
    def __init__(self,review,operations,study):
        self.review,self.transcription,self.jobs=review,review.transcription,review.jobs
        self.repo=RetentionRepository(self.jobs.projects);self.operations,self.study=operations,study
        self.pipeline=None

    @staticmethod
    def prefix(pid,jid,rid):
        try: pid,jid,rid=(str(UUID(value)) for value in (pid,jid,rid))
        except (ValueError,TypeError): raise HTTPException(404,'평가 보고서를 찾을 수 없습니다.') from None
        return f'projects/{pid}/jobs/{jid}/runs/{rid}/evaluation_reports'

    def authorize(self,pid,user,write=False):
        self.study.authorize(pid,user,write)
        return self.jobs.projects.get_project(user.uid,pid)

    def capture(self,pid,jid,rid,user,validation_report_id=None):
        project=self.authorize(pid,user);job=self.jobs.repo.get(pid,jid);run=self.transcription.repo.get(pid,jid,rid)
        if run['status'] in {'QUEUED','RUNNING'}: raise HTTPException(409,'전사 실행이 끝난 뒤 평가하세요.')
        if job['sha256']!=run['source_sha256']: raise HTTPException(409,'녹음과 실행의 원본 참조가 다릅니다.')
        sources={};hashes={}
        for provider in ('cloudflare','google','openrouter'):
            state=run['providers'][provider]
            entry={'available':False,'reason':'NO_SUCCESSFUL_RESULT','text':None,'models':[], 'evidence':{}}
            if state['status']=='SUCCEEDED':
                result=self.transcription.read_result(run,provider);canonical=ProviderTranscript.model_validate(result['transcript'])
                if (canonical.provider!=provider or canonical.mode!=run['mode'] or result['mode']!=run['mode']
                        or run['mode']=='live' and result.get('source_sha256')!=run['source_sha256']):
                    raise HTTPException(409,'전사 결과의 출처를 확인할 수 없습니다.')
                if len(canonical.text)>10000: raise HTTPException(413,'평가 대상 전사문을 10,000자 이내 실행으로 나누세요.')
                hashes[provider]=state['result_sha256']
                entry={'available':True,'reason':None,'text':canonical.text,'models':[canonical.model],
                       'evidence':{provider:state['result_sha256']}}
            sources[provider]=entry
        consensus={'available':False,'reason':'AT_LEAST_TWO_RESULTS_REQUIRED','text':None,'models':[], 'evidence':{}}
        if len(hashes)>=2:
            comparison=analyze_run(self.transcription,pid,jid,rid,user,[])
            if comparison['segments'] and all(segment['word_vote'] is not None for segment in comparison['segments']):
                text='\n'.join(segment['word_vote']['text'] for segment in comparison['segments'])
                if len(text)>10000: raise HTTPException(413,'합의 후보를 더 짧은 실행으로 나누세요.')
                consensus={'available':True,'reason':None,'text':text,'models':['equal-weight-word-vote-v1'],
                           'evidence':hashes,'candidate_only':True,
                           'unresolved_tokens':sum(row['word_vote']['unresolved_count'] for row in comparison['segments'])}
            else: consensus['reason']='INCOMPLETE_ALIGNMENT'
        sources['consensus']=consensus
        reviewed={'available':False,'reason':'REVIEW_NOT_COMPLETED','text':None,'models':[],'evidence':{},'multistage_verified':False}
        review_version=None
        if 'cloudflare' in hashes:
            current=self.review.get(pid,jid,rid,user)
            review_version={'structure_revision':current['structure_revision'],'segment_revisions':current['all_segment_revisions'],
                            'content_sha256':sha(current['segments'])}
            parts=current['segments']
            if parts and all(part['status']=='REVIEWED' and part.get('reviewed_by') and part['text'].strip() for part in parts):
                text='\n'.join(part['text'] for part in parts)
                if len(text)>10000: raise HTTPException(413,'검토본을 더 짧은 실행으로 나누세요.')
                reviewed={**reviewed,'available':True,'reason':None,'text':text,'models':['saved-human-review'],
                          'evidence':{'cloudflare':hashes['cloudflare'],'review':review_version}}
        sources['assisted_review']=reviewed
        material={'mode':run['mode'],'source_sha256':run['source_sha256'],'run_revision':run['revision'],
                  'result_hashes':hashes,'review_version':review_version,'conditions':sources,
                  'evaluation_scope':'entire_stored_transcripts','audio_duration_seconds':job.get('audio',{}).get('duration_seconds')}
        if validation_report_id:
            linked=self.pipeline.get(pid,jid,rid,str(validation_report_id),user)
            reference=linked['result']['capture']
            if (reference['mode']!=material['mode'] or reference['source_sha256']!=material['source_sha256'] or
                    reference['run_revision']!=material['run_revision'] or reference['result_hashes']!=material['result_hashes'] or
                    reference['review']!=material['review_version']):
                raise HTTPException(409,'통합 검증과 현재 녹음·전사·검토 버전이 다릅니다. 같은 버전의 검증 보고서를 선택하세요.')
            descriptor={key:linked[key] for key in ('id','label','created_at','report_sha256','result_sha256')}
            descriptor.update(copy_sha256=sha(linked),source_fingerprint=linked['result']['source_fingerprint'],
                algorithm=linked['result']['algorithm'],mode=linked['result']['mode'],summary=linked['result']['summary'],
                options=reference['options'],catalog=reference['catalog'],experimental_order_verified=False,
                official_curriculum_verified=linked['result']['official_curriculum_verified'],full_copy_on_save=True)
            material['validation_report']=descriptor
            reviewed.update(multistage_evidence_linked=True)
            reviewed['evidence']['validation_report']={key:descriptor[key] for key in ('id','report_sha256','copy_sha256')}
        return project,job,run,material

    def sources(self,pid,jid,rid,user,validation_report_id=None):
        project,_,_,capture=self.capture(pid,jid,rid,user,validation_report_id)
        rows=self.repo.list(f'projects/{pid}/jobs/{jid}/runs/{rid}/study_sessions',limit=100)
        timings=[{key:row.get(key) for key in ('id','revision','condition','state','active_ms','excluded_gap_ms','started_at','finished_at')}
                 for _,row in rows[:100] if row.get('owner_uid')==user.uid and row.get('state')=='COMPLETED']
        return {**capture,'source_fingerprint':sha(capture),'timing_sessions':timings,'timing_list_complete':len(rows)<=100,
                'writable':project['owner_uid']==user.uid and user.role in {'admin','researcher'} and not project['archived']}

    def timing(self,pid,jid,rid,user,condition,assessment,capture):
        records=[];paths=[]
        for reference in assessment.timing_sessions:
            path=f'projects/{pid}/jobs/{jid}/runs/{rid}/study_sessions/{reference.id}'
            row=self.repo.get(path)
            if (not row or row['owner_uid']!=user.uid or row['condition']!=condition or row['state']!='COMPLETED'
                    or row['revision']!=reference.revision or row['reference']['mode']!=capture['mode']
                    or row['reference']['source_sha256']!=capture['source_sha256'] or row['reference']['result_hashes']!=capture['result_hashes']):
                raise HTTPException(409,'측정 조건·상태·전사 참조가 바뀌었습니다. 다시 확인하세요.')
            records.append({key:row.get(key) for key in ('id','revision','condition','active_ms','excluded_gap_ms','started_at','finished_at')});paths.append(path)
        elapsed=None
        if assessment.preprocessing_start is not None:
            for row in records:
                if (datetime.fromisoformat(row['started_at'])<assessment.preprocessing_start or
                        not row['finished_at'] or datetime.fromisoformat(row['finished_at'])>assessment.preprocessing_end):
                    raise HTTPException(422,'선택한 검토 측정이 전체 전처리 구간에 포함되지 않습니다.')
            elapsed=int((assessment.preprocessing_end-assessment.preprocessing_start).total_seconds()*1000)
            if sum(row['active_ms'] for row in records)>elapsed: raise HTTPException(422,'검토 시간이 전체 전처리 구간보다 큽니다.')
        return {'review_active_ms':sum(row['active_ms'] for row in records) if records else None,
                'excluded_gap_ms':sum(row['excluded_gap_ms'] for row in records) if records else None,
                'sessions':records,'preprocessing_elapsed_ms':elapsed,
                'preprocessing_measurement':'researcher_declared_interval' if elapsed is not None else None},paths

    def build(self,pid,jid,rid,payload,user):
        _,_,run,capture=self.capture(pid,jid,rid,user,payload.validation_report_id)
        if sha(capture)!=payload.source_fingerprint: raise HTTPException(409,'전사/검토 버전이 바뀌었습니다. 자료를 다시 불러와 판정을 확인하세요.')
        reference='\n'.join(unit.text for unit in payload.units);conditions={};timing_paths=[]
        for condition in CONDITIONS:
            source=capture['conditions'][condition];assessment=payload.assessments.get(condition,ConditionAssessment())
            if not source['available']:
                if assessment.scores or assessment.timing_sessions or assessment.preprocessing_start:
                    raise HTTPException(409,'평가할 수 없는 조건의 판정/측정이 있습니다.')
                conditions[condition]={'available':False,'reason':source['reason'],'metrics':None,'human':None,'timing':None};continue
            measured,paths=self.timing(pid,jid,rid,user,condition,assessment,capture);timing_paths.extend(paths)
            conditions[condition]={'available':True,'reason':None,'metrics':automatic(reference,source['text']),
                                   'human':human_metrics(payload.units,assessment.scores),'timing':measured}
        result={'schema_version':1,'engine':{'name':'research-evaluation-v1','rapidfuzz':version('rapidfuzz'),'normalization':NORMALIZATION},
                'mode':capture['mode'],'reference_kind':payload.reference_kind,'reference_sha256':sha([unit.model_dump() for unit in payload.units]),
                'source_fingerprint':payload.source_fingerprint,'capture':capture,'conditions':conditions,
                'five_condition_design_complete':False,'improvement_claim_allowed':False,
                'limitations':['human_metrics_use_explicit_judgments_only','unscored_is_not_zero','full_preprocessing_time_is_manually_declared',
                               'linked_validation_does_not_verify_experimental_order' if payload.validation_report_id else 'assisted_review_has_no_integrated_multistage_evidence',
                               'one_recording_is_not_a_controlled_experiment']}
        return run,result,timing_paths

    def preview(self,pid,jid,rid,payload,user):
        self.authorize(pid,user)
        return self.build(pid,jid,rid,payload,user)[1]

    def create(self,pid,jid,rid,payload,user):
        self.authorize(pid,user,True);prefix=self.prefix(pid,jid,rid)
        identifier=str(uuid5(NAMESPACE_URL,f'evaluation:v1:{pid}:{jid}:{rid}:{user.uid}:{payload.request_id}'));path=prefix+'/'+identifier
        fingerprint=sha(input_value(payload,True));existing=self.repo.get(path)
        if existing:
            if existing['request_fingerprint']!=fingerprint or existing['owner_uid']!=user.uid: raise HTTPException(409,'같은 보고서 요청의 내용이 다릅니다.')
            return self.get(pid,jid,rid,identifier,user)
        run,result,timing_paths=self.build(pid,jid,rid,payload,user);stamp=now()
        linked=None;evidence_path=path+'/evidence/validation'
        if payload.validation_report_id:
            linked=self.pipeline.get(pid,jid,rid,str(payload.validation_report_id),user)
            if sha(linked)!=result['capture']['validation_report']['copy_sha256']:
                raise HTTPException(409,'연결할 검증 근거가 바뀌었습니다. 평가 자료를 다시 불러오세요.')
        row={'id':identifier,'project_id':pid,'job_id':jid,'run_id':rid,'owner_uid':user.uid,'label':payload.label,'created_at':stamp,
             'revision':1,'request_fingerprint':fingerprint,'input':input_value(payload),'result':result,'read_only':True}
        if linked: row['validation_evidence_sha256']=sha(linked)
        row['report_sha256']=sha({key:value for key,value in row.items() if key!='request_fingerprint'});row['bytes']=len(pack(row))
        if row['bytes']>700000: raise HTTPException(413,'평가 보고서가 너무 큽니다. 기준문/판정 범위를 나누세요.')
        copied=None
        if linked:
            copied={'id':'validation','revision':1,'created_at':stamp,'copy_sha256':sha(linked),'report':linked,'bytes':len(pack(linked))}
            if len(pack(copied))>750000: raise HTTPException(413,'연결 근거 사본의 저장 한도를 초과했습니다.')
        base=prefix.rsplit('/',1)[0];project='projects/'+pid
        def change(rows):
            StudyTiming.profile(rows['users/'+user.uid],True)
            current_project=rows[project];current=rows[base]
            if not current_project or current_project['owner_uid']!=user.uid: raise HTTPException(404,'평가 보고서를 찾을 수 없습니다.')
            if current_project.get('archived'): raise HTTPException(409,'보관한 프로젝트에는 보고서를 저장할 수 없습니다.')
            if rows[path]:
                if rows[path]['request_fingerprint']!=fingerprint or rows[path]['owner_uid']!=user.uid: raise HTTPException(409,'같은 보고서 요청의 내용이 다릅니다.')
                return rows[path],[]
            if not current or current['revision']!=run['revision'] or current['source_sha256']!=run['source_sha256']:
                raise HTTPException(409,'전사 실행이 바뀌었습니다. 자료를 다시 불러오세요.')
            expected={ref.id.hex:ref.revision for a in payload.assessments.values() for ref in a.timing_sessions}
            for timing_path in timing_paths:
                value=rows[timing_path]
                if not value or value['state']!='COMPLETED' or value['revision']!=expected[UUID(value['id']).hex]:
                    raise HTTPException(409,'선택한 측정 기록이 바뀌었습니다.')
            updates=[(path,row,True)]
            if copied:
                if rows[evidence_path]: raise HTTPException(409,'검증 근거 저장 경로에 다른 자료가 있습니다.')
                updates.append((evidence_path,copied,True))
            return row,updates
        self.repo.atomic(['users/'+user.uid,project,base,path,*timing_paths,*([evidence_path] if copied else [])],change)
        return self.get(pid,jid,rid,identifier,user)

    @staticmethod
    def verified(row):
        try:
            if sha({key:value for key,value in row['input'].items() if key!='request_id'})!=row['request_fingerprint']:
                raise ValueError()
            valid=sha({key:value for key,value in row.items() if key not in {'report_sha256','bytes','request_fingerprint'}})==row['report_sha256']
        except (KeyError,TypeError,ValueError): valid=False
        if not valid:
            raise HTTPException(409,'저장 보고서의 무결성을 확인할 수 없습니다.')
        return {key:value for key,value in row.items() if key!='request_fingerprint'}

    def stored_evidence(self,row):
        expected=row.get('validation_evidence_sha256')
        if not expected: return None
        path=self.prefix(row['project_id'],row['job_id'],row['run_id'])+'/'+row['id']+'/evidence/validation'
        value=self.repo.get(path)
        try:
            report=value['report']
            valid=(value['copy_sha256']==expected==sha(report) and
                   row['result']['capture']['validation_report']['copy_sha256']==expected and
                   sha({key:item for key,item in report.items() if key not in {'report_sha256','bytes'}})==report['report_sha256'] and
                   all(report[key]==row[key] for key in ('project_id','job_id','run_id')))
        except (KeyError,TypeError,ValueError): valid=False
        if not valid: raise HTTPException(409,'보관한 통합 검증 근거의 무결성을 확인할 수 없습니다.')
        return report

    def read(self,pid,jid,rid,identifier,user):
        self.authorize(pid,user);prefix=self.prefix(pid,jid,rid)
        row=self.repo.get(prefix+'/'+str(UUID(identifier)))
        if not row: raise HTTPException(404,'평가 보고서를 찾을 수 없습니다.')
        checked=self.verified(row)
        return checked,self.stored_evidence(checked)

    def get(self,pid,jid,rid,identifier,user):
        return self.read(pid,jid,rid,identifier,user)[0]

    def evidence(self,pid,jid,rid,identifier,user):
        value=self.read(pid,jid,rid,identifier,user)[1]
        if value is None: raise HTTPException(404,'연결해 보관한 검증 근거가 없습니다.')
        return value

    def listing(self,pid,jid,rid,user,cursor=''):
        self.authorize(pid,user);prefix=self.prefix(pid,jid,rid);kind='evaluation-reports:'+prefix
        after=self.operations.decode_cursor(cursor,kind,user.uid)
        if after and not after.startswith(prefix+'/'): raise HTTPException(409,'보고서 페이지 범위가 다릅니다.')
        rows=self.repo.list(prefix,after or '',20)
        items=[]
        for _,row in rows[:20]:
            checked=self.verified(row)
            items.append({key:checked[key] for key in ('id','label','created_at','report_sha256','read_only')})
        return {'items':items,'next_cursor':self.operations.encode_cursor(kind,rows[19][0],user.uid) if len(rows)>20 else None}

    def export(self,row,format):
        if format in {'zip','evidence'}:
            evidence=self.stored_evidence(row)
            if format=='evidence':
                if evidence is None: raise HTTPException(404,'연결해 보관한 검증 근거가 없습니다.')
                return json.dumps(evidence,ensure_ascii=False,indent=2),'application/json'
            files={'evaluation.json':json.dumps(row,ensure_ascii=False,indent=2).encode('utf-8')}
            if evidence is not None: files['validation.json']=json.dumps(evidence,ensure_ascii=False,indent=2).encode('utf-8')
            manifest={'schema_version':1,'evaluation_report_id':row['id'],'validation_report_id':evidence['id'] if evidence else None,
                      'hash_algorithm':'SHA-256','files':{name:{'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()} for name,data in files.items()}}
            files['manifest.json']=json.dumps(manifest,ensure_ascii=False,indent=2).encode('utf-8')
            output=io.BytesIO()
            with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
                for name,data in files.items(): archive.writestr(name,data)
            return output.getvalue(),'application/zip'
        if format=='json': return json.dumps(row,ensure_ascii=False,indent=2),'application/json'
        import csv
        output=io.StringIO(newline='');writer=csv.writer(output)
        writer.writerow(['report_id','label','mode','reference_kind','condition','metric','numerator','denominator','unscored','rate','measurement'])
        result=row['result']
        for condition,value in result['conditions'].items():
            if not value['available']:
                writer.writerow([row['id'],safe_cell(row['label']),result['mode'],result['reference_kind'],condition,'unavailable','','','','',value['reason']]);continue
            records=[(name,metric['errors'],metric['reference_units'],'',metric['rate'],'exact_levenshtein') for name,metric in value['metrics'].items()]
            records.extend((name,metric['numerator'],metric['denominator'],metric['unscored'],metric['rate'],'researcher_judged_items') for name,metric in value['human'].items())
            records.extend((name,value['timing'][name],'','','','server_confirmed_intervals' if name=='review_active_ms' else 'researcher_declared_interval') for name in ('review_active_ms','preprocessing_elapsed_ms'))
            for record in records:writer.writerow([row['id'],safe_cell(row['label']),result['mode'],result['reference_kind'],condition,*record])
        return '\ufeff'+output.getvalue(),'text/csv'
