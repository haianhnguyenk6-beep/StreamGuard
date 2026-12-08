"""Headless one-click StreamGuard bootstrap: website first, optional extras second.

Only Python's standard library is required at entry. This file never invokes
Tkinter, PowerShell dialogs, or a management console. It does not download
Docker or Python without user consent. Results are written to logs/status JSON.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

from instance_identity import get_instance_id
from storage import has_admin
from python_compat import STABLE_VERSIONS, Runtime, runtime_info_report, venv_interpreter, venv_for_runtime

ROOT=Path(__file__).resolve().parent
LOG_DIR=ROOT/'reports'/'desktop'
STATUS=LOG_DIR/'START_STATUS.json'
URL='http://127.0.0.1:5000'
FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)


def write_status(**items):
    LOG_DIR.mkdir(parents=True,exist_ok=True)
    data={}
    if STATUS.exists():
        try:data=json.loads(STATUS.read_text(encoding='utf-8'))
        except (ValueError,OSError):pass

    if items.get('phase') == 'STARTING':
        data = {}
    data.update(items)
    temp=STATUS.with_suffix('.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    os.replace(temp,STATUS)


def run_logged(args, log_name='install.log', timeout=900):
    LOG_DIR.mkdir(parents=True,exist_ok=True)
    with (LOG_DIR/log_name).open('a',encoding='utf-8') as out:
        out.write('\n> '+ ' '.join(map(str,args))+'\n');out.flush()
        try:
            p=subprocess.run(list(map(str,args)),cwd=ROOT,stdin=subprocess.DEVNULL,
                             stdout=out,stderr=subprocess.STDOUT,timeout=timeout,
                             creationflags=FLAGS)
            return p.returncode==0
        except (OSError,subprocess.TimeoutExpired) as exc:
            out.write('ERROR '+type(exc).__name__+'\n')
            return False


def healthy():
    try:
        with urllib.request.urlopen(URL+'/api/health',timeout=1.5) as r:
            obj=json.load(r)
            return (r.status==200 and obj.get('ok') is True and obj.get('service')=='streamguard'
                    and obj.get('instance_id')==get_instance_id(ROOT)
                    and obj.get('runtime_python') in ('3.13','3.14','3.15'))
    except (OSError,ValueError,TimeoutError):return False


def first_setup_url():
    path=ROOT/'data'/'streamguard.sqlite3'
    db_path=Path(os.environ.get('STREAMGUARD_DB',str(path)))
    if not db_path.exists():return URL+'/setup'
    try:
        with sqlite3.connect(db_path) as db:
            row=has_admin(db)
        return URL+('/login' if row else '/setup')
    except sqlite3.Error:return URL+'/setup'


def get_runtime():
    version=tuple(sys.version_info[:2])
    if version not in STABLE_VERSIONS:
        raise RuntimeError('Cần Python 3.13, 3.14 hoặc 3.15. Các phiên bản khác không được hỗ trợ.')
    return version


def _venv_works(py, version):
    """Validate *actual* Python inside a venv, not pyvenv.cfg alone."""
    return (py.is_file() and run_logged([
        str(py), '-c',
        'import sys;sys.exit(0 if sys.version_info[:2] == %r else 1)' % (tuple(version),)
    ], 'install.log', 20))


def _usable_venv(version):
    """Preserve a broken/moved venv and prepare a separate recovery venv.

    Windows copied Python virtual environments may contain stale absolute paths.
    Never delete or overwrite an existing broken environment automatically.
    """
    version = tuple(version)
    venv = venv_for_runtime(ROOT, version, windows=(os.name == 'nt'))
    py = venv_interpreter(venv, windows=(os.name == 'nt'))
    if venv.exists() and not _venv_works(py, version):
        write_status(phase='RECOVERING_OLD_VENV', unusable_venv=str(venv))
        prefix = '.venv-py%d%d-recovery' % version
        for i in range(1, 6):
            candidate = ROOT / (prefix if i == 1 else f'{prefix}-{i}')
            candidate_py = venv_interpreter(candidate, windows=(os.name == 'nt'))
            if _venv_works(candidate_py, version):
                return candidate, candidate_py

            if not candidate.exists():
                return candidate, candidate_py
        raise RuntimeError('Không tìm được thư mục .venv khôi phục còn trống (xem install.log).')
    return venv, py


def prepare_environment(version):
    if tuple(version) not in STABLE_VERSIONS:
        raise RuntimeError('Chỉ chuẩn bị môi trường cho Python 3.13, 3.14 hoặc 3.15.')
    venv, py = _usable_venv(version)
    if not py.is_file():
        write_status(phase='CREATING_VENV',python='%d.%d'%version,venv=str(venv))
        if not run_logged([sys.executable,'-m','venv',str(venv)],'install.log',240):
            raise RuntimeError('Không thể tạo môi trường .venv (xem install.log).')
        if not _venv_works(py, version):
            raise RuntimeError('Môi trường ảo tạo xong nhưng Python không khởi động được (xem install.log).')
    if not run_logged([str(py),'-c','import flask,waitress'],'install.log',30):
        write_status(phase='INSTALLING_WEB')
        cmd=[str(py),'-m','pip','install','--disable-pip-version-check',
             '--only-binary=:all:','-r','requirements-web.txt']
        if not run_logged(cmd,'install.log',1200):
            raise RuntimeError('Không thể cài Flask/Waitress. Kiểm tra Internet và install.log.')
        if not run_logged([str(py),'-c','import flask,waitress'],'install.log',30):
            raise RuntimeError('Cài đặt kết thúc nhưng Flask/Waitress vẫn không import được (xem install.log).')
    runtime_file=LOG_DIR/'PYTHON_RUNTIME.json'
    runtime_file.parent.mkdir(parents=True,exist_ok=True)
    info=runtime_info_report(Runtime((sys.executable,),version),venv)
    runtime_file.write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf-8')
    return py


def launch_website(py):
    if healthy():return True
    LOG_DIR.mkdir(parents=True,exist_ok=True)
    out=(LOG_DIR/'web.log').open('a',encoding='utf-8')
    env=dict(os.environ)
    env.setdefault('STREAM_MODE','auto')
    try:
        proc=subprocess.Popen([str(py),'web_runner.py'],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,
                              stdout=out,stderr=subprocess.STDOUT,creationflags=FLAGS)
    finally:
        out.close()
    for _ in range(80):
        if healthy():return True
        if proc.poll() is not None:break
        time.sleep(.5)
    raise RuntimeError('Flask không phản hồi trên cổng 5000; xem web.log. Có thể cổng 5000 đang bị chiếm.')


def launch_diagnostics(py):
    """Generate a read-only evidence snapshot without blocking the browser."""
    LOG_DIR.mkdir(parents=True,exist_ok=True)
    out=(LOG_DIR/'deep_check.log').open('a',encoding='utf-8')
    try:
        subprocess.Popen([str(py),'deep_check.py'],cwd=ROOT,stdin=subprocess.DEVNULL,
                         stdout=out,stderr=subprocess.STDOUT,creationflags=FLAGS)
    except OSError as exc:
        out.write(f'Deep diagnostics unavailable: {type(exc).__name__}\n')
    finally:
        out.close()


def launch_addons(py,version):
    if version not in STABLE_VERSIONS:
        raise RuntimeError('Không thể khởi chạy AI: Python không được hỗ trợ (yêu cầu 3.13–3.15).')


    out=(LOG_DIR/'addons.log').open('a',encoding='utf-8')
    try:
        subprocess.Popen([str(py),'start_addons.py'],cwd=ROOT,stdin=subprocess.DEVNULL,
                         stdout=out,stderr=subprocess.STDOUT,creationflags=FLAGS)
    finally:out.close()


def main():
    version=get_runtime()
    write_status(phase='STARTING',python='%d.%d'%version,
                 runtime_mode='web_and_optional_AI')
    if healthy():
        write_status(phase='WEB_RUNNING',web='PASS',note='An existing StreamGuard server was reused')



        webbrowser.open(first_setup_url())
        return 0
    marker=ROOT/'reports'/'desktop'/'kafka_workers_ready.json'
    if marker.exists():marker.unlink()
    py=prepare_environment(version)
    write_status(phase='STARTING_WEB',venv_python=str(py))
    launch_website(py)
    write_status(phase='WEB_RUNNING',web='PASS',website=first_setup_url())
    webbrowser.open(first_setup_url())
    launch_diagnostics(py)
    launch_addons(py,version)
    return 0


if __name__=='__main__':
    try:
        sys.exit(main())
    except Exception as exc:


        try:launch_diagnostics(Path(sys.executable))
        except Exception:pass
        write_status(phase='START_FAILED',web='FAIL',error=f'{type(exc).__name__}: {exc}')
        print('STREAMGUARD STARTUP ERROR:',exc,file=sys.stderr)
        print('Chi tiết: reports\\desktop\\install.log / web.log / START_STATUS.json',file=sys.stderr)
        sys.exit(1)
