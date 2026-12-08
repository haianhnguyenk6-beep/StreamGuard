"""Offline dependency wheelhouse can be reused across Windows virtualenvs."""
from pathlib import Path

import pytest

import venv_cache as cache


def _fake_wheel(dest):
    (Path(dest) / 'example_package-1.0-py3-none-any.whl').write_bytes(b'mock-wheel')


def test_wheelhouse_is_arch_and_minor_version_specific(tmp_path):
    a = cache.wheelhouse_for(tmp_path, (3, 13), system='win32', machine='AMD64')
    b = cache.wheelhouse_for(tmp_path, (3, 14), system='win32', machine='AMD64')
    c = cache.wheelhouse_for(tmp_path, (3, 13), system='linux', machine='x86_64')
    assert a != b != c and 'cp313' in str(a)
    assert 'win32-amd64' in str(a)


def test_prepare_reuses_valid_cache_without_redownloading(tmp_path):
    dest = tmp_path / 'wheels'
    assert cache.prepare_wheelhouse(dest, 'sha-1', _fake_wheel)
    assert cache.cached_wheels_ready(dest, 'sha-1')
    called = []
    assert cache.prepare_wheelhouse(dest, 'sha-1', lambda _: called.append(True)) is False
    assert not called


def test_cache_detects_tampering(tmp_path):
    dest = tmp_path / 'wheels'
    cache.prepare_wheelhouse(dest, 'fingerprint', _fake_wheel)
    assert not cache.cached_wheels_ready(dest, 'changed')
    wheel = next(dest.glob('*.whl'))
    wheel.write_bytes(b'tampered')
    assert not cache.cached_wheels_ready(dest, 'fingerprint')


def test_cache_rebuild_preserves_old_on_failed_download(tmp_path):
    dest = tmp_path / 'wheels'
    cache.prepare_wheelhouse(dest, 'old', _fake_wheel)
    def fail(_):
        raise RuntimeError('network unavailable')
    with pytest.raises(RuntimeError, match='network'):
        cache.prepare_wheelhouse(dest, 'new', fail)
    assert cache.cached_wheels_ready(dest, 'old')
    assert not list(tmp_path.glob('*.partial'))


def test_cache_rebuild_for_new_requirements(tmp_path):
    dest = tmp_path / 'wheels'
    cache.prepare_wheelhouse(dest, 'old', _fake_wheel)
    assert cache.prepare_wheelhouse(dest, 'new', _fake_wheel)
    assert cache.cached_wheels_ready(dest, 'new')
    assert not cache.cached_wheels_ready(dest, 'old')


def test_empty_download_rejected(tmp_path):
    with pytest.raises(ValueError,match='rỗng'):
        cache.prepare_wheelhouse(tmp_path / 'wheels', 'fingerprint', lambda path: None)


def test_cache_commands_never_install_from_remote_when_offline(tmp_path):
    install = cache.offline_install_arguments(tmp_path/'python.exe', tmp_path/'wheels')
    assert '--no-index' in install and '--find-links' in install
    assert '-r' in install and 'requirements-dev.txt' in install
    download = cache.wheel_download_arguments(tmp_path/'python.exe', tmp_path/'wheels')
    assert 'download' in download and '--only-binary=:all:' in download


def test_only_one_bat_in_root():
    root = Path(__file__).resolve().parents[1]
    assert [p.name for p in root.glob('*.bat')] == ['START_ALL.bat']
