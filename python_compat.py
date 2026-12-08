"""Supported StreamGuard runtimes: CPython 3.13, 3.14, and 3.15 only."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
from typing import Callable

REQUIRED_VERSION = (3, 13)
STABLE_VERSIONS = ((3, 13), (3, 14), (3, 15))
PREFERENCE = STABLE_VERSIONS


@dataclass(frozen=True)
class Runtime:
    command: tuple[str, ...]
    version: tuple[int, int]


def require_supported_python(scientific=False):
    """Reject unsupported interpreters; only stable versions run scientific workers."""
    version = tuple(sys.version_info[:2])
    if version not in STABLE_VERSIONS:
        raise RuntimeError(f'StreamGuard yêu cầu Python 3.13, 3.14 hoặc 3.15 cho mọi thành phần. '
                           f'Đang chạy {version[0]}.{version[1]}; phiên bản này không được hỗ trợ.')


def require_python313():
    """Legacy import name: now accepts any stable scientific runtime."""
    require_supported_python(scientific=True)


def is_stable(version):
    return tuple(version[:2]) in STABLE_VERSIONS


def is_gui_compatible(version):
    return tuple(version[:2]) in STABLE_VERSIONS


def pick_runtime(current_version, current_executable, probe: Callable[[tuple[int, int]], tuple[str, ...] | None]):
    """Prefer a stable CPython for the scientific stack, without forcing installation."""
    version=tuple(current_version[:2])
    if version in STABLE_VERSIONS:
        return Runtime((str(current_executable),), version)
    for candidate_version in PREFERENCE:
        candidate=probe(candidate_version)
        if candidate:
            return Runtime(tuple(candidate),candidate_version)
    raise RuntimeError('Install a supported Python 3.13-3.15 interpreter.')


def select_execution_mode(current_version,current_executable,probe):
    selected=pick_runtime(current_version,current_executable,probe)
    return selected, False


def probe_windows(version, *, which=shutil.which, run=subprocess.run, project_root=None):
    """Find the requested *stable* Python on Windows without needing PATH.

    Accept a py-launcher, a versioned command, an existing project venv, or
    the normal python.org install directory. Probe the actual interpreter
    version before use, never the executable name alone. These candidates are
    also rediscovered after a winget installation in the same GUI session.
    """
    version = tuple(version[:2])
    if version not in STABLE_VERSIONS:
        return None
    dotted = f'{version[0]}.{version[1]}'
    short = f'{version[0]}{version[1]}'
    candidates = []
    py = which('py.exe') or which('py')
    if py:
        candidates.append((py, f'-{dotted}'))
    specific = which(f'python{dotted}.exe') or which(f'python{dotted}')
    if specific:
        candidates.append((specific,))
    if project_root:
        for vname in ('.venv', f'.venv-py{short}'):
            path = Path(project_root) / vname / 'Scripts' / 'python.exe'
            if path.is_file():
                candidates.append((str(path),))
    appdata = os.environ.get('LOCALAPPDATA', '')
    program = os.environ.get('ProgramFiles', '')
    for root in (appdata, program):
        if root:
            for relative in (f'Programs/Python/Python{short}/python.exe',
                             f'Python{short}/python.exe'):
                path = Path(root) / relative
                if path.is_file():
                    candidates.append((str(path),))
    if appdata:
        for relative in (f'Python/pythoncore-{dotted}-64/python.exe',
                         f'Python/pythoncore-{dotted}/python.exe',
                         f'Python/bin/python{dotted}.exe'):
            path = Path(appdata) / relative
            if path.is_file():
                candidates.append((str(path),))
    for cmd in candidates:
        try:
            proc = run([*cmd, '-c',
                        'import sys;print("%d.%d"%sys.version_info[:2])'],
                       capture_output=True, text=True, timeout=8,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0 and proc.stdout.strip() == dotted:
            return cmd
    return None


def venv_interpreter(venv: Path, windows=None):
    if windows is None:
        windows = os.name == 'nt'
    return Path(venv) / ('Scripts/python.exe' if windows else 'bin/python')


def installed_venv_version(venv: Path):
    """Read existing venv metadata without executing arbitrary old dependencies."""
    cfg = Path(venv) / 'pyvenv.cfg'
    if not cfg.exists():
        return None
    for line in cfg.read_text(encoding='utf-8', errors='replace').splitlines():
        if line.lower().startswith('version ='):
            try:
                major, minor, *_ = line.split('=', 1)[1].strip().split('.')
                return int(major), int(minor)
            except (ValueError, IndexError):
                return None
    return None


def venv_for_runtime(project_root: Path, version, windows=None):
    """Preserve an incompatible pre-existing .venv instead of destroying it."""
    if tuple(version[:2]) not in STABLE_VERSIONS:
        raise ValueError('Chỉ tạo môi trường ảo cho Python 3.13, 3.14 hoặc 3.15.')
    base = Path(project_root) / '.venv'
    existing = installed_venv_version(base)
    if existing is None and venv_interpreter(base, windows).exists():

        return Path(project_root) / f'.venv-py{version[0]}{version[1]}'
    if existing is not None and existing != tuple(version):
        return Path(project_root) / f'.venv-py{version[0]}{version[1]}'
    return base


def dependency_fingerprint(project_root: Path, version):
    import hashlib
    h = hashlib.sha256()
    h.update(f'python={version[0]}.{version[1]}\n'.encode())
    for name in ('requirements.txt', 'requirements-dev.txt'):
        h.update(name.encode())
        h.update((Path(project_root) / name).read_bytes())
    return h.hexdigest()


def import_smoke_code():


    return (
        'import flask, numpy, pandas, scipy, sklearn, joblib, kafka, docx, pytest, waitress;'
        'from sklearn.ensemble import IsolationForest;'
        'assert IsolationForest(n_estimators=2,random_state=0).fit('
        'numpy.array([[0.,0.],[1.,1.],[2.,2.],[3.,3.]])).predict('
        'numpy.array([[1.,1.]])).shape==(1,)'
    )


def runtime_info_report(runtime: Runtime, venv: Path):
    return {
        'supported_python': '3.13-3.15',
        'launcher_python': '%d.%d' % sys.version_info[:2],
        'scientific_python': '3.13-3.15',
        'website_python': '3.13-3.15',
        'venv': str(venv),
        'status': 'RUNTIME_SELECTED_NOT_YET_VALIDATED',
        'note': 'Only Python 3.13, 3.14, 3.15 are accepted. Scientific support still requires actual package and model-fit validation.'
    }
