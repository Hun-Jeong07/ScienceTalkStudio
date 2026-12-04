import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[2]


def script(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), ROOT / 'scripts' / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def bundle(tmp_path):
    packager = script('package-vm-preview.py')
    web = tmp_path / 'web-build'
    (web / 'assets').mkdir(parents=True)
    (web / 'index.html').write_text('<main>Public preview fixture</main>')
    (web / 'assets/app.js').write_text('console.log("public fixture")')
    archive = tmp_path / 'preview.zip'
    packager.package(web, archive)
    target = tmp_path / 'unpacked'
    with zipfile.ZipFile(archive) as source:
        source.extractall(target)
    return packager, script('run-vm-preview.py'), web, archive, target


def test_bundle_roundtrip_excludes_private_state_and_refuses_overwrite(bundle):
    packager, runner, web, archive, target = bundle
    manifest = runner.verify_bundle(target)
    assert manifest['purpose'] == 'private_ssh_preview'
    assert all(not name.endswith(('.env', '.wav', '.mp3', '.sqlite3')) for name in manifest['files'])
    assert all('.venv' not in name and '.local' not in name and 'node_modules' not in name for name in manifest['files'])
    assert (target / 'backend/app/main.py').is_file()
    with pytest.raises(FileExistsError):
        packager.package(web, archive)


@pytest.mark.parametrize('kind', ['extra_web', 'changed_source', 'traversal', 'server_env'])
def test_manifest_rejects_changes_and_private_or_unsafe_paths(bundle, kind):
    _, runner, _, _, target = bundle
    if kind == 'extra_web':
        (target / 'web/.env').write_text('synthetic-private-marker')
    elif kind == 'changed_source':
        (target / 'backend/app/main.py').write_text('changed')
    elif kind == 'server_env':
        (target / 'backend/.env').write_text('synthetic-private-marker')
    else:
        file = target / 'manifest.json'
        manifest = json.loads(file.read_text())
        manifest['files']['../outside'] = {'bytes': 0, 'sha256': ''}
        file.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        runner.verify_bundle(target)


def test_packager_rejects_unexpected_web_content(bundle, tmp_path):
    packager, _, web, _, _ = bundle
    (web / '.env').write_text('synthetic-private-marker')
    output = tmp_path / 'bad.zip'
    with pytest.raises(ValueError):
        packager.package(web, output)
    assert not output.exists()


def test_private_config_is_explicit_idempotent_and_does_not_change_auth(bundle, tmp_path, monkeypatch):
    _, runner, _, _, target = bundle
    home = tmp_path / 'home'
    runner.initialize(home)
    config, data = runner.paths(home)
    saved = config.read_bytes()
    runner.initialize(home)
    assert config.read_bytes() == saved and not data.exists()
    for field in ('AUTH_MODE', 'APP_ENV', 'ASR_MODE'):
        monkeypatch.delenv(field, raising=False)
    settings, environment = runner.settings_for_preview(target, config, home)
    assert settings.auth_mode == 'firebase' and settings.app_env == 'local' and settings.asr_mode == 'mock'
    assert settings.allowed_origins == ['http://localhost:5174']
    assert environment['OPENBLAS_NUM_THREADS'] == '1'
    for old, new in [('AUTH_MODE=firebase', 'AUTH_MODE=mock'),
                     ('APP_ENV=local', 'APP_ENV=production'),
                     ('http://localhost:5174', 'http://0.0.0.0:5174')]:
        config.write_text(saved.decode().replace(old, new))
        with pytest.raises(ValueError):
            runner.settings_for_preview(target, config, home)


def test_preview_cleans_up_only_its_own_child_processes_on_failure(bundle):
    _, runner, _, _, target = bundle
    commands = [([sys.executable, '-c', 'import time; time.sleep(60)'], target)] * 2
    with pytest.raises(RuntimeError, match='synthetic startup failure'):
        with runner.children(commands, os.environ.copy()) as processes:
            assert len(processes) == 2 and all(process.poll() is None for process in processes)
            raise RuntimeError('synthetic startup failure')
    assert all(process.poll() is not None for process in processes)


def test_firebase_preview_child_uses_real_sdk_endpoint_with_blank_emulator_settings(bundle, tmp_path, monkeypatch):
    from unittest.mock import patch
    from google.auth.credentials import AnonymousCredentials
    from google.cloud import firestore

    _, runner, _, _, target = bundle
    home = tmp_path / 'home'
    runner.initialize(home)
    config, _ = runner.paths(home)
    for field in ('AUTH_MODE', 'APP_ENV', 'ASR_MODE'):
        monkeypatch.delenv(field, raising=False)
    monkeypatch.setenv('FIRESTORE_EMULATOR_HOST', '')
    monkeypatch.setenv('FIREBASE_AUTH_EMULATOR_HOST', '')
    _, environment = runner.settings_for_preview(target, config, home)
    with patch.dict(os.environ, environment, clear=True):
        # Actual SDK endpoint selection, without starting a transport or making an RPC.
        client = firestore.Client(project='demo-sciencetalk', credentials=AnonymousCredentials())
        assert client._emulator_host is None
        assert client._target == 'firestore.googleapis.com'
        assert 'FIREBASE_AUTH_EMULATOR_HOST' not in os.environ

    monkeypatch.setenv('FIRESTORE_EMULATOR_HOST', '127.0.0.1:8080')
    with pytest.raises(ValueError):
        runner.settings_for_preview(target, config, home)


def test_linked_private_config_and_web_directories_are_rejected_before_writes(bundle, tmp_path):
    _, runner, _, _, target = bundle
    outside = tmp_path / 'outside'
    outside.mkdir()
    linked = target / 'web/linked'
    try:
        linked.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip('Symbolic link privilege unavailable; CI covers this case')
    with pytest.raises(ValueError, match='Linked public'):
        runner.verify_bundle(target)
    home = tmp_path / 'home'
    home.mkdir()
    (home / '.config').symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match='Linked private'):
        runner.initialize(home)
    assert list(outside.iterdir()) == []
