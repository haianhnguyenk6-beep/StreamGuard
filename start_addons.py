"""Optional, non-blocking research and Kafka startup once website is reachable.

Never claims research/Kafka was validated unless real checks succeed.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from python_compat import STABLE_VERSIONS, import_smoke_code
ROOT=Path(__file__).resolve().parent
LOG_DIR=ROOT/'reports'/'desktop'
STATUS=LOG_DIR/'EXTRAS_STATUS.json'
FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)


def save(**data):
    LOG_DIR.mkdir(parents=True,exist_ok=True)


    prev={}
    if data.get('ai')!='CHECKING' and STATUS.exists():
        try:prev=json.loads(STATUS.read_text('utf-8'))
        except (OSError,ValueError):pass
    prev.update(data)
    tmp=STATUS.with_suffix('.tmp');tmp.write_text(json.dumps(prev,ensure_ascii=False,indent=2),'utf-8');os.replace(tmp,STATUS)


def run(cmd,timeout=900):
    with (LOG_DIR/'addons.log').open('a',encoding='utf-8') as log:
        try:
            return subprocess.run(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL,timeout=timeout,creationflags=FLAGS).returncode==0
        except (OSError,subprocess.TimeoutExpired) as e:
            log.write(type(e).__name__+'\n');return False


def installed():
    return run([sys.executable, '-c', import_smoke_code()], 60)


def _install_scientific_dependencies():
    if run([sys.executable,'-m','pip','install','--disable-pip-version-check',
            '--only-binary=:all:','-r','requirements-dev.txt'],1200):
        return True

    requirements = (ROOT / 'requirements.txt').read_text(encoding='utf-8').splitlines()
    optional = [line.strip() for line in requirements if line.strip().startswith('kaggle>=')]
    core = [
        line.strip()
        for line in requirements
        if line.strip() and not line.lstrip().startswith('#') and line.strip() not in optional
    ]
    development = (ROOT / 'requirements-dev.txt').read_text(encoding='utf-8').splitlines()
    core.extend(line.strip() for line in development if line.strip() and not line.lstrip().startswith(('#', '-r ')))
    ok=run([sys.executable,'-m','pip','install','--disable-pip-version-check',
            '--only-binary=:all:',*core],1200)
    if not ok:
        ok=run([sys.executable,'-m','pip','install','--disable-pip-version-check',
                '--only-binary=numpy,scipy,pandas,scikit-learn',*core],1200)
    if ok and optional:
        run([sys.executable,'-m','pip','install','--disable-pip-version-check',
             '--only-binary=:all:',*optional],300)
    return ok


def _pid_alive(pid):
    if not isinstance(pid,int) or pid<=0:return False
    if os.name=='nt':
        try:
            import ctypes
            k32=ctypes.windll.kernel32
            h=k32.OpenProcess(0x1000,False,pid)
            if not h:return False
            try:
                code=ctypes.c_ulong()
                return bool(k32.GetExitCodeProcess(h,ctypes.byref(code))) and code.value==259
            finally:k32.CloseHandle(h)
        except OSError:return False
    try:
        os.kill(pid,0);return True
    except OSError:return False


def _kafka_protocol_ready(timeout_seconds=45):
    deadline=time.monotonic()+timeout_seconds
    probe=(
        "from kafka import KafkaConsumer; "
        "c=KafkaConsumer(bootstrap_servers=['localhost:29092'],"
        "request_timeout_ms=3000,api_version_auto_timeout_ms=3000); "
        "c.topics(); c.close()"
    )
    while time.monotonic()<deadline:
        if run([sys.executable,'-c',probe],15):
            return True
        time.sleep(1.5)
    return False


def start_streaming():
    marker=LOG_DIR/'kafka_workers_ready.json'
    if marker.exists():
        try:
            prev=json.loads(marker.read_text('utf-8'))
            if _pid_alive(prev.get('producer_pid')) and _pid_alive(prev.get('consumer_pid')) and _kafka_protocol_ready(6):
                save(kafka='WORKERS_STARTED_NOT_YET_E2E_VALIDATED')
                return
        except (ValueError,OSError):pass
        marker.unlink(missing_ok=True)
    if not shutil.which('docker'):
        save(kafka='SKIPPED_DOCKER_NOT_INSTALLED');return
    if not run(['docker','info','--format','{{.ServerVersion}}'],15):
        save(kafka='SKIPPED_DOCKER_NOT_RUNNING');return
    if not run(['docker','compose','up','-d','kafka'],180):
        save(kafka='FAILED_TO_START_BROKER');return

    from socket import create_connection
    reachable=False
    for _ in range(30):
        try:
            with create_connection(('127.0.0.1',29092),timeout=1):
                reachable=True;break
        except OSError:time.sleep(1)
    if not reachable or not _kafka_protocol_ready(45):
        save(kafka='BROKER_NOT_REACHABLE');return
    procs={}
    for role in ('producer','consumer'):
        log=(LOG_DIR/f'kafka_{role}.log').open('a',encoding='utf-8')
        try:
            procs[role]=subprocess.Popen([sys.executable,'kafka_worker.py',role],cwd=ROOT,
                                         stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                                         creationflags=FLAGS)
        finally:log.close()
    time.sleep(1.5)
    if not all(p.poll() is None for p in procs.values()):
        for p in procs.values():
            if p.poll() is None:p.terminate()
        save(kafka='FAILED_WORKER_STARTUP');return
    marker.write_text(json.dumps({
        'started_at':time.time(),'broker':'localhost:29092',
        'producer_pid':procs['producer'].pid,'consumer_pid':procs['consumer'].pid,
    }),'utf-8')
    save(kafka='WORKERS_STARTED_NOT_YET_E2E_VALIDATED')


def main():
    if tuple(sys.version_info[:2]) not in STABLE_VERSIONS:
        save(ai='UNSUPPORTED_PYTHON',kafka='SKIPPED',research='SKIPPED');return
    save(ai='CHECKING',research='PENDING',kafka='PENDING')
    from prepare_datasets import locate_archives
    save(original_archives=locate_archives())
    if not installed():
        save(ai='INSTALLING_BINARY_WHEELS')
        if not _install_scientific_dependencies():
            save(ai='FAILED_DEPENDENCY_INSTALL',research='SKIPPED',kafka='SKIPPED');return
    if not installed():
        save(ai='FAILED_MODEL_SMOKE_TEST',research='SKIPPED',kafka='SKIPPED');return
    save(ai='PASS_MODEL_FIT')
    try:
        from demo_data import prepare_demo_model
        from ml_engine import MODEL_PATH
        if not MODEL_PATH.exists():
            prepare_demo_model()


        from ml_engine import model_readiness
        save(demo_model=model_readiness())
    except Exception as exc:
        with (LOG_DIR/'addons.log').open('a',encoding='utf-8') as log:
            log.write(f'demo_model error: {type(exc).__name__}: {exc}\n')
        save(demo_model=f'ERROR:{type(exc).__name__}')

    if (ROOT/'report_worker.py').exists():
        log=(LOG_DIR/'research.log').open('a',encoding='utf-8')
        try:
            subprocess.Popen([sys.executable,'report_worker.py','--prepare-only'],cwd=ROOT,
                             stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                             creationflags=FLAGS)
        finally:log.close()
        save(research='DATA_PREPARATION_STARTED_CHECK_RESEARCH_LOG; BENCHMARK_MANUAL')
    start_streaming()


if __name__=='__main__':
    try:main()
    except Exception as exc:
        save(phase='FAILED',error=f'{type(exc).__name__}: {exc}')
        raise
