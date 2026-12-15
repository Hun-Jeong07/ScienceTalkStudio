"""Six explicit evidence stages over immutable ASR and saved review. No external calls."""
from copy import deepcopy
from itertools import combinations
import csv
import io
import json
from uuid import UUID, NAMESPACE_URL, uuid5
from fastapi import HTTPException
from rapidfuzz.distance import Levenshtein
from app.repositories.retention import RetentionRepository
from app.schemas.models import now
from app.services.research_evaluation import pack, sha
from app.services.study_timing import StudyTiming
from app.services.validation import analyze_run, review_priority, risk_flags, tokens
from app.services.speech_activity import analyze_speech
from app.services.export import safe_cell
from app.services.review_source import anchor_provider, successful_providers

# ``STAGES`` is the legacy six-field contract used by saved reports.  Keep it
# stable so old reports remain readable, while ``EIGHT_STAGES`` exposes the
# user-facing eight-step pipeline requested by the review workflow.
STAGES = ('agreement', 'speech', 'terms', 'speaker', 'additional', 'human')
EIGHT_STAGES = ('preprocess', 'providers', 'alignment', 'agreement', 'speech', 'terms', 'additional', 'human')
IMPORTANT = {'NEGATION_DIFFERENCE','NUMBER_DIFFERENCE','UNIT_DIFFERENCE','DIRECTION_DIFFERENCE'}


def stage(status, *reasons):
    return {'status':status, 'reasons':list(reasons)}


def subtract(interval, covered):
    cursor,end=interval
    for a,b in covered:
        if b<=cursor: continue
        if a>=end: break
        if cursor<a: yield [cursor,min(a,end)]
        cursor=max(cursor,b)
        if cursor>=end: break
    if cursor<end: yield [cursor,end]


def union(intervals):
    result=[]
    for a,b in sorted(intervals):
        if result and a<=result[-1][1]: result[-1][1]=max(result[-1][1],b)
        else: result.append([a,b])
    return result


def timed(row):
    return type(row.get('start_ms')) is int and type(row.get('end_ms')) is int and 0<=row['start_ms']<row['end_ms']


def human_stage(parts):
    evidence=[{'id':part['id'],'revision':part.get('revision',1),'status':part['status'],'reviewer_recorded':bool(part.get('reviewed_by')),
               'text_modified':part['text']!=part['original_text'] or bool(part.get('manually_added'))} for part in parts]
    if not parts: outcome=stage('NOT_ANALYZED','NO_SAVED_REVIEW_LINK')
    elif any(part['status']=='UNRESOLVED' for part in parts): outcome=stage('HOLD','HUMAN_UNRESOLVED')
    elif any(part['status']!='REVIEWED' or not part.get('reviewed_by') or not part['text'].strip() for part in parts):
        outcome=stage('HOLD','HUMAN_REVIEW_PENDING')
    else: outcome=stage('PASS','HUMAN_MODIFIED' if any(item['text_modified'] for item in evidence) else 'HUMAN_CONFIRMED')
    return {**outcome,'saved_review_evidence':evidence}


def eight_stage_evidence(comparison, row, vad_reason):
    """Return explicit evidence for the eight-step UI without inventing work.

    The legacy per-unit ``stages`` object stays unchanged for report
    compatibility.  These fields distinguish work that was not requested or
    not exposed by the local pipeline from a successful verification.
    """
    mode = comparison.get('mode')
    preprocess = stage('NOT_ANALYZED', 'MOCK_TEXT_NOT_FROM_AUDIO' if mode == 'mock' else 'PREPROCESSING_NOT_EXPOSED')
    provider_count = len(comparison.get('successful_providers') or [])
    providers = (stage('PASS', 'PROVIDER_RESULTS_AVAILABLE') if provider_count >= 2
                 else stage('NOT_ANALYZED', 'AT_LEAST_TWO_PROVIDERS_REQUIRED'))
    precise = timed(row) and 'COARSE_TIMESTAMPS' not in row.get('flags', []) and row.get('status') != 'UNALIGNED'
    alignment = (stage('PASS', 'TIME_OVERLAP_ALIGNMENT') if precise
                 else stage('HOLD', 'TIME_ALIGNMENT_UNCERTAIN') if row.get('start_ms') is not None
                 else stage('NOT_ANALYZED', 'NO_TIMESTAMPS'))
    return {'preprocess': preprocess, 'providers': providers, 'alignment': alignment}


def classify(comparison, review, catalog, vad, vad_reason):
    """Keep each stage's denominator explicit; no scientific content is corrected."""
    rows=[]; covered=[]; linked=set(); parts=(review or {}).get('segments',[])
    catalog_terms=[term['term'] for term in catalog['terms']]
    for row in comparison['segments']:
        candidates=[{'provider':candidate['provider'],'text':candidate['text'],
                     'segment_ids':[s['id'] for s in candidate['segments']]} for candidate in row['candidates']]
        anchor = (comparison.get('review_anchor') or (comparison.get('successful_providers') or
                  [candidate['provider'] for candidate in row['candidates']])[0])
        source_ids={s['id'] for candidate in row['candidates'] if candidate['provider']==anchor for s in candidate['segments']}
        saved=[part for part in parts if source_ids.intersection(part.get('source_segment_ids',[part['id']]))]
        linked.update(part['id'] for part in saved)
        precise=timed(row) and 'COARSE_TIMESTAMPS' not in row['flags'] and row['status']!='UNALIGNED'
        if precise: covered.append([row['start_ms'],row['end_ms']])
        agreement=(stage('NOT_ANALYZED',row['status']) if row['status'] in {'UNALIGNED','INSUFFICIENT_EVIDENCE'} else
                   stage('PASS','ALL_AVAILABLE_TEXTS_AGREE') if row['auto_pass'] else stage('HOLD',row['status'],*sorted(IMPORTANT.intersection(row['flags']))))
        if vad is None: speech=stage('NOT_ANALYZED',vad_reason)
        elif not precise: speech=stage('NOT_ANALYZED','IMPRECISE_TRANSCRIPT_TIMES')
        elif any(a<row['end_ms'] and b>row['start_ms'] for a,b in vad['intervals']): speech=stage('PASS','VAD_INTERSECTS_TEXT')
        else: speech=stage('HOLD','NO_VAD_SUPPORT_NOT_PROOF_OF_SILENCE')
        texts=[candidate['text'] for candidate in candidates if candidate['text'].strip()]
        matches=[term for term in catalog_terms if any(term in text for text in texts)]
        if not catalog_terms: terms=stage('NOT_ANALYZED','NO_CATALOG')
        elif len(texts)<2: terms=stage('NOT_ANALYZED','AT_LEAST_TWO_TEXTS_REQUIRED')
        elif risk_flags(texts,matches).count('TERM_DIFFERENCE') or matches and row['status'] not in {'AGREED'}:
            terms=stage('HOLD','TERM_NEAR_DISAGREEMENT')
        else: terms=stage('PASS','NO_LITERAL_TERM_DIFFERENCE')
        overlap='OVERLAPPING_SEGMENTS' in row['flags']
        unknown=any(s.get('speaker_id') is None for c in row['candidates'] for s in c['segments'])
        speaker=stage('NOT_ANALYZED','IMPRECISE_TRANSCRIPT_TIMES') if not precise else stage('HOLD',*(['ASR_METADATA_OVERLAP'] if overlap else []),*(['SPEAKER_UNCERTAIN'] if unknown else [])) if overlap or unknown else stage('PASS','NO_ASR_METADATA_RISK_FOUND')
        speaker.update(method='asr-metadata-only',segment_count=sum(len(c['segments']) for c in row['candidates']),
                       unknown_speaker_segments=sum(s.get('speaker_id') is None for c in row['candidates'] for s in c['segments']))
        rows.append({'id':row['id'],'kind':'asr','start_ms':row['start_ms'],'end_ms':row['end_ms'],'candidates':candidates,
                     'review_ids':[part['id'] for part in saved], 'terms':matches,'flags':row['flags'],
                     'stages':{'agreement':agreement,'speech':speech,'terms':terms,'speaker':speaker,
                               'additional':stage('NOT_REQUESTED','SELECT_SAVED_UNITS_FOR_LOCAL_CONTEXT'), 'human':human_stage(saved)},
                     'pipeline_stages': {**eight_stage_evidence(comparison, row, vad_reason),
                                        'agreement': agreement, 'speech': speech, 'terms': terms,
                                        'additional': stage('NOT_REQUESTED','SELECT_SAVED_UNITS_FOR_LOCAL_CONTEXT'),
                                        'human': human_stage(saved)}})
    gap_count=0
    if vad is not None:
        covered=union(covered)
        for interval in vad['intervals']:
            for a,b in subtract(interval,covered):
                if b-a<150: continue
                if len(rows)>=5000: raise HTTPException(413,'통합 검증 구간 5,000개 한도를 초과했습니다.')
                gap_count+=1
                gap_parts=[part for part in parts if timed(part) and part.get('timestamp_source') not in {'chunk','unknown'} and part['start_ms']<b and part['end_ms']>a]
                linked.update(part['id'] for part in gap_parts)
                checked=human_stage(gap_parts)
                if list(subtract([a,b],union([[part['start_ms'],part['end_ms']] for part in gap_parts]))):
                    checked.update(stage('HOLD','HUMAN_LISTENING_REQUIRED'))
                rows.append({'id':f'a{gap_count}','kind':'vad_gap','start_ms':a,'end_ms':b,'candidates':[],
                    'review_ids':[part['id'] for part in gap_parts], 'terms':[], 'flags':['POSSIBLE_ALL_PROVIDER_GAP'],
                    'stages':{'agreement':stage('NOT_ANALYZED','NO_PRECISE_TEXT_IN_VAD_RANGE'),'speech':stage('HOLD','VAD_WITHOUT_PRECISE_TEXT_COVERAGE'),
                              'terms':stage('NOT_ANALYZED','NO_TEXT'),'speaker':stage('NOT_ANALYZED','NO_DIARIZATION'),
                              'additional':stage('NOT_REQUESTED','SELECT_SAVED_UNITS_FOR_LOCAL_CONTEXT'),'human':checked},
                    'pipeline_stages': {'preprocess': stage('PASS','LOCAL_VAD_COMPLETED'),
                                       'providers': stage('PASS','PROVIDER_RESULTS_AVAILABLE'),
                                       'alignment': stage('HOLD','NO_PRECISE_TEXT_IN_VAD_RANGE'),
                                       'agreement': stage('NOT_ANALYZED','NO_PRECISE_TEXT_IN_VAD_RANGE'),
                                       'speech': stage('HOLD','VAD_WITHOUT_PRECISE_TEXT_COVERAGE'),
                                       'terms': stage('NOT_ANALYZED','NO_TEXT'),
                                       'additional': stage('NOT_REQUESTED','SELECT_SAVED_UNITS_FOR_LOCAL_CONTEXT'),
                                       'human': checked}})
    # Preserve manual additions and otherwise unlinked saved speech in the evidence universe.
    saved_count=0
    for part in parts:
        if part['id'] in linked: continue
        if len(rows)>=5000: raise HTTPException(413,'통합 검증 구간 5,000개 한도를 초과했습니다.')
        saved_count+=1
        rows.append({'id':f'r{saved_count}','kind':'saved_only',
            'start_ms':part['start_ms'],'end_ms':part['end_ms'],'candidates':[{'provider':'researcher','text':part['text'],'segment_ids':[part['id']]}],
            'review_ids':[part['id']],'terms':[],'flags':['NO_ASR_UNIT_LINK'],
            'stages':{**{key:stage('NOT_ANALYZED','SAVED_REVIEW_ONLY') for key in STAGES[:4]},
                      'additional':stage('NOT_REQUESTED','NO_PROVIDER_CONTEXT'),'human':human_stage([part])},
            'pipeline_stages': {**{key: stage('NOT_ANALYZED','SAVED_REVIEW_ONLY') for key in ('preprocess','providers','alignment','agreement','speech','terms')},
                               'additional': stage('NOT_REQUESTED','NO_PROVIDER_CONTEXT'), 'human': human_stage([part])}})
    return sorted(rows,key=lambda row:(row['start_ms'] is None,row['start_ms'] or 0,row['id']))


def context_check(rows, selected):
    result=deepcopy(rows); index={row['id']:i for i,row in enumerate(rows)}
    if set(selected)-set(index): raise HTTPException(409,'저장 보고서에 없는 구간을 선택했습니다.')
    for key in selected:
        i=index[key];neighbors=rows[max(0,i-1):i+2]
        providers=sorted({c['provider'] for row in neighbors for c in row['candidates'] if c['provider']!='researcher'})
        texts={provider:'\n'.join(c['text'] for row in neighbors for c in row['candidates'] if c['provider']==provider) for provider in providers}
        if len(texts)<2: additional=stage('NOT_ANALYZED','AT_LEAST_TWO_CONTEXTS_REQUIRED');pairs=[]
        elif sum(len(text) for text in texts.values())>15000:
            additional=stage('NOT_ANALYZED','CONTEXT_LIMIT');pairs=[]
        else:
            pairs=[{'providers':[a,b],'word_edit_distance':Levenshtein.distance(tokens(texts[a],'word'),tokens(texts[b],'word'))} for a,b in combinations(providers,2)]
            additional=stage('HOLD' if any(p['word_edit_distance'] for p in pairs) else 'PASS','SAVED_CONTEXT_DIFFERENCE' if any(p['word_edit_distance'] for p in pairs) else 'NO_SAVED_CONTEXT_DIFFERENCE')
        result[i]['stages']['additional']={**additional,'method':'saved-neighbor-word-distance-v1','neighbor_ids':[row['id'] for row in neighbors],
                                           'pairs':pairs,'independent_evidence_added':False,'external_asr_calls':0}
    return result


def summarize(rows):
    stages={}
    for name in STAGES:
        counts={status:sum(row['stages'][name]['status']==status for row in rows) for status in ('PASS','HOLD','NOT_ANALYZED','NOT_REQUESTED')}
        denominator=counts['PASS']+counts['HOLD']
        stages[name]={**counts,'denominator':denominator,'pass_rate':counts['PASS']/denominator if denominator else None}
    cumulative=[]
    for position,name in enumerate(STAGES[:4]):
        keys=STAGES[:position+1];eligible=[row for row in rows if all(row['stages'][key]['status'] in {'PASS','HOLD'} for key in keys)]
        passed=sum(all(row['stages'][key]['status']=='PASS' for key in keys) for row in eligible)
        cumulative.append({'through':name,'passed':passed,'eligible':len(eligible),'total':len(rows),'rate':passed/len(rows) if rows else None,'eligible_rate':passed/len(eligible) if eligible else None})
    for row in rows:
        auto=all(row['stages'][key]['status']=='PASS' for key in STAGES[:4]) and row['stages']['additional']['status'] in {'PASS','NOT_REQUESTED'}
        human=row['stages']['human']['status']=='PASS'
        row['automatic_candidate']=auto;row['human_confirmed']=human
        score=(100 if row['kind']=='vad_gap' else 90 if IMPORTANT.intersection(row['flags']) else
               80 if row['stages']['agreement']['reasons'][0] in {'MISSING_IN_ONE','MISSING_IN_MULTIPLE'} else
               70 if row['stages']['terms']['status']=='HOLD' else 60 if 'ASR_METADATA_OVERLAP' in row['stages']['speaker']['reasons'] else
               50 if row['stages']['additional']['status']=='HOLD' else 30 if not auto else 0)
        row['priority_score']=score;row['priority']='high' if score>=60 else 'normal' if score else 'low'
        agreement_reasons = set(row.get('stages', {}).get('agreement', {}).get('reasons', []))
        agreement_status = next((value for value in ('AGREED', 'PARTIAL_AGREEMENT', 'DISAGREEMENT', 'MISSING_IN_ONE', 'MISSING_IN_MULTIPLE', 'UNALIGNED', 'INSUFFICIENT_EVIDENCE') if value in agreement_reasons), None)
        triage = review_priority({
            'kind': row.get('kind'),
            'status': agreement_status,
            'flags': row.get('flags', []),
            'start_ms': row.get('start_ms'),
            'end_ms': row.get('end_ms'),
        })
        row['priority_reasons'] = triage['reasons']
        row['priority_reason_labels'] = triage['reason_labels']
        row['review_dimensions'] = triage['dimensions']
        row['needs_review']=not human
    eight_stages = {}
    for name in EIGHT_STAGES:
        counts = {status: sum(row.get('pipeline_stages', {}).get(name, {}).get('status') == status for row in rows)
                  for status in ('PASS', 'HOLD', 'NOT_ANALYZED', 'NOT_REQUESTED')}
        denominator = counts['PASS'] + counts['HOLD']
        eight_stages[name] = {**counts, 'denominator': denominator,
                              'pass_rate': counts['PASS'] / denominator if denominator else None}
    return {'total_units':len(rows),'stages':stages,'eight_stages':eight_stages,'cumulative':cumulative,
            'automatic_candidates':sum(row['automatic_candidate'] for row in rows),'human_confirmed':sum(row['human_confirmed'] for row in rows),
            'needs_review':sum(row['needs_review'] for row in rows),'high_priority':sum(row['priority']=='high' for row in rows),
            'normal_priority':sum(row['priority']=='normal' for row in rows),'low_priority':sum(row['priority']=='low' for row in rows),
            'human_confirmation_rate':sum(row['human_confirmed'] for row in rows)/len(rows) if rows else None}


class ValidationPipeline:
    def __init__(self,review,catalog,operations,study):
        self.review,self.catalog,self.operations,self.study=review,catalog,operations,study
        self.jobs,self.transcription=review.jobs,review.transcription
        self.repo=RetentionRepository(self.jobs.projects)

    def prefix(self,pid,jid,rid):
        try: pid,jid,rid=(str(UUID(v)) for v in (pid,jid,rid))
        except (ValueError,TypeError): raise HTTPException(404,'검증 보고서를 찾을 수 없습니다.') from None
        return f'projects/{pid}/jobs/{jid}/runs/{rid}/validation_reports'

    def capture(self,pid,jid,rid,payload,user):
        project=self.study.authorize(pid,user)
        job=self.jobs.repo.get(pid,jid);run=self.transcription.repo.get(pid,jid,rid)
        catalog=self.catalog.current();terms=list(dict.fromkeys([*payload.glossary,*(t['term'] for t in catalog['terms'])]))
        comparison=analyze_run(self.transcription,pid,jid,rid,user,terms)
        comparison['review_anchor']=anchor_provider(run)
        review=self.review.get(pid,jid,rid,user) if successful_providers(run) else None
        capture={'source_sha256':run['source_sha256'],'result_hashes':comparison['result_hashes'],'run_revision':run['revision'],'mode':run['mode'],
            'catalog':{key:catalog.get(key) for key in ('revision','version_id','content_sha256','source','term_count')},
            'boundary_reconstruction': comparison.get('boundary_reconstruction'),
            'review':({'structure_revision':review['structure_revision'],'segment_revisions':review['all_segment_revisions'],
                       'content_sha256':sha(review['segments'])} if review else None),
            'options':{'glossary':payload.glossary,'perform_vad':payload.perform_vad,'vad_mode':payload.vad_mode}}
        return project,job,run,catalog,comparison,review,capture

    def build(self,pid,jid,rid,payload,user):
        project,job,run,catalog,comparison,review,capture=self.capture(pid,jid,rid,payload,user)
        fingerprint=sha(capture)
        vad=None;reason='VAD_NOT_REQUESTED';vad_evidence=None
        if payload.parent_report_id:
            parent=self.get(pid,jid,rid,str(payload.parent_report_id),user)
            if parent['result']['source_fingerprint']!=fingerprint: raise HTTPException(409,'전사/검토/용어/검사 설정이 바뀌었습니다. 전체 검증을 새로 실행하세요.')
            rows=context_check(parent['result']['units'],payload.selected_units)
            vad_evidence=parent['result']['vad'];reason=parent['result']['vad_reason']
        else:
            if run['mode']=='mock': reason='MOCK_TEXT_NOT_FROM_AUDIO'
            elif payload.perform_vad:
                try: vad=analyze_speech(self.jobs,job,payload.vad_mode)
                except HTTPException as error:
                    if error.status_code not in {404,422,429,503,504}: raise
                    reason={404:'ORIGINAL_AUDIO_UNAVAILABLE',422:'VAD_ANALYSIS_FAILED',429:'VAD_BUSY',503:'VAD_ENGINE_UNAVAILABLE',504:'VAD_TIMEOUT'}[error.status_code]
                if vad is not None:
                    reason=None;vad_evidence={'sha256':sha(vad),'engine':vad['engine'],'mode':vad['mode'],'duration_ms':vad['duration_ms'],
                                              'interval_count':len(vad['intervals']),'intervals':vad['intervals'],'classified_voiced_ms':vad['classified_voiced_ms']}
                    # Rebuild only the evidence layer with observed VAD
                    # boundaries. Provider originals and saved review remain
                    # immutable; the second pass is local and deterministic.
                    comparison=analyze_run(
                        self.transcription, pid, jid, rid, user, comparison.get('glossary', list(payload.glossary)),
                        vad_intervals=vad['intervals'],
                    )
                    capture['boundary_reconstruction']=comparison.get('boundary_reconstruction')
            rows=classify(comparison,review,catalog,vad,reason)
            fingerprint=sha(capture)
        summary=summarize(rows)
        result={'schema_version':1,'algorithm':'six-evidence-stages-v1','stage_schema_version':2,
                'stage_definitions': list(EIGHT_STAGES), 'source_fingerprint':fingerprint,'capture':capture,
                'mode':run['mode'],'vad':vad_evidence,'vad_reason':reason,'units':rows,'summary':summary,
                'parent_report_id':str(payload.parent_report_id) if payload.parent_report_id else None,'selected_units':payload.selected_units,
                'external_asr_calls':0,'official_curriculum_verified':False,'automatic_is_human_confirmation':False,
                'limitations':['catalog_origin_is_researcher_supplied_not_officially_verified','VAD_is_a_candidate_not_speech_truth',
                               'speaker_check_uses_ASR_metadata_not_acoustic_diarization','local_context_adds_no_independent_recognition',
                               'observed_saved_versions_not_a_global_atomic_snapshot']}
        if len(pack(result))>680000: raise HTTPException(413,'검증 보고서가 680KB를 넘습니다. 더 짧은 실행으로 나누세요. 일부만 저장하지 않았습니다.')
        return run,result,project

    def preview(self,pid,jid,rid,payload,user):
        _,result,project=self.build(pid,jid,rid,payload,user)
        return {'result':result,'result_sha256':sha(result),'writable':project['owner_uid']==user.uid and user.role in {'admin','researcher'} and not project['archived']}

    @staticmethod
    def verified(row):
        try:
            valid=(sha(row['input'])==row['request_fingerprint'] and sha(row['result'])==row['result_sha256'] and
                   sha({key:value for key,value in row.items() if key not in {'report_sha256','bytes','request_fingerprint'}})==row['report_sha256'])
        except (KeyError,ValueError,TypeError): valid=False
        if not valid: raise HTTPException(409,'저장 검증 보고서의 무결성을 확인할 수 없습니다.')
        return {key:value for key,value in row.items() if key!='request_fingerprint'}

    def create(self,pid,jid,rid,payload,user):
        self.study.authorize(pid,user,True);prefix=self.prefix(pid,jid,rid)
        identifier=str(uuid5(NAMESPACE_URL,f'pipeline:v1:{pid}:{jid}:{rid}:{user.uid}:{payload.request_id}'));path=prefix+'/'+identifier
        data=payload.model_dump(mode='json',exclude={'request_id'});fingerprint=sha(data);existing=self.repo.get(path)
        if existing:
            if existing['request_fingerprint']!=fingerprint or existing['owner_uid']!=user.uid: raise HTTPException(409,'같은 저장 요청의 내용이 다릅니다.')
            return self.get(pid,jid,rid,identifier,user)
        run,result,_=self.build(pid,jid,rid,payload,user)
        if result['source_fingerprint']!=payload.source_fingerprint or sha(result)!=payload.expected_result_sha256:
            raise HTTPException(409,'검증 근거가 바뀌었습니다. 미리보기를 다시 확인하세요.')
        row={'id':identifier,'project_id':pid,'job_id':jid,'run_id':rid,'owner_uid':user.uid,'label':payload.label,'created_at':now(),
             'revision':1,'read_only':True,'input':data,'request_fingerprint':fingerprint,'result':result,'result_sha256':sha(result)}
        row['report_sha256']=sha({key:value for key,value in row.items() if key!='request_fingerprint'});row['bytes']=len(pack(row))
        if row['bytes']>700000: raise HTTPException(413,'저장 검증 보고서의 700KB 한도를 초과했습니다.')
        project='projects/'+pid;run_path=prefix.rsplit('/',1)[0]
        def change(rows):
            StudyTiming.profile(rows['users/'+user.uid],True)
            current_project=rows[project];current=rows[run_path]
            if not current_project or current_project['owner_uid']!=user.uid: raise HTTPException(404,'검증 보고서를 찾을 수 없습니다.')
            if current_project.get('archived'): raise HTTPException(409,'보관한 프로젝트에는 새 보고서를 저장할 수 없습니다.')
            if rows[path]:
                if rows[path]['request_fingerprint']!=fingerprint: raise HTTPException(409,'같은 저장 요청의 내용이 다릅니다.')
                return rows[path],[]
            if not current or current['revision']!=run['revision'] or current['source_sha256']!=run['source_sha256']:
                raise HTTPException(409,'실행 버전이 바뀌었습니다.')
            return row,[(path,row,True)]
        self.repo.atomic(['users/'+user.uid,project,run_path,path],change)
        return self.get(pid,jid,rid,identifier,user)

    def get(self,pid,jid,rid,identifier,user):
        self.study.authorize(pid,user);row=self.repo.get(self.prefix(pid,jid,rid)+'/'+str(UUID(identifier)))
        if not row: raise HTTPException(404,'검증 보고서를 찾을 수 없습니다.')
        return self.verified(row)

    def listing(self,pid,jid,rid,user,cursor=''):
        self.study.authorize(pid,user);prefix=self.prefix(pid,jid,rid);kind='validation-reports:'+prefix
        after=self.operations.decode_cursor(cursor,kind,user.uid)
        if after and not after.startswith(prefix+'/'): raise HTTPException(409,'보고서 페이지 범위가 다릅니다.')
        rows=self.repo.list(prefix,after or '',20);items=[]
        for _,row in rows[:20]:
            value=self.verified(row);items.append({key:value[key] for key in ('id','label','created_at','report_sha256')})
        return {'items':items,'next_cursor':self.operations.encode_cursor(kind,rows[19][0],user.uid) if len(rows)>20 else None}

    @staticmethod
    def export(row,format):
        if format=='json': return json.dumps(row,ensure_ascii=False,indent=2),'application/json'
        output=io.StringIO(newline='');writer=csv.writer(output)
        writer.writerow(['report_id','mode','unit_id','kind','start_ms','end_ms','priority','automatic_candidate','human_confirmed','stage','status','reasons','provider','text'])
        for unit in row['result']['units']:
            base=[row['id'],row['result']['mode'],unit['id'],unit['kind'],unit['start_ms'],unit['end_ms'],unit['priority'],unit['automatic_candidate'],unit['human_confirmed']]
            for key,value in unit['stages'].items(): writer.writerow([*base,key,value['status'],';'.join(value['reasons']),'',''])
            for candidate in unit['candidates']: writer.writerow([*base,'source','','',candidate['provider'],safe_cell(candidate['text'])])
        return '\ufeff'+output.getvalue(),'text/csv'
