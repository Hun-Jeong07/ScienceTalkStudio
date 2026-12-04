"""Package a private SSH preview. No credentials, recordings, or deployment actions."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def files(web):
    result = {}
    for name in ('pyproject.toml', 'requirements.lock'):
        result['backend/' + name] = (ROOT / 'backend' / name).read_bytes()
    for path in sorted((ROOT / 'backend/app').rglob('*')):
        if (path.is_file() and '__pycache__' not in path.parts and
                (path.suffix == '.py' or path == ROOT / 'backend/app/data/usage-reference.json')):
            if path.is_symlink():
                raise ValueError('Linked source is not supported')
            result[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    for path in sorted(web.rglob('*')):
        if path.is_symlink():
            raise ValueError('Linked web files are not supported')
        if not path.is_file():
            continue
        relative = path.relative_to(web)
        if (any(part.startswith('.') for part in relative.parts) or
                not (relative.as_posix() == 'index.html' or relative.parts[0] == 'assets') or
                path.suffix not in {'.html', '.js', '.css', '.svg', '.png', '.woff2', '.ico'}):
            raise ValueError('Unexpected web build file')
        result['web/' + relative.as_posix()] = path.read_bytes()
    if 'web/index.html' not in result:
        raise ValueError('Build the Firebase preview web frontend first')
    scripts = {'run-preview.py': 'scripts/run-vm-preview.py',
               'README.md': 'docs/vm-private-preview.md'}
    for target, source in scripts.items():
        result[target] = (ROOT / source).read_bytes()
    return result


def package(web, output):
    content = files(web.resolve())
    manifest = {'purpose': 'private_ssh_preview', 'version': '0.40.0',
                'files': {name: {'bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest()}
                          for name, body in sorted(content.items())}}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream, zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, body in sorted(content.items()):
            archive.writestr(name, body)
        archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    print(json.dumps({'bundle': str(output.resolve()), 'files': len(content),
                      'sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                      'credentials_or_recordings_included': False}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--web', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    package(args.web, args.output)
