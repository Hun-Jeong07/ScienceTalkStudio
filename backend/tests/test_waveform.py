import io
import math
import subprocess
import wave
from array import array

import pytest

from app.services import waveform as module
from test_uploads import ADMIN, OTHER, OWNER, create, process, put, setup, wav_bytes


def ready(setup, data=None, name="synthetic.wav"):
    client, app, path, _ = setup
    data = wav_bytes() if data is None else data
    job = create(client, path, data, name=name)[0].json()
    put(client, path, job, data)
    client.post(f"{path}/{job['id']}/complete", headers=OWNER)
    process(app)
    return client, app, path, job, f"{path}/{job['id']}/waveform"


def test_waveform_silence_private_cache_and_no_source_changes(setup, monkeypatch):
    client, app, path, job, url = ready(setup)
    source = app.state.jobs.storage.folder(job['id']) / 'original.audio'
    original = source.read_bytes()
    response = client.get(url, headers=OWNER)
    assert response.status_code == 200
    result = response.json()
    assert result['duration_seconds'] == 1 and result['peaks'] == [0] * 1200
    assert result['source_sha256'] == job['sha256'] and response.headers['cache-control'] == 'no-store'
    assert source.read_bytes() == original
    assert not list(source.parent.glob('*.waveform.pcm'))
    monkeypatch.setattr(module.subprocess, 'run', lambda *a, **k: pytest.fail('cache must avoid decoding'))
    assert client.get(url, headers=OWNER).json() == result
    assert client.get(url).status_code == 401
    for outsider in (OTHER, ADMIN):
        assert client.get(url, headers=outsider).status_code == 404
    profile = client.get('/api/v1/me', headers=OTHER).json()
    pid = path.split('/')[4]
    shared = client.post(f'/api/v1/projects/{pid}/collaborators',headers=OWNER,json={'email':profile['email'],'revision':1})
    assert shared.status_code == 200
    assert client.get(url,headers=OTHER).json() == result
    client.request('DELETE', f"/api/v1/projects/{pid}/collaborators/{profile['uid']}",headers=OWNER,json={'revision':shared.json()['revision']})
    assert client.get(url,headers=OTHER).status_code == 404


def test_waveform_real_signal_preserves_silence_and_amplitude(setup):
    out=io.BytesIO()
    # First half silent, second half a 500Hz sine wave at 50% amplitude.
    samples=array('h',[0]*16000+[int(16384*math.sin(2*math.pi*500*i/16000)) for i in range(16000)])
    with wave.open(out,'wb') as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(16000); audio.writeframes(samples.tobytes())
    client, _, _, _, url = ready(setup, out.getvalue())
    result=client.get(url,headers=OWNER).json()
    assert result['duration_seconds'] == 2
    assert max(result['peaks'][:590]) == 0
    assert all(0.49 < p < 0.51 for p in result['peaks'][610:])


def test_mp3_waveform_decodes_with_original_timeline(setup, tmp_path):
    source, target = tmp_path / 'input.wav', tmp_path / 'input.mp3'
    source.write_bytes(wav_bytes(2))
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(source), str(target)], check=True)
    client, _, _, _, url = ready(setup, target.read_bytes(), 'synthetic.mp3')
    response = client.get(url, headers=OWNER)
    assert response.status_code == 200
    assert abs(response.json()['duration_seconds'] - 2) < 0.1
    assert response.json()['peaks'] == [0] * 1200


def test_waveform_space_limit_does_not_leave_temporary_files(setup):
    client, app, _, _, url = ready(setup)
    app.state.jobs.settings.upload_disk_limit_bytes = 1
    assert client.get(url, headers=OWNER).status_code == 507
    assert not list(app.state.jobs.storage.root.rglob('*.waveform.pcm'))


@pytest.mark.parametrize('failure', ['timeout', 'missing', 'hash', 'busy'])
def test_waveform_failure_is_bounded_and_original_still_available(setup, monkeypatch, failure):
    client, app, path, job, url = ready(setup)
    if failure == 'hash':
        (app.state.jobs.storage.folder(job['id'])/'original.audio').write_bytes(b'changed')
    elif failure == 'busy':
        assert module._generation.acquire(blocking=False)
    else:
        def fail(*args, **kwargs):
            if failure == 'timeout': raise subprocess.TimeoutExpired('ffmpeg',45)
            raise FileNotFoundError('ffmpeg')
        monkeypatch.setattr(module.subprocess,'run',fail)
    try:
        response=client.get(url,headers=OWNER)
        assert response.status_code == {'hash':409,'busy':429,'timeout':504}.get(failure,422)
        if failure == 'timeout': assert response.headers['retry-after']=='2' and '시간' in response.json()['detail']
    finally:
        if failure == 'busy': module._generation.release()
    assert not list(app.state.jobs.storage.root.rglob('*.waveform.pcm'))
    expected_audio_status = 409 if failure == 'hash' else 200
    assert client.get(f"{path}/{job['id']}/audio",headers=OWNER).status_code == expected_audio_status


def test_waveform_not_ready_and_invalid_cache_rebuilt(setup):
    client, app, path, _ = setup
    job=create(client,path,wav_bytes())[0].json()
    url=f"{path}/{job['id']}/waveform"
    assert client.get(url,headers=OWNER).status_code == 404
    put(client,path,job,wav_bytes())
    client.post(f"{path}/{job['id']}/complete",headers=OWNER)
    process(app)
    cache=app.state.jobs.storage.folder(job['id'])/'waveform-v1.json'
    cache.write_text('{"version":1,"peaks":[1]}')
    assert client.get(url,headers=OWNER).json()['peaks'] == [0]*1200
