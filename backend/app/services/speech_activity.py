"""Local WebRTC GMM VAD, bounded disk PCM and reversible boundary suggestions. No ASR."""
import hashlib
from importlib.metadata import version, PackageNotFoundError
import json
import math
import subprocess
import tempfile
import threading
import time

from fastapi import HTTPException
from app.services.audio_storage import file_lock

RATE = 16000
FRAME_MS = 30
FRAME_BYTES = RATE * FRAME_MS // 1000 * 2
MIN_VOICED_MS = 150
SILENCE_MS = 300
PAD_MS = 100
MAX_SECONDS = 7200
MAX_PCM = (MAX_SECONDS + 1) * RATE * 2
MAX_INTERVALS = 20000
_generation = threading.BoundedSemaphore(1)


def engine_info():
    try:
        import webrtcvad
        installed = version('webrtcvad-wheels')
    except (ImportError, PackageNotFoundError):
        raise HTTPException(503, '서버의 고정 버전 WebRTC VAD 패키지를 설치하세요.') from None
    return {'name': 'WebRTC VAD', 'package': 'webrtcvad-wheels', 'version': installed,
            'classifier': 'GMM', 'sample_rate': RATE, 'frame_ms': FRAME_MS,
            'minimum_voiced_ms': MIN_VOICED_MS, 'minimum_silence_ms': SILENCE_MS, 'padding_ms': PAD_MS,
            'external_calls': 0}


def speech_intervals(pcm, mode, detector=None):
    if detector is None:
        import webrtcvad
        detector = webrtcvad.Vad(mode)
    intervals = []; start = None; last = 0; voiced = 0; samples = 0; frames = 0; positive_frames = 0; voiced_ms = 0
    deadline = time.monotonic()+30
    def finish():
        if start is not None and voiced >= MIN_VOICED_MS: intervals.append([start, last])
    while block := pcm.read(FRAME_BYTES):
        if len(block) % 2: raise ValueError('unaligned PCM')
        a = samples*1000//RATE; samples += len(block)//2; b = samples*1000//RATE; frames += 1
        positive = detector.is_speech(block.ljust(FRAME_BYTES, b'\0'), RATE)
        if positive:
            if start is None: start = a; voiced = 0
            last = b; voiced += b-a; voiced_ms += b-a; positive_frames += 1
        elif start is not None and b-last >= SILENCE_MS:
            finish(); start = None; voiced = 0
        if len(intervals) > MAX_INTERVALS or time.monotonic() > deadline: raise ValueError('VAD analysis limit')
    finish()
    duration = samples*1000//RATE
    padded = []
    for a,b in intervals:
        a,b = max(0,a-PAD_MS),min(duration,b+PAD_MS)
        if padded and a <= padded[-1][1]: padded[-1][1] = max(padded[-1][1],b)
        else: padded.append([a,b])
    return {'duration_ms': duration, 'frames': frames, 'positive_frames': positive_frames,
            'classified_voiced_ms': voiced_ms, 'intervals': padded}


def valid_cache(data, job, mode, engine):
    if (not isinstance(data,dict) or type(data.get('version')) is not int or data.get('version')!=1 or data.get('method')!='webrtc_vad'
            or type(data.get('mode')) is not int or data.get('mode')!=mode
            or data.get('engine')!=engine or data.get('source_sha256')!=job['sha256']
            or type(data.get('duration_ms')) is not int or not 0<data['duration_ms']<=MAX_SECONDS*1000
            or abs(data['duration_ms']-job['audio']['duration_seconds']*1000)>=1000
            or not isinstance(data.get('intervals'),list) or len(data['intervals'])>MAX_INTERVALS): return False
    if any(type(data.get(key)) is not int or data[key]<0 for key in ('frames','positive_frames','classified_voiced_ms')): return False
    if data['frames']<1 or not 0<=data['positive_frames']<=data['frames'] or data['classified_voiced_ms']>data['duration_ms']: return False
    if abs(data['frames']*FRAME_MS-data['duration_ms'])>FRAME_MS: return False
    end = -1
    for interval in data['intervals']:
        if (not isinstance(interval,list) or len(interval)!=2 or any(type(v) is not int for v in interval)
                or not 0<=interval[0]<interval[1]<=data['duration_ms'] or interval[0]<end): return False
        end=interval[1]
    return True


def analyze_speech(service, job, mode=1):
    if type(mode) is not int or mode not in range(4): raise HTTPException(422,'VAD 모드는 0~3입니다.')
    folder = service.storage.folder(job['id']); source=folder/'original.audio'; cache=folder/f'speech-webrtc-v1-{mode}.json'
    duration=(job.get('audio') or {}).get('duration_seconds')
    if job['status']!='READY' or not source.is_file(): raise HTTPException(404,'이 서버에서 원본 음성을 찾을 수 없습니다.')
    if type(duration) not in (int,float) or not math.isfinite(duration) or not 0<duration<=MAX_SECONDS: raise HTTPException(422,'VAD는 최대 120분까지 지원합니다.')
    engine=engine_info()
    with service.storage.lock(job['id']):
        try:
            with source.open('rb') as handle: digest=hashlib.file_digest(handle,'sha256').hexdigest()
            if source.stat().st_size!=job['size_bytes'] or digest!=job['sha256']: raise HTTPException(409,'원본 음성의 크기 또는 해시가 다릅니다.')
            try:
                if cache.stat().st_size<800000:
                    saved=json.loads(cache.read_text(encoding='utf-8'))
                    if valid_cache(saved,job,mode,engine): return saved
            except (OSError,ValueError): pass
            if not _generation.acquire(blocking=False): raise HTTPException(429,'다른 음성의 VAD를 처리 중입니다.',headers={'Retry-After':'2'})
            try:
                with file_lock(service.storage.root/'.space.lock'):
                    service.storage.check_space(MAX_PCM+800000)
                    with tempfile.TemporaryFile(dir=folder,suffix='.vad.pcm') as pcm:
                        subprocess.run([service.settings.ffmpeg_path,'-nostdin','-v','error','-threads','1','-filter_threads','1',
                            '-protocol_whitelist','file','-format_whitelist','mp3,wav','-i',str(source),'-map','0:a:0','-vn','-ac','1','-ar',str(RATE),
                            '-t',str(duration+0.5),'-fs',str(MAX_PCM),'-c:a','pcm_s16le','-f','s16le','pipe:1'],
                            stdout=pcm,stderr=subprocess.DEVNULL,timeout=45,check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                        size=pcm.tell()
                        if not 0<size<MAX_PCM or size%2 or abs(size/(RATE*2)-duration)>=1: raise ValueError('PCM duration/size')
                        pcm.seek(0); result=speech_intervals(pcm,mode)
                data={'version':1,'method':'webrtc_vad','mode':mode,'engine':engine,'source_sha256':digest,**result}
                if not valid_cache(data,job,mode,engine): raise ValueError('VAD result')
                temporary=cache.with_suffix('.tmp')
                try:
                    temporary.write_text(json.dumps(data,separators=(',',':')),encoding='utf-8'); temporary.replace(cache)
                finally: temporary.unlink(missing_ok=True)
                return data
            finally: _generation.release()
        except subprocess.TimeoutExpired:
            raise HTTPException(504,'VAD 음성 준비 시간이 초과됐습니다. 원본 재생은 사용할 수 있습니다.',headers={'Retry-After':'2'}) from None
        except (OSError,subprocess.SubprocessError,ValueError):
            raise HTTPException(422,'VAD를 완료하지 못했습니다. 원본 재생은 사용할 수 있습니다.') from None


def boundary_plan(duration_ms, intervals):
    max_chunk_ms, overlap_ms = 30000, 200
    if type(duration_ms) is not int or not 0<duration_ms<=MAX_SECONDS*1000: raise ValueError('plan duration')
    gaps=[]; cursor=0
    for a,b in intervals:
        if not 0<=a<b<=duration_ms or a<cursor: raise ValueError('plan intervals')
        if a-cursor>=100: gaps.append((cursor,a))
        cursor=b
    if duration_ms-cursor>=100: gaps.append((cursor,duration_ms))
    chunks=[]; start=0
    while start<duration_ms:
        end=min(start+max_chunk_ms,duration_ms); reason='recording_end'
        if end<duration_ms:
            lower=max(start+1000,end-5000)
            candidates=[(max(a,lower)+min(b,end))//2 for a,b in gaps if b>=lower and a<=end]
            if candidates: end=max(candidates); reason='vad_gap'
            else: reason='forced_maximum'
        chunks.append({'index':len(chunks),'start_ms':start,'end_ms':end,'overlap_ms':0 if not chunks else overlap_ms,'boundary_reason':reason})
        if end==duration_ms: break
        start=end-overlap_ms
    return {'strategy':'webrtc_boundary_preview','max_chunk_ms':max_chunk_ms,'overlap_ms':overlap_ms,'preserves_full_recording':True,
            'silence_removed':False,'applied_to_asr':False,'chunks':chunks,'forced_boundary_count':sum(c['boundary_reason']=='forced_maximum' for c in chunks)}


def public_report(data, duration_ms):
    duration = min(data['duration_ms'], duration_ms)
    intervals = [[a,min(b,duration)] for a,b in data['intervals'] if a<duration]
    return {'version':1,'method':'webrtc_vad','source_sha256':data['source_sha256'], 'duration_ms':duration,
            'decoded_duration_ms':data['duration_ms'], 'engine':data['engine'],'vad_mode':data['mode'],
            'speech_interval_count':len(intervals),'classified_voiced_ms':data['classified_voiced_ms'],
            'voice_intervals':intervals[:200],'voice_intervals_truncated':len(intervals)>200,
            'segmentation':boundary_plan(duration,intervals)}
