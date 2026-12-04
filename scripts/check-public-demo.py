"""Verify the complete static publish directory, never read private recordings."""
from pathlib import Path
import json
root=Path(__file__).resolve().parents[1]
config=json.loads((root/'firebase.public-demo.json').read_text(encoding='utf-8'))
hosting=config['hosting']
assert hosting['site']=='sciencetalk-studio'
public=(root/hosting['public']).resolve()
assert public==root/'.local/public-demo-web'
files=[p for p in public.rglob('*') if p.is_file()]
assert files and (public/'index.html').is_file()
assert all(not p.is_symlink() and p.suffix in {'.html','.js','.css'} and not any(x.startswith('.') for x in p.relative_to(public).parts) for p in files)
assert sum(p.stat().st_size for p in files)<2_000_000
body=''.join(p.read_text(encoding='utf-8') for p in files)
for forbidden in ('identitytoolkit.googleapis.com','firestore.googleapis.com','api.cloudflare.com','firebaseapp.com','/api/local/','X-Local-Token'):
    assert forbidden not in body, 'Cloud/private entry present in public build'
assert '공개 합성 자료 체험' in body and '실제 녹음을 받지 않는 체험' in body
headers={v['key']:v['value'] for v in hosting['headers'][0]['headers']}
assert "connect-src 'none'" in headers['Content-Security-Policy']
assert 'rewrites' not in hosting and 'functions' not in config and 'firestore' not in config
print(f'Public demo isolation passed: {len(files)} static files; no private data, backend, audio files, cloud SDK or upload entry')
