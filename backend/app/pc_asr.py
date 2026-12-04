"""Separate PC-only ASR application. Never imports Firebase or cloud ASR services."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from uuid import UUID, uuid4

MAX_BYTES = 100 * 1024 * 1024


def save(path, value, exclusive=False):
    body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')
    if exclusive:
        with path.open('xb') as stream:
            stream.write(body)
        return
    temporary = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    with temporary.open('xb') as stream:
        stream.write(body)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


@contextmanager
def no_network():
    """Worker-only Python networking guard; never used in the HTTP server process."""
    previous_socket, previous_connection = socket.socket, socket.create_connection
    class OfflineSocket(previous_socket):
        def connect(self, *args, **kwargs):
            raise RuntimeError('LOCAL_ASR_NETWORK_DISABLED')
        def connect_ex(self, *args, **kwargs):
            raise RuntimeError('LOCAL_ASR_NETWORK_DISABLED')
    def denied(*args, **kwargs):
        raise RuntimeError('LOCAL_ASR_NETWORK_DISABLED')
    socket.socket, socket.create_connection = OfflineSocket, denied
    try:
        yield
    finally:
        socket.socket, socket.create_connection = previous_socket, previous_connection


def worker(folder, model_directory):
    # Only the pre-downloaded model is loaded. No Hub download during inference.
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                      HF_HUB_DISABLE_TELEMETRY='1', DO_NOT_TRACK='1',
                      OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
    meta = read(folder / 'job.json')
    started = time.time()
    def progress(state, seconds=0, count=0, error=None):
        save(folder / 'progress.json', {'status': state, 'processed_seconds': seconds,
             'duration_seconds': meta['duration_seconds'], 'segment_count': count,
             'elapsed_seconds': round(time.time()-started, 1), 'error': error})
    decoded = folder / 'decoded.wav'
    segments = []
    try:
        with no_network():
            from app.services.audio_storage import file_lock
            with file_lock(folder.parent / '.engine.lock'):
                if (folder / 'cancel.request').exists():
                    progress('CANCELLED')
                    return
                if not all((model_directory/name).is_file() for name in ('model.bin','config.json','tokenizer.json','vocabulary.txt')):
                    raise RuntimeError('LOCAL_MODEL_MISSING')
                progress('LOADING_MODEL')
                from faster_whisper import WhisperModel
                model = WhisperModel(str(model_directory), device='cpu', compute_type='int8',
                                     cpu_threads=max(1, min(6, (os.cpu_count() or 2)-1)),
                                     num_workers=1, local_files_only=True)
                source = folder / ('original.' + meta['format'])
                with source.open('rb') as stream:
                    if hashlib.file_digest(stream, 'sha256').hexdigest() != meta['sha256']:
                        raise RuntimeError('SOURCE_CHANGED')
                subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-n', '-protocol_whitelist', 'file,pipe',
                                '-f', meta['format'], '-i', str(source), '-map', '0:a:0', '-ac', '1',
                                '-ar', '16000', '-c:a', 'pcm_s16le', str(decoded)], check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300,
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                progress('TRANSCRIBING')
                generated, _ = model.transcribe(str(decoded), language='ko', beam_size=5,
                                                vad_filter=True, condition_on_previous_text=False,
                                                temperature=0, word_timestamps=False)
                for part in generated:
                    if (folder / 'cancel.request').exists():
                        progress('CANCELLED', segments[-1]['end_ms']/1000 if segments else 0, len(segments))
                        return
                    segments.append({'id': 's'+str(len(segments)+1), 'start_ms': round(part.start*1000),
                                     'end_ms': round(part.end*1000), 'text': part.text, 'speaker': None})
                    save(folder / 'partial.json', {'segments': segments})
                    progress('TRANSCRIBING', part.end, len(segments))
                if (folder / 'cancel.request').exists():
                    progress('CANCELLED', segments[-1]['end_ms']/1000 if segments else 0, len(segments))
                    return
                result = {'schema_version': 1, 'mode': 'local', 'engine': 'faster-whisper', 'model': 'small',
                          'language': 'ko', 'source_sha256': meta['sha256'], 'segments': segments}
                save(folder / 'asr-original.json', result, exclusive=True)
                save(folder / 'review.json', {'revision': 1, 'segments': segments, 'edits': []}, exclusive=True)
                progress('COMPLETED', meta['duration_seconds'], len(segments))
    except Exception as error:
        # Recognition text, filenames, credentials, and exception bodies are never logged.
        progress('FAILED', segments[-1]['end_ms']/1000 if segments else 0, len(segments), type(error).__name__)
    finally:
        if decoded.is_file() and not decoded.is_symlink():
            decoded.unlink()


class LocalJobs:
    def __init__(self, root, model, launch=True):
        self.root, self.model, self.launch = Path(root).resolve(), Path(model).resolve(), launch
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()

    def folder(self, identifier):
        folder = self.root / str(UUID(identifier))
        if not folder.is_dir() or folder.is_symlink():
            raise ValueError('작업을 찾을 수 없습니다.')
        return folder

    def snapshot(self, identifier, text=False):
        folder = self.folder(identifier)
        meta, state = read(folder/'job.json'), read(folder/'progress.json')
        value = {'id': meta['id'], 'file_name': meta['file_name'], 'bytes': meta['bytes'], **state,
                 'external_calls': 0, 'mode': 'local'}
        if text:
            review = folder/'review.json'
            value.update(read(review) if review.exists() else {**read(folder/'partial.json'), 'revision': None, 'edits': []})
        return value

    def listing(self):
        return [self.snapshot(path.name) for path in sorted(self.root.iterdir(), reverse=True)
                if path.is_dir() and (path/'job.json').is_file() and (path/'progress.json').is_file()]

    def add(self, temporary, filename):
        with self.lock:
            if any(item['status'] in {'QUEUED', 'LOADING_MODEL', 'TRANSCRIBING'} for item in self.listing()):
                raise ValueError('진행 중인 전사가 끝난 뒤 새 파일을 시작하세요.')
            suffix = Path(filename).suffix.lower().lstrip('.')
            if suffix not in {'mp3', 'wav'} or not 0 < temporary.stat().st_size <= MAX_BYTES:
                raise ValueError('100MB 이하 MP3 또는 WAV 파일을 선택하세요.')
            probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe',
                               '-f', suffix, '-show_entries', 'format=duration', '-of', 'json', str(temporary)],
                               stderr=subprocess.DEVNULL, timeout=30,
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0))
            duration = float(probe['format']['duration'])
            if not 0 < duration <= 7200:
                raise ValueError('2시간 이하 음성을 선택하세요.')
            identifier = str(uuid4());folder = self.root/identifier;folder.mkdir(mode=0o700)
            original = folder/('original.'+suffix)
            shutil.copyfile(temporary, original)
            with original.open('rb') as stream: fingerprint = hashlib.file_digest(stream, 'sha256').hexdigest()
            save(folder/'job.json', {'id': identifier, 'file_name': Path(filename).name[:180],
                 'format': suffix, 'bytes': original.stat().st_size, 'sha256': fingerprint,
                 'duration_seconds': duration, 'created_at': datetime.now(timezone.utc).isoformat()})
            save(folder/'partial.json', {'segments': []})
            save(folder/'progress.json', {'status': 'QUEUED', 'processed_seconds': 0,
                 'duration_seconds': duration, 'segment_count': 0, 'elapsed_seconds': 0, 'error': None})
            if self.launch:
                with (folder/'worker.log').open('xb') as log:
                    subprocess.Popen([sys.executable, '-m', 'app.pc_asr', '--worker', str(folder),
                                      '--model', str(self.model)], stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=subprocess.STDOUT,
                                     creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
                                     start_new_session=os.name != 'nt')
            return self.snapshot(identifier)

    def edit(self, identifier, revision, changes):
        with self.lock:
            folder = self.folder(identifier)
            if read(folder/'progress.json')['status'] != 'COMPLETED':
                raise ValueError('전사가 완료된 뒤 수정할 수 있습니다.')
            current = read(folder/'review.json')
            if current['revision'] != revision:
                raise ValueError('저장본이 바뀌었습니다. 다시 불러오세요.')
            indexed = {item['id']: item for item in current['segments']}
            if set(changes) != set(indexed) or any(not isinstance(v, str) or len(v)>10000 for v in changes.values()):
                raise ValueError('발화 입력을 확인하세요.')
            for key, value in changes.items():
                if indexed[key]['text'] != value:
                    current['edits'].append({'segment_id': key, 'before': indexed[key]['text'], 'after': value,
                                              'at': datetime.now(timezone.utc).isoformat()})
                    indexed[key]['text'] = value
            current['revision'] += 1
            save(folder/'review.json', current)
            return self.snapshot(identifier, True)


def create_local_app(jobs, web, token=None, port=5180):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
    from fastapi.staticfiles import StaticFiles
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from urllib.parse import unquote
    token = token or secrets.token_hex(32)
    web = Path(web).resolve()
    app = FastAPI(title='ScienceTalk Studio PC', docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost', '127.0.0.1', 'testserver'])
    @app.middleware('http')
    async def boundary(request, call_next):
        if request.url.path.startswith('/api/'):
            origin = request.headers.get('origin')
            if origin and origin not in {f'http://localhost:{port}', f'http://127.0.0.1:{port}'}:
                return JSONResponse({'detail': '이 PC의 전사 화면에서 요청하세요.'}, status_code=403)
            if not secrets.compare_digest(request.headers.get('x-local-token',''), token):
                return JSONResponse({'detail': '전사 화면을 새로고침하세요.'}, status_code=401)
        result = await call_next(request)
        result.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
             'Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'self'; connect-src 'self'; media-src 'self' blob:; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'"})
        return result
    @app.exception_handler(RequestValidationError)
    async def invalid(request, error):
        return JSONResponse({'detail':'입력 형식을 확인하세요.'}, status_code=422)
    @app.exception_handler(ValueError)
    async def invalid_value(request, error):
        return JSONResponse({'detail':str(error)}, status_code=409)
    @app.get('/')
    def index():
        content = (web/'index.html').read_text(encoding='utf-8')
        return HTMLResponse(content.replace('</head>',f'<meta name="local-asr-token" content="{token}"></head>'))
    @app.get('/api/local/jobs')
    def listing(): return {'items':jobs.listing(), 'external_calls':0, 'model_ready':(jobs.model/'model.bin').is_file()}
    @app.post('/api/local/jobs')
    async def upload(request: Request):
        name = unquote(request.headers.get('x-file-name',''))
        if Path(name).suffix.lower() not in {'.mp3','.wav'}:
            raise HTTPException(415,'MP3 또는 WAV 파일을 선택하세요.')
        temporary = jobs.root/(uuid4().hex+'.upload')
        try:
            size=0
            with temporary.open('xb') as stream:
                async for chunk in request.stream():
                    size+=len(chunk)
                    if size>MAX_BYTES:raise HTTPException(413,'100MB 이하 파일을 선택하세요.')
                    stream.write(chunk)
            from starlette.concurrency import run_in_threadpool
            return await run_in_threadpool(jobs.add,temporary,name)
        finally:temporary.unlink(missing_ok=True)
    @app.get('/api/local/jobs/{identifier}')
    def detail(identifier: str): return jobs.snapshot(identifier, True)
    @app.get('/api/local/jobs/{identifier}/audio')
    def audio(identifier: str):
        folder=jobs.folder(identifier);meta=read(folder/'job.json')
        return FileResponse(folder/('original.'+meta['format']),media_type='audio/mpeg' if meta['format']=='mp3' else 'audio/wav')
    @app.patch('/api/local/jobs/{identifier}')
    async def edit(identifier: str, request: Request):
        body=await request.body()
        if len(body)>1500000:raise HTTPException(413,'저장 크기를 초과했습니다.')
        try:
            value=json.loads(body)
            if not isinstance(value,dict) or type(value.get('revision')) is not int or not isinstance(value.get('changes'),dict):raise ValueError()
        except (ValueError,TypeError):raise HTTPException(422,'저장 입력을 확인하세요.')
        return jobs.edit(identifier,value['revision'],value['changes'])
    @app.post('/api/local/jobs/{identifier}/cancel')
    def cancel(identifier: str):
        folder=jobs.folder(identifier)
        if read(folder/'progress.json')['status'] in {'QUEUED','LOADING_MODEL','TRANSCRIBING'}:
            (folder/'cancel.request').write_bytes(b'1')
        return {'cancel_requested':True}
    @app.get('/api/local/jobs/{identifier}/export')
    def export(identifier: str, format: str='txt'):
        folder=jobs.folder(identifier);current=jobs.snapshot(identifier,True)
        if format=='json':
            body=json.dumps({'review':current,'asr_original':read(folder/'asr-original.json') if (folder/'asr-original.json').exists() else None},ensure_ascii=False,indent=2)
        elif format=='txt': body='\n'.join(s['text'] for s in current['segments'])
        elif format=='srt':
            def stamp(ms):
                s,m=divmod(ms,1000);h,s=divmod(s,3600);minutes,s=divmod(s,60)
                return f'{h:02}:{minutes:02}:{s:02},{m:03}'
            body='\n\n'.join(f"{i+1}\n{stamp(s['start_ms'])} --> {stamp(s['end_ms'])}\n{s['text']}" for i,s in enumerate(current['segments']))
        else:raise HTTPException(422,'지원하지 않는 형식입니다.')
        return Response(body,media_type='application/json' if format=='json' else 'text/plain',
                        headers={'Content-Disposition':f'attachment; filename="sciencetalk-local.{format}"'})
    app.mount('/assets',StaticFiles(directory=web/'assets'),name='assets')
    return app


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--worker',type=Path)
    parser.add_argument('--model',type=Path,required=True)
    parser.add_argument('--data',type=Path)
    parser.add_argument('--web',type=Path)
    options=parser.parse_args()
    if options.worker:
        worker(options.worker.resolve(),options.model.resolve())
    else:
        if not options.data or not options.web:parser.error('--data and --web are required')
        if not (options.model/'model.bin').is_file():parser.error('Download the local model before starting')
        import uvicorn
        uvicorn.run(create_local_app(LocalJobs(options.data,options.model),options.web),host='127.0.0.1',
                    port=5180,workers=1,access_log=False,proxy_headers=False)
