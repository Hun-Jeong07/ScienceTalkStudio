"""Build/check disposable local Docker images; never push or deploy them."""
import io
from pathlib import Path,PurePosixPath
import shutil
import subprocess
import tarfile
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]


def main():
    if not shutil.which('docker'): raise SystemExit('Docker is unavailable. Container acceptance was not run.')
    subprocess.run(['docker','version','--format','{{.Server.Version}}'],check=True,timeout=20)
    tag='sciencetalk-acceptance-'+uuid4().hex[:12]
    runtime=tag+':runtime';context=tag+':context'
    names=[tag+'-context',tag+'-guard',tag+'-app'];created=[]
    marker=ROOT/'backend'/'.env.container-acceptance-sentinel'
    if marker.exists(): raise SystemExit('Acceptance marker already exists; no file was overwritten.')
    marker.write_text('SYNTHETIC_CONTEXT_SENTINEL=not-a-secret\n',encoding='utf-8')
    try:
        subprocess.run(['docker','build','--target','context-check','-t',context,str(ROOT/'backend')],check=True,timeout=300)
        subprocess.run(['docker','create','--name',names[0],'--entrypoint','/noop',context],check=True,stdout=subprocess.DEVNULL,timeout=20);created.append(names[0])
        exported=subprocess.run(['docker','export',names[0]],check=True,capture_output=True,timeout=30).stdout
        with tarfile.open(fileobj=io.BytesIO(exported)) as archive:
            paths=[PurePosixPath(item.name) for item in archive if item.isfile()]
        assert paths and any(str(p)=='context/app/main.py' for p in paths)
        assert not any(any(part.startswith('.env') or part in {'.local','.venv','tests','__pycache__'} for part in p.parts) or p.suffix in {'.mp3','.wav','.pyc','.sqlite3'} for p in paths)
        print('Docker context verified: app/contracts only; synthetic env marker and local data excluded',flush=True)
        subprocess.run(['docker','build','--target','runtime','-t',runtime,str(ROOT/'backend')],check=True,timeout=900)
        user=subprocess.run(['docker','image','inspect',runtime,'--format','{{.Config.User}}'],check=True,capture_output=True,text=True,timeout=20).stdout.strip()
        assert user and user not in {'root','0','0:0'}
        subprocess.run(['docker','create','--name',names[1],'--network','none',runtime],check=True,stdout=subprocess.DEVNULL,timeout=20);created.append(names[1])
        subprocess.run(['docker','start',names[1]],check=True,stdout=subprocess.DEVNULL,timeout=20)
        stopped=subprocess.run(['docker','wait',names[1]],check=True,capture_output=True,text=True,timeout=30).stdout.strip()
        assert stopped!='0'
        logs=subprocess.run(['docker','logs',names[1]],check=True,capture_output=True,timeout=20)
        # The image defaults to production, but cannot start without explicit Firebase,
        # GCS, Cloud Tasks, worker URL, service account, and provider configuration.
        assert '운영 환경은 Firebase 인증과 Cloudflare·Google 전사 모드가 필요합니다.'.encode() in logs.stdout+logs.stderr
        print('Production required-configuration guard and non-root image user verified',flush=True)
        subprocess.run(['docker','create','--name',names[2],'--network','none','--memory','512m','--cpus','1',
            '-e','APP_ENV=test','-e','AUTH_MODE=mock','-e','ASR_MODE=mock','-e','PYTHONDONTWRITEBYTECODE=1',runtime],check=True,stdout=subprocess.DEVNULL,timeout=20);created.append(names[2])
        subprocess.run(['docker','start',names[2]],check=True,stdout=subprocess.DEVNULL,timeout=20)
        smoke=(ROOT/'scripts'/'container-smoke.py').read_bytes()
        subprocess.run(['docker','exec','-i',names[2],'python','-','create'],input=smoke,check=True,timeout=180)
        subprocess.run(['docker','restart',names[2]],check=True,stdout=subprocess.DEVNULL,timeout=30)
        subprocess.run(['docker','exec','-i',names[2],'python','-','verify'],input=smoke,check=True,timeout=120)
        print('Container acceptance passed; no published ports, registry push, external ASR or deployment',flush=True)
    finally:
        # Only names created in this invocation; no host research data is mounted or removed.
        for name in reversed(created): subprocess.run(['docker','rm','-f',name],check=False,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
        for image in (runtime,context): subprocess.run(['docker','image','rm','-f',image],check=False,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
        if marker.is_file() and marker.read_text(encoding='utf-8')=='SYNTHETIC_CONTEXT_SENTINEL=not-a-secret\n': marker.unlink()


if __name__=='__main__': main()
