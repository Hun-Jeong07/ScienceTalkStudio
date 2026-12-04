"""Content-free access observations. Disabled unless an explicit retention policy is configured."""
import hashlib
import hmac
import json
import sqlite3
import time
import threading
from uuid import UUID, uuid4

from fastapi import HTTPException
from app.repositories.access_audit import AuditRepository, AuditUnavailable
from app.security.permissions import require_admin, require_approved

INSPECTION={'/api/v1/access-audit/mine','/api/v1/admin/access-audit'}
ROLES={'admin','researcher','collaborator','pending'}
METHODS={'GET','HEAD','POST','PUT','PATCH','DELETE','OPTIONS'}


def action(request):
    route=getattr(request.scope.get('route'),'path','')
    if not route.startswith('/api/v1/'): return 'UNMATCHED'
    if '/exports/' in route or route.endswith('/export'): return 'EXPORT'
    if route.endswith('/audio') and request.method in {'GET','HEAD'}: return 'AUDIO_READ'
    if '/admin/' in route: return 'ADMINISTRATION'
    if '/transcript' in route:
        if request.method in {'GET','HEAD'}: return 'REVIEW_READ'
        if route.endswith(('/term-statistics','/science-terms','/coverage','/duplicates')): return 'ANALYSIS'
        return 'REVIEW_WRITE'
    if '/snapshots' in route: return 'SNAPSHOT'
    if '/study-sessions' in route: return 'STUDY'
    if '/retention' in route or '/deletion-requests' in route: return 'RETENTION'
    if '/runs' in route: return 'ASR'
    if '/jobs' in route: return 'UPLOAD'
    if '/projects' in route: return 'PROJECT'
    if '/dashboard/' in route: return 'WORK_LIST'
    if route.endswith('/me'): return 'SESSION'
    if '/science-terms' in route: return 'CATALOG'
    return 'SYSTEM'


class AccessAudit:
    def __init__(self, settings, operations, clock=time.time):
        self.settings,self.operations,self.clock=settings,operations,clock
        self.enabled=settings.access_audit_enabled; self.last_error=None
        self.stopped=threading.Event(); self.worker=None
        self.key=bytes.fromhex(settings.access_audit_key.get_secret_value()) if self.enabled else b''
        namespace=hashlib.sha256((settings.auth_mode+':'+settings.firebase_project_id).encode()).hexdigest()[:20]
        self.repo=AuditRepository(settings.local_data_dir.resolve()/'access-audit'/namespace/'events.sqlite3',self.key)
        self.policy_ref=hashlib.sha256(json.dumps([settings.access_audit_retention_days,settings.access_audit_authority.strip()]).encode()).hexdigest()

    def reference(self, kind, value):
        return hmac.new(self.key,(kind+':'+value).encode(),hashlib.sha256).hexdigest() if value else None

    def eligible(self, request):
        return self.enabled and request.method!='OPTIONS' and request.url.path.startswith('/api/v1/') and request.url.path not in INSPECTION

    def prune(self):
        if not self.enabled: return 0
        try: return self.repo.prune(int(self.clock()))
        except (sqlite3.Error,OSError,AuditUnavailable,ValueError):
            self.last_error='CLEANUP'; return 0

    def start(self):
        if not self.enabled or self.worker is not None and self.worker.is_alive(): return
        self.stopped.clear()
        def run():
            while not self.stopped.is_set():
                self.prune()
                self.stopped.wait(60)
        self.worker=threading.Thread(target=run,daemon=True,name='access-audit-retention')
        self.worker.start()

    def stop(self):
        self.stopped.set()
        if self.worker is not None:
            self.worker.join(timeout=3)
            if not self.worker.is_alive(): self.worker=None

    def reserve(self, request):
        if not self.eligible(request): return None
        identifier=str(uuid4()); stamp=int(self.clock())
        try:
            self.repo.reserve(identifier,stamp,stamp+self.settings.access_audit_retention_days*86400,self.policy_ref,
                              request.method if request.method in METHODS else 'OTHER',self.settings.access_audit_max_records)
            return identifier
        except (sqlite3.Error,OSError,AuditUnavailable,ValueError) as error:
            self.last_error=error.code if isinstance(error,AuditUnavailable) else 'STORAGE'
            raise HTTPException(503,'접근 기록 저장소를 확인할 수 없어 요청을 시작하지 않았습니다.') from None

    def finish(self, identifier, request, status):
        if identifier is None: return
        identity=getattr(request.state,'audit_identity',None) or {}
        refs={}
        for key in ('project','job','run'):
            value=request.path_params.get(key+'_id')
            try: value=str(UUID(str(value)))
            except (ValueError,TypeError,AttributeError): value=None
            refs[key+'_ref']=self.reference(key,value)
        changes={'finished':int(self.clock()),'action':action(request),'status':status,
                 'actor_ref':self.reference('actor',identity.get('uid')),
                 'role':identity.get('role') if identity.get('role') in ROLES else None,
                 'approved':int(identity['approved']) if type(identity.get('approved')) is bool else None,**refs}
        try: self.repo.finish(identifier,changes)
        except Exception as error:
            self.last_error=error.code if isinstance(error,AuditUnavailable) else 'STORAGE'
            # The durable STARTED entry remains. Do not turn an already-committed
            # research mutation into a misleading retryable 503 response.

    def bind(self, request):
        identifier=getattr(request.state,'audit_id',None)
        if identifier is None: return
        identity=request.state.audit_identity
        changes={'actor_ref':self.reference('actor',identity['uid']),'role':identity['role'],'approved':int(identity['approved'])}
        try: self.repo.bind(identifier,changes)
        except (sqlite3.Error,OSError,AuditUnavailable,ValueError) as error:
            self.last_error=error.code if isinstance(error,AuditUnavailable) else 'STORAGE'
            raise HTTPException(503,'계정의 접근 기록을 저장할 수 없어 요청을 진행하지 않았습니다.') from None

    def listing(self, user, admin=False, cursor='', view='all', limit=20):
        (require_admin if admin else require_approved)(user)
        scope='admin' if admin else 'mine'
        policy={'enabled':self.enabled,'retention_days':self.settings.access_audit_retention_days if self.enabled else None,
                'authority_configured':bool(self.settings.access_audit_authority.strip()),'storage':'server_private_sqlite',
                'auth_mode':self.settings.auth_mode,'app_check':'not_configured','completion_scope':'response_headers','last_error':self.last_error}
        if not self.enabled: return {'items':[],'next_cursor':None,'scope':scope,'policy':policy}
        anchor=after=None
        if cursor:
            try:
                value=json.loads(self.operations.decode_cursor(cursor,'access-audit:'+scope+':'+view,user.uid))
                anchor,after,expiry=value
                if (type(anchor) is not int or type(after) is not int or not 0<after<=anchor or type(expiry) is not int or expiry<int(self.clock())): raise ValueError()
            except (ValueError,TypeError): raise HTTPException(409,'접근 기록 페이지가 만료됐습니다. 처음부터 불러오세요.') from None
        else: expiry=int(self.clock())+900
        try:
            rows,anchor=self.repo.page(None if admin else self.reference('actor',user.uid),anchor,after,view,limit,int(self.clock()))
        except (sqlite3.Error,OSError,AuditUnavailable,ValueError):
            raise HTTPException(503,'접근 기록을 검증할 수 없습니다. 서버 설정과 저장소를 확인하세요.') from None
        items=[{key:value for key,value in row.items() if key not in {'mac','policy_ref'}} for row in rows[:limit]]
        token=self.operations.encode_cursor('access-audit:'+scope+':'+view,json.dumps([anchor,items[-1]['seq'],expiry]),user.uid) if len(rows)>limit else None
        return {'items':items,'next_cursor':token,'scope':scope,'policy':policy}
