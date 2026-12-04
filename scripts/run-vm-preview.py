"""Private SSH preview only: two loopback processes, no service/firewall changes."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import socket
import stat
import subprocess
import sys
import time
from urllib.request import urlopen
from urllib.request import Request

API_PORT = 8010
WEB_PORT = 8011
ORIGIN = 'http://localhost:5174'


class PreviewError(ValueError):
    """Only fixed, non-sensitive user-facing messages."""


def host_info():
    result = {'python': sys.version.split()[0],
              'tools': {name: bool(shutil.which(name)) for name in ('uv', 'python3.12', 'ffmpeg', 'ffprobe', 'gcloud')},
              'free_disk_gib': round(shutil.disk_usage(Path.home()).free / (1024 ** 3), 1), 'ports_free': {}}
    for port in (API_PORT, WEB_PORT):
        try:
            port_available(port)
            result['ports_free'][str(port)] = True
        except OSError:
            result['ports_free'][str(port)] = False
    for key, path in {'project': 'project/project-id', 'instance': 'instance/name', 'zone': 'instance/zone'}.items():
        try:
            request = Request('http://metadata.google.internal/computeMetadata/v1/' + path,
                              headers={'Metadata-Flavor': 'Google'})
            with urlopen(request, timeout=2) as response:
                result[key] = response.read(4096).decode().rsplit('/', 1)[-1]
        except OSError:
            result[key] = 'unavailable'
    print(json.dumps(result, indent=2))


def private_path(path, home):
    home = home.resolve()
    if not path.is_relative_to(home):
        raise PreviewError('Private preview path must remain in this home directory')
    for part in (path, *path.parents):
        if part == home:
            break
        if part.is_symlink():
            raise PreviewError('Linked private directories are not supported')


def verify_bundle(root):
    manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('purpose') != 'private_ssh_preview' or manifest.get('version') != '0.40.0':
        raise PreviewError('Unexpected preview manifest')
    names = manifest['files']
    if not isinstance(names, dict) or not 5 <= len(names) <= 1000:
        raise PreviewError('Invalid manifest size')
    for name, expected in names.items():
        relative = PurePosixPath(name)
        if (relative.is_absolute() or '..' in relative.parts or '\\' in name or
                any(part.startswith('.') for part in relative.parts)):
            raise PreviewError('Unsafe bundle path')
        target = root.joinpath(*relative.parts)
        for part in (target, *target.parents):
            if part == root.parent:
                break
            if part.is_symlink():
                raise PreviewError('Linked bundle file')
        if not target.is_file() or target.stat().st_size != expected['bytes']:
            raise PreviewError('Missing or changed bundle file')
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected['sha256']:
            raise PreviewError('Changed bundle file')
    web_entries = list((root / 'web').rglob('*'))
    if (root / 'web').is_symlink() or any(path.is_symlink() for path in web_entries):
        raise PreviewError('Linked public web content')
    actual_web = {path.relative_to(root).as_posix() for path in web_entries if path.is_file()}
    if actual_web != {name for name in names if name.startswith('web/')}:
        raise PreviewError('Unexpected file in public web directory')
    if (root / 'backend/.env').exists():
        raise PreviewError('Keep the server configuration outside the bundle')
    return manifest


def paths(home=None):
    home = Path(home or Path.home()).resolve()
    return home / '.config/sciencetalk-preview/preview.env', home / '.local/share/sciencetalk-preview'


def initialize(home=None):
    config, data = paths(home)
    private_path(config, Path(home or Path.home()))
    config.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if config.parent.is_symlink() or config.is_symlink():
        raise PreviewError('Linked configuration is not supported')
    try:
        with config.open('x', encoding='utf-8') as stream:
            os.chmod(config, 0o600)
            stream.write('APP_ENV=local\nAUTH_MODE=firebase\nASR_MODE=mock\n'
                         'FIREBASE_PROJECT_ID=sciencetalk-studio\n'
                         'FIREBASE_AUTH_EMULATOR_HOST=\nFIRESTORE_EMULATOR_HOST=\n'
                         'ALLOWED_ORIGINS=["http://localhost:5174"]\n'
                         f'LOCAL_DATA_DIR={json.dumps(str(data))}\n'
                         'ACCESS_AUDIT_ENABLED=false\nBOOTSTRAP_ADMIN_UIDS=[]\n'
                         'CLOUDFLARE_ACCOUNT_ID=\nCLOUDFLARE_API_TOKEN=\n')
        print(f'Created private configuration: {config}')
    except FileExistsError:
        print('Existing configuration preserved.')


def settings_for_preview(root, config, home=None):
    if not config.is_file() or config.is_symlink():
        raise PreviewError('Run --init first')
    if os.name != 'nt' and (stat.S_IMODE(config.stat().st_mode) & 0o077):
        raise PreviewError('Configuration permissions must be 600')
    sys.path.insert(0, str(root / 'backend'))
    from app.config import Settings
    from pydantic import SecretStr
    settings = Settings(_env_file=config)
    _, data = paths(home)
    if (settings.app_env != 'local' or settings.auth_mode != 'firebase' or
            settings.firebase_project_id != 'sciencetalk-studio' or
            settings.allowed_origins != [ORIGIN] or settings.local_data_dir != data or
            settings.bootstrap_admin_uids or settings.access_audit_enabled):
        raise PreviewError('Preview requires local/Firebase, the dedicated data directory and localhost:5174')
    # These are child process variables, never command arguments or printed output.
    environment = os.environ.copy()
    for field in type(settings).model_fields:
        value = getattr(settings, field)
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        elif isinstance(value, (list, bool)):
            value = json.dumps(value)
        elif value is None:
            environment.pop(field.upper(), None)
            continue
        environment[field.upper()] = str(value)
    # Firestore treats even an empty emulator variable as an emulator endpoint.
    # Settings above already rejects non-empty emulator hosts in Firebase mode.
    for name in ('FIRESTORE_EMULATOR_HOST', 'FIREBASE_AUTH_EMULATOR_HOST'):
        environment.pop(name, None)
    environment.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    return settings, environment


def port_available(port):
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', port))


@contextmanager
def children(commands, environment):
    processes = []
    try:
        for arguments, directory in commands:
            processes.append(subprocess.Popen(arguments, cwd=directory, env=environment))
        yield processes
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
        for process in reversed(processes):
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def run(root, settings, environment):
    data = settings.local_data_dir
    private_path(data, Path.home())
    data.mkdir(parents=True, exist_ok=True, mode=0o700)
    if data.is_symlink() or not data.resolve().is_relative_to(Path.home().resolve()):
        raise PreviewError('Unsafe preview data directory')
    if os.name != 'nt' and (data.stat().st_uid != os.getuid() or stat.S_IMODE(data.stat().st_mode) & 0o077):
        raise PreviewError('Preview data must be private and owned by this user')
    for port in (API_PORT, WEB_PORT):
        port_available(port)
    from app.services.audio_storage import file_lock
    commands = [([sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1',
                  '--port', str(API_PORT), '--workers', '1', '--no-proxy-headers', '--no-access-log',
                  '--log-level', 'warning', '--limit-concurrency', '12'], root / 'backend'),
                ([sys.executable, '-m', 'http.server', str(WEB_PORT), '--bind', '127.0.0.1',
                  '--directory', str(root / 'web')], root)]
    with file_lock(data / 'preview.lock'), children(commands, environment) as processes:
        deadline = time.monotonic() + 45
        while True:
            if any(process.poll() is not None for process in processes):
                raise RuntimeError('Preview process stopped; only its own processes were cleaned up')
            try:
                with urlopen(f'http://127.0.0.1:{API_PORT}/health', timeout=2) as response:
                    health = json.load(response)
                if health.get('service') != 'sciencetalk-api' or health.get('auth_mode') != 'firebase':
                    raise RuntimeError('Unexpected API health response')
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError('API startup timed out; check ADC login and permissions') from None
                time.sleep(0.25)
        print('Private preview ready. Forward local 5174 -> VM 8011 and local 8010 -> VM 8010.', flush=True)
        print(f'Open {ORIGIN} on your PC after starting the SSH tunnel. Ctrl+C stops only this preview.', flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(1)
        raise RuntimeError('A preview process stopped')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--init', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--host-info', action='store_true')
    options = parser.parse_args()
    root = Path(__file__).resolve().parent
    if options.host_info:
        host_info()
        return
    if options.init:
        initialize()
        return
    verify_bundle(root)
    if sys.version_info[:2] != (3, 12):
        raise PreviewError('Use the isolated Python 3.12 environment')
    config, _ = paths()
    settings, environment = settings_for_preview(root, config)
    missing = [name for name in ('ffmpeg', 'ffprobe') if not shutil.which(name)]
    if missing:
        raise PreviewError('Required audio tools are missing: ' + ', '.join(missing))
    for port in (API_PORT, WEB_PORT):
        port_available(port)
    if options.check:
        print('Bundle/config/tools/ports checked; Firebase permissions and VM memory are not yet verified.')
        return
    try:
        run(root, settings, environment)
    except KeyboardInterrupt:
        print('\nPrivate preview stopped. Saved data preserved.')


if __name__ == '__main__':
    try:
        main()
    except PreviewError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
    except Exception:
        # Configuration validation can contain credentials; do not print exception values.
        print('Preview did not start. Check the private configuration, dependencies, ADC and free ports.', file=sys.stderr)
        raise SystemExit(1)
