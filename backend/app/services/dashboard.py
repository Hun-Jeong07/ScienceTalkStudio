"""Progressively enumerate authorized work, without changing jobs or ASR queues."""
import time
from typing import Literal

from fastapi import HTTPException
from pydantic import Field, ValidationError

from app.repositories.dashboard import DashboardRepository
from app.schemas.models import StrictModel, now
from app.services.operations import digest
from app.services.review_source import successful_providers

MAX_SEGMENTS = 2000
MAX_STEPS = 60


class Position(StrictModel):
    project: str = Field(max_length=128)
    job: str = Field(default='', max_length=128)
    run: str = Field(default='', max_length=128)
    phase: Literal['job', 'runs'] = 'job'
    expires: int


class DashboardService:
    def __init__(self, review, operations, clock=time.time):
        self.review, self.jobs = review, review.jobs
        self.projects, self.runs = self.jobs.projects, review.transcription.repo
        self.operations, self.clock = operations, clock
        self.repo = DashboardRepository(self.projects, self.jobs.repo, self.runs)

    def scope(self, user, archived):
        projects = sorted(self.projects.list_projects(user.uid, archived), key=lambda p: p['id'])
        kind = 'dashboard:v1:'+digest([archived, [(p['id'], p['revision']) for p in projects]])
        return projects, kind

    def review_state(self, pid, jid, run, user):
        unknown = {'state':'UNAVAILABLE', 'total_segments':None, 'reviewed_segments':None, 'reason':'SOURCE_UNAVAILABLE'}
        if not successful_providers(run):
            return {**unknown, 'state':'NOT_AVAILABLE', 'reason':'NO_EDITABLE_RESULT'}
        try:
            _, _, current, _, originals = self.review.source(pid, jid, run['id'], user)
            metadata, records = self.repo.review_snapshot(self.review.repo, current, MAX_SEGMENTS)
            if len(originals) > MAX_SEGMENTS or len(records) > MAX_SEGMENTS:
                return {**unknown, 'reason':'OVERVIEW_LIMIT'}
            active, _, _ = self.review.repo.project(current, originals, metadata, records)
            if len(active) > MAX_SEGMENTS:
                return {**unknown, 'reason':'OVERVIEW_LIMIT'}
            if not active:
                return {**unknown, 'reason':'NO_ACTIVE_SEGMENTS'}
            reviewed = sum(s['status']=='REVIEWED' and bool(s.get('reviewed_by')) and bool(s['text'].strip()) for s in active)
            return {'state':'REVIEWED' if reviewed==len(active) else 'NEEDS_REVIEW',
                    'total_segments':len(active), 'reviewed_segments':reviewed, 'reason':None}
        except ValidationError:
            return {**unknown, 'reason':'SOURCE_INVALID'}
        except HTTPException as error:
            if error.status_code not in {404,409}: raise
            # A second access check distinguishes missing/tampered results from
            # revoked sharing; never return the old row after access loss.
            self.jobs.access(pid, user)
            return unknown

    def row(self, project, job, user, run=None):
        pid, jid = project['id'], job['id']
        row = {'id':f"{pid}:{jid}:{run['id'] if run else 'upload'}", 'kind':'run' if run else 'upload',
               'project_id':pid, 'job_id':jid, 'run_id':run['id'] if run else None,
               'project_title':project['title'], 'file_name':job['file_name'],
               'shared':project['owner_uid']!=user.uid, 'archived':project['archived'],
               'status':run['status'] if run else job['status'], 'mode':run['mode'] if run else None,
               'created_at':(run or job)['created_at'], 'updated_at':(run or job)['updated_at'],
               'review':None, 'can_open_review':False}
        if run:
            row['review'] = self.review_state(pid, jid, run, user)
            row['can_open_review'] = row['review']['state'] in {'REVIEWED','NEEDS_REVIEW'}
        return row

    def listing(self, user, archived=False, cursor='', limit=20):
        projects, kind = self.scope(user, archived)
        if cursor:
            try:
                position = Position.model_validate_json(self.operations.decode_cursor(cursor, kind, user.uid))
                if position.expires < self.clock() or position.project not in {p['id'] for p in projects}:
                    raise ValueError()
            except (ValueError, TypeError, ValidationError):
                raise HTTPException(409, '작업 목록이 바뀌었거나 만료됐습니다. 처음부터 불러오세요.') from None
        elif projects:
            position = Position(project=projects[0]['id'], expires=int(self.clock())+900)
        else:
            position = None
        items = []; steps = 0
        while position and len(items) < limit and steps < MAX_STEPS:
            steps += 1
            project = next(p for p in projects if p['id']==position.project)
            self.jobs.access(project['id'], user)
            if position.phase == 'job':
                job = self.repo.next_record(project['id'], after=position.job)
                if not job:
                    index = projects.index(project)+1
                    position = Position(project=projects[index]['id'], expires=position.expires) if index<len(projects) else None
                    continue
                items.append(self.row(project, job, user))
                position = position.model_copy(update={'job':job['id'], 'phase':'runs', 'run':''})
                continue
            try:
                job = self.jobs.repo.get(project['id'], position.job)
            except HTTPException as error:
                if error.status_code != 404: raise
                position = position.model_copy(update={'phase':'job','run':''})
                continue
            run = self.repo.next_record(project['id'], job['id'], position.run)
            if not run:
                position = position.model_copy(update={'phase':'job','run':''})
                continue
            items.append(self.row(project, job, user, run))
            position = position.model_copy(update={'run':run['id']})
        # Membership, project archival and edits to the project can change while
        # enumerating nested records. Restart rather than mix two access scopes.
        if self.scope(user, archived)[1] != kind:
            raise HTTPException(409, '프로젝트 접근 범위가 바뀌었습니다. 처음부터 불러오세요.')
        token = self.operations.encode_cursor(kind, position.model_dump_json(), user.uid) if position else None
        return {'items':items, 'next_cursor':token, 'scope':{'archived':archived,'project_count':len(projects),
                'enumeration_complete':position is None, 'ordering':'project_job_run_id',
                'review_source':'active_server_saved_segments','max_overview_segments':MAX_SEGMENTS}, 'observed_at':now()}
