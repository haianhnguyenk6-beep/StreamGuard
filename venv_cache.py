"""Portable *wheel cache*, not a portable virtualenv.

Python virtual environments embed paths and native extension binaries and must
be created on the destination machine. A local wheelhouse, however, can be
reused to rebuild the environment offline for the same interpreter/platform.

No network requests or pip installation occurs on import. GUI supplies the
callback that downloads dependencies so it can log errors without a console.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import sys
import uuid
from pathlib import Path

MANIFEST_NAME = 'wheelhouse_manifest.json'


def wheelhouse_for(project_root: Path, version, system=None, machine=None) -> Path:
    system = (system or sys.platform).lower().replace(' ', '_')
    machine = (machine or platform.machine()).lower().replace(' ', '_')
    return (Path(project_root) / '.dependency_cache' / 'wheels'
            / f'{system}-{machine}-cp{version[0]}{version[1]}')


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open('rb') as file:
        for block in iter(lambda: file.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def wheel_manifest(directory: Path, fingerprint: str) -> dict:
    wheels = sorted(directory.glob('*.whl'))
    if not wheels:
        raise ValueError('Wheelhouse rỗng: chưa tải được thư viện cần thiết.')
    return {
        'schema': 'streamguard-offline-wheels-1',
        'requirements_sha256': fingerprint,
        'wheels': [{'name': file.name, 'sha256': file_sha256(file)} for file in wheels],
    }


def cached_wheels_ready(directory: Path, fingerprint: str) -> bool:
    directory = Path(directory)
    marker = directory / MANIFEST_NAME
    try:
        content = json.loads(marker.read_text(encoding='utf-8'))
        if content.get('schema') != 'streamguard-offline-wheels-1':
            return False
        if content.get('requirements_sha256') != fingerprint:
            return False
        stored = content.get('wheels')
        if not isinstance(stored, list) or not stored:
            return False
        names = [row.get('name', '') for row in stored if isinstance(row, dict)]


        if (len(names) != len(stored) or len(names) != len(set(names))
                or any(Path(name).name != name or not name.endswith('.whl') for name in names)):
            return False
        if set(names) != {p.name for p in directory.glob('*.whl')}:
            return False
        return all(file_sha256(directory / row['name']) == row['sha256'] for row in stored)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def prepare_wheelhouse(directory: Path, fingerprint: str, download):
    """Download wheels once. Does not destroy an existing valid cache on failure.

    ``download`` is a callback accepting a temporary output Path; it must run
    ``python -m pip download -r requirements-dev.txt --dest TEMP --only-binary=:all:``.
    """
    directory = Path(directory)
    if cached_wheels_ready(directory, fingerprint):
        return False
    directory.parent.mkdir(parents=True, exist_ok=True)
    temp = directory.parent / f'.{directory.name}.{uuid.uuid4().hex}.partial'
    temp.mkdir()
    try:
        download(temp)
        manifest = wheel_manifest(temp, fingerprint)
        (temp / MANIFEST_NAME).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8'
        )
        if directory.exists():



            backup = directory.parent / f'.{directory.name}.{uuid.uuid4().hex}.backup'
            directory.rename(backup)
            try:
                temp.rename(directory)
            except OSError:
                backup.rename(directory)
                raise
            finally:
                if directory.exists():
                    shutil.rmtree(backup, ignore_errors=True)
        else:
            temp.rename(directory)
        return True
    finally:
        if temp.exists():
            shutil.rmtree(temp, ignore_errors=True)


def offline_install_arguments(python_exe: Path, directory: Path) -> list[str]:
    return [str(python_exe), '-m', 'pip', 'install',
            '--disable-pip-version-check', '--no-index',
            '--only-binary=:all:', '--find-links', str(directory),
            '-r', 'requirements-dev.txt']


def wheel_download_arguments(python_exe: Path, destination: Path) -> list[str]:
    return [str(python_exe), '-m', 'pip', 'download',
            '--disable-pip-version-check', '--only-binary=:all:',
            '--dest', str(destination), '-r', 'requirements-dev.txt']
