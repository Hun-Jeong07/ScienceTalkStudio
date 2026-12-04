"""Read-only pages within already-authorized projects. No collection-group scans."""
from copy import deepcopy


class DashboardRepository:
    def __init__(self, projects, jobs, runs):
        self.projects, self.jobs, self.runs = projects, jobs, runs

    def next_record(self, project_id, job_id=None, after=''):
        if hasattr(self.projects, 'db'):
            collection = self.runs.collection(project_id, job_id) if job_id else self.jobs.collection(project_id)
            query = collection.order_by('__name__')
            if after:
                query = query.start_after({'__name__': collection.document(after)})
            docs = list(query.limit(1).stream())
            return {**docs[0].to_dict(), 'id': docs[0].id} if docs else None
        with self.projects.lock:
            data = self.projects.read()
            if job_id:
                records = data.get('transcription_runs', {}).get(project_id, {}).get(job_id, {})
            else:
                records = data.get('jobs', {}).get(project_id, {})
            keys = sorted(key for key in records if key > after)
            return deepcopy({**records[keys[0]], 'id': keys[0]}) if keys else None

    def review_snapshot(self, review, run, limit):
        # Review overlays can be much larger than a work-list row. Do not read
        # an unbounded segment collection or return a partial count as complete.
        if hasattr(self.projects, 'db'):
            from firebase_admin import firestore
            @firestore.transactional
            def read(transaction):
                metadata = review.structure_ref(run).get(transaction=transaction).to_dict() or {}
                docs = list(review.collection(run, 'segments').limit(limit+1).stream(transaction=transaction))
                return metadata, {d.id: d.to_dict() for d in docs}
            return read(self.projects.db.transaction(read_only=True))
        return review.snapshot(run)
