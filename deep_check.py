"""Read-only, no-terminal diagnostic report for StreamGuard Windows/PyCharm.

Never claims a platform is tested because another runtime passed. No elevation,
secret collection, test dataset generation, Docker changes, or network downloads.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import shutil
import socket
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT/'reports'/'deep_check'
REQUIRED_MONTHS = ('2019-Oct.csv', '2019-Nov.csv', '2019-Dec.csv', '2020-Jan.csv', '2020-Feb.csv')
SOURCES = {
    'online_retail': ROOT/'data/kaggle/online_retail/data.csv',
    'credit_card': ROOT/'data/kaggle/creditcard/creditcard.csv',
    'cosmetics_october': ROOT/'data/kaggle/cosmetics/2019-Oct.csv',
}


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024),b''):
            h.update(chunk)
    return h.hexdigest()


def check_web(url='http://127.0.0.1:5000/api/health'):
    try:
        with urllib.request.urlopen(url,timeout=2) as response:
            data=json.load(response)
        if response.status==200 and data.get('ok') and data.get('service')=='streamguard':
            runtime=data.get('runtime_python')
            return {'status':'REACHABLE_NOT_FULLY_TESTED' if runtime in ('3.13','3.14','3.15')
                              else 'UNSUPPORTED_OR_UNKNOWN_SERVER_RUNTIME',
                    'instance_id':data.get('instance_id'),'mode':data.get('mode'),
                    'runtime_python':runtime}
        return {'status':'UNVERIFIED_WRONG_SERVICE'}
    except (OSError,urllib.error.URLError,ValueError,TimeoutError) as exc:
        return {'status':'NOT_REACHABLE','reason':type(exc).__name__}


def check_docker():
    exe=shutil.which('docker')
    if not exe:return {'status':'NOT_INSTALLED','kafka_end_to_end':'NOT_VERIFIED'}
    try:
        p=subprocess.run([exe,'info','--format','{{.ServerVersion}}'],
                         timeout=9,capture_output=True,text=True)
        return {'status':'ENGINE_REACHABLE' if p.returncode==0 else 'ENGINE_NOT_RUNNING',
                'kafka_end_to_end':'NOT_VERIFIED'}
    except (OSError,subprocess.TimeoutExpired) as exc:
        return {'status':'NOT_VERIFIED','reason':type(exc).__name__,
                'kafka_end_to_end':'NOT_VERIFIED'}


def check_broker():
    try:
        with socket.create_connection(('127.0.0.1',29092),timeout=1):
            return {'status':'TCP_OPEN_NOT_KAFKA_PROOF','kafka_end_to_end':'NOT_VERIFIED'}
    except OSError as exc:
        return {'status':'PORT_NOT_OPEN','reason':type(exc).__name__,
                'kafka_end_to_end':'NOT_VERIFIED'}


def dataset_inventory():
    data={}
    for kind,path in SOURCES.items():
        if not path.is_file():
            data[kind]={'status':'MISSING','path':str(path.relative_to(ROOT))}
        else:
            data[kind]={'status':'LOCAL_SOURCE_UNVERIFIED','path':str(path.relative_to(ROOT)),
                        'size_bytes':path.stat().st_size,'sha256':digest(path)}
    present=[name for name in REQUIRED_MONTHS
             if (ROOT/'data/kaggle/cosmetics'/name).is_file()]
    data['cosmetics_source_coverage']={
        'status':'FIVE_MONTHS_PRESENT_UNVERIFIED' if len(present)==5 else 'PARTIAL_MONTHS',
        'present_months':present,'expected_months':list(REQUIRED_MONTHS),
        'note':'Research automatically evaluates all five months if present; otherwise defaults to October only.'}
    return data


def check_sqlite():
    db=Path(os.environ.get('STREAMGUARD_DB',str(ROOT/'data/streamguard.sqlite3')))
    if not db.is_file():return {'status':'NOT_CREATED'}
    try:

        with sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True,timeout=2) as c:
            row=c.execute('PRAGMA integrity_check').fetchone()
            integrity=row[0] if row else 'NO_RESULT'
            cols=[r[1] for r in c.execute('PRAGMA table_info(transactions)')]
        return {'status':'PASS' if integrity=='ok' else 'FAIL',
                'integrity_check':integrity,
                'analysis_via_migration_present':'analysis_via' in cols}
    except (sqlite3.Error,OSError) as exc:
        return {'status':'NOT_VERIFIED','reason':type(exc).__name__}


def check_runtime():
    observed=f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}'
    packages={name:bool(importlib.util.find_spec(name)) for name in
              ('flask','waitress','numpy','scipy','pandas','sklearn','kafka','docx','pytest')}
    supported=(sys.version_info.major,sys.version_info.minor) in ((3,13),(3,14),(3,15))
    return {'current_python':observed,
            'version_status':'SCIENTIFIC_CANDIDATE_NOT_VALIDATED' if supported else
                             'UNSUPPORTED',
            'packages_importable_unverified':packages,
            'note':'Installed/importable is not the same as tested; only actual model fit + suite verifies this interpreter.'}


def run_audit(output=OUTPUT):
    folder=Path(output)
    folder.mkdir(parents=True,exist_ok=True)
    report={
        'created_utc':datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'platform':{'system':platform.system(),'architecture':platform.machine(),
                    'os_version':platform.release()},
        'runtime':check_runtime(),
        'web':check_web(),
        'sqlite':check_sqlite(),
        'docker':check_docker(),
        'broker':check_broker(),
        'datasets':dataset_inventory(),
        'windows_bat_test':('NOT_EXECUTED_BY_THIS_AUDIT'
                             if os.name=='nt' else 'NOT_RUN_LINUX_ENVIRONMENT'),
        'python_other_versions':'NOT_EXECUTED_BY_THIS_AUDIT',
        'kafka_live_e2e':'NOT_VERIFIED',
        'reported_performance':'NOT_VERIFIED_UNTIL_INSTRUMENTED_LOAD_TEST',
        'no_privilege_escalation':True,
    }
    out=folder/'DEEP_CHECK.json'
    tmp=out.with_suffix('.tmp')
    tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    os.replace(tmp,out)
    def section(label,obj):
        return f'- **{label}:** `{obj.get("status", "NOT_VERIFIED")}`'
    md=[
        '# StreamGuard – Chẩn đoán chuyên sâu (không yêu cầu Terminal)',
        '',f'**Thời gian UTC:** {report["created_utc"]}',
        f'**Python thực tế:** {report["runtime"]["current_python"]}',
        f'**Hệ điều hành:** {report["platform"]["system"]}',
        '', '## Các phép kiểm tra trực tiếp',
        section('Website',report['web']), section('SQLite',report['sqlite']),
        section('Docker Engine',report['docker']),section('Cổng Kafka',report['broker']),
        '', '## Dữ liệu gốc',
    ]
    for key,item in report['datasets'].items():
        md.append(section(key,item))
    md += ['', '## Giới hạn kết luận',
           '- Không tự yêu cầu quyền quản trị hay tải/cài bất cứ phần mềm nào.',
           '- Cổng Kafka mở không chứng minh Consumer đã xử lý giao dịch.',
           '- Kiểm tra HTTP health không thay thế kiểm thử Customer/Seller/Admin.',
           '- Hiện module nghiên cứu chỉ đánh giá Cosmetics tháng 10/2019; nguồn gốc Kaggle vẫn chưa xác thực.',
           '- Một báo cáo chỉ được dùng để đối chiếu môi trường đã thực sự chạy, không đại diện Python 3.14/3.15 (và không xác nhận các phiên bản không hỗ trợ).',
           '- Khi cần log trên Windows: `reports/desktop/` và `reports/deep_check/DEEP_CHECK.json`.']
    (folder/'DEEP_CHECK.md').write_text('\n'.join(md)+'\n',encoding='utf8')
    return report


if __name__=='__main__':
    result=run_audit()
    print(json.dumps({'web':result['web']['status'], 'sqlite':result['sqlite']['status'],
                      'docker':result['docker']['status'],
                      'kafka':result['kafka_live_e2e']},ensure_ascii=False))
