"""Bounded, process-local sliding windows for the current single-process local server."""
from collections import OrderedDict, deque
import hashlib
import math
import threading
import time
from fastapi import HTTPException


class RequestLimits:
    def __init__(self, operations, clock=time.monotonic):
        self.operations = operations; self.clock = clock
        self.lock = threading.RLock(); self.windows = OrderedDict()

    def check(self, checks):
        stamp = self.clock()
        with self.lock:
            # Fixed bucket cardinality and expiry; no token, IP or UID is stored in plaintext.
            while self.windows:
                key, window = next(iter(self.windows.items()))
                if window and window[-1] > stamp-60: break
                self.windows.pop(key)
            prepared = []
            for kind, identity, limit in checks:
                key = kind+':'+hashlib.sha256(identity.encode()).hexdigest()
                if key not in self.windows and len(self.windows) >= 8192:
                    raise HTTPException(429, '요청이 많습니다. 잠시 후 다시 시도하세요.', headers={'Retry-After': '60'})
                window = self.windows.setdefault(key, deque())
                while window and window[0] <= stamp-60: window.popleft()
                if len(window) >= limit:
                    delay = max(1, math.ceil(window[0]+60-stamp))
                    raise HTTPException(429, '요청이 많습니다. 잠시 후 다시 시도하세요.', headers={'Retry-After': str(delay)})
                prepared.append((key, window))
            # Denied multi-bucket requests consume no additional user quota.
            for key, window in prepared:
                window.append(stamp); self.windows.move_to_end(key)

    def before_auth(self, request):
        if request.method != 'OPTIONS' and request.url.path.startswith('/api/'):
            self.check([('client', request.client.host if request.client else 'unknown', 1200)])

    def before_profile(self, request, uid):
        limits = self.operations.cached_limits()
        checks = [('user', uid, limits['api_per_minute'])]
        path = request.url.path
        if (request.method == 'GET' and (path.endswith('/duplicates') or path == '/api/v1/dashboard/work' or path.endswith('/evaluation/sources')) or request.method == 'POST' and path.endswith(('/duplicates/resolve','/duplicates/restore'))):
            checks.append(('analysis', uid, limits['analysis_per_minute']))
        if request.method == 'POST':
            if path.endswith(('/term-statistics', '/science-terms', '/coverage', '/comparison', '/evaluation', '/science-terms/preview', '/speech-analysis', '/retention/preview', '/preview', '/decision', '/deletion-requests', '/snapshots', '/evaluation/reports', '/validation/reports')) or '/snapshots/' in path and path.endswith('/resume'):
                checks.append(('analysis', uid, limits['analysis_per_minute']))
            if path.endswith(('/jobs', '/runs', '/runs/cloudflare', '/runs/multi', '/projects', '/deletion-requests', '/snapshots', '/study-sessions', '/evaluation/reports', '/validation/reports')):
                checks.append(('create', uid, limits['create_per_minute']))
        self.check(checks)
