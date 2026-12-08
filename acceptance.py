"""Reproducible NCKH handoff audit, with explicit evidence boundaries.

An offline unit test, local Flask health endpoint, and live Kafka integration are
DIFFERENT levels of evidence. No single check promotes another to PASS.
"""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
from html import escape
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import tempfile
from xml.etree import ElementTree as ET
from storage import ROOT
from dataset_manager import TARGETS, source_path, source_files, source_digest


def audit_python_runtime():
    """Report the actual Python used for analysis; never infer other versions PASS."""
    details={'running_python':'.'.join(map(str,sys.version_info[:3])),
             'running_executable':sys.executable,
             'other_python_versions_tested_here':False}
    record=ROOT/'reports/desktop/PYTHON_RUNTIME.json'
    if record.is_file():
        try:
            data=json.loads(record.read_text(encoding='utf-8'))


            venv = Path(str(data.get('venv','')))
            candidate = venv / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
            actual = Path(sys.executable)
            try:
                matches = candidate.is_file() and candidate.resolve() == actual.resolve()
            except OSError:
                matches = False
            if matches and data.get('launcher_python') in ('3.13','3.14','3.15'):
                details['launcher']=data
            else:
                details['launcher']={'status':'STALE_OR_FOREIGN_RUNTIME_RECORD',
                                     'note':'Record ignored; it does not identify the interpreter running this report.'}
        except (ValueError,OSError):
            details['launcher']={'status':'INVALID'}
    return details

DATASETS=('retail','credit','cosmetics')
DATA_PATHS = dict(TARGETS)


def sha256(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def audit_tests(run_tests=True):
    if not run_tests:return {'status':'NOT_RUN','reason':'--no-tests requested'}
    try:
        with tempfile.TemporaryDirectory(prefix='sg-acceptance-') as tmp:
            xml=Path(tmp)/'pytest.xml'
            p=subprocess.run([sys.executable,'-m','pytest','-q','--disable-warnings',
                              f'--junitxml={xml}','tests'],
                             cwd=ROOT,capture_output=True,text=True,timeout=180)
            log=(p.stdout+'\\n'+p.stderr)[-4000:]
            if not xml.is_file():
                return {'status':'ERROR','exit_code':p.returncode,'output':log,'reason':'Missing JUnit report'}
            suites=list(ET.parse(xml).getroot().iter('testsuite'))
            totals={k:sum(int(s.get(k,0)) for s in suites)
                    for k in ('tests','failures','errors','skipped')}
    except (subprocess.TimeoutExpired,OSError,ET.ParseError,ValueError) as exc:
        return {'status':'ERROR','reason':f'{type(exc).__name__}: {exc}'}
    if any(n<0 for n in totals.values()) or totals['tests']<=0 or sum(totals[k] for k in ('failures','errors','skipped'))>totals['tests']:
        return {'status':'ERROR','reason':'Invalid or empty JUnit counts','counts':totals}
    status=('FAIL' if p.returncode or totals['failures'] or totals['errors']
            else 'PASS_WITH_SKIPS' if totals['skipped'] else 'PASS')
    return {'status':status,'exit_code':p.returncode,'output':log,**totals,
            'passed':totals['tests']-totals['failures']-totals['errors']-totals['skipped'],
            'note':'Skipped tests are NOT verified; PASS_WITH_SKIPS never means complete HTTP acceptance.'}


def audit_sources():
    result={}
    for kind,path in DATA_PATHS.items():
        path=source_path(kind,path)
        if path.exists() and all(f.is_file() and f.stat().st_size>0 for f in source_files(path)):
            result[kind]={'status':'PRESENT_UNVERIFIED','path':str(path.relative_to(ROOT)),
                          'size_bytes':sum(f.stat().st_size for f in source_files(path)),'sha256':source_digest(path)}
        else:result[kind]={'status':'MISSING','path':str(path.relative_to(ROOT))}
    return result


def audit_research():
    status_path=ROOT/'reports/research/RUN_STATUS.json'
    if not status_path.is_file():return {'status':'NOT_RUN','reason':'Missing reports/research/RUN_STATUS.json'}
    try:report=json.loads(status_path.read_text(encoding='utf8'))
    except (ValueError,OSError) as exc:return {'status':'INVALID','reason':str(exc)}
    datasets=report.get('datasets') or {}
    checks={}
    for kind in DATASETS:
        record=datasets.get(kind,{})
        src=source_path(kind,DATA_PATHS[kind])
        sha=record.get('input_sha256')

        good=(src.exists() and isinstance(sha,str) and sha==source_digest(src))
        checks[kind]={'report_status':record.get('status','MISSING'),
                      'sha256_matches_current_input':bool(good),
                      'rows':record.get('records'),
                      'truncated':record.get('truncated'),
                      'provenance_verified':False}
    all_ok=(report.get('research_complete') is True and all(
        x['report_status']=='PROCESSED' and x['sha256_matches_current_input'] and x['truncated'] is False
        for x in checks.values()))
    return {'status':'FULL_LOCAL_FILES_PROCESSED' if all_ok else 'INCOMPLETE',
            'datasets':checks,'independently_verified_kaggle_origin':False,
            'note':'Even FULL_LOCAL_FILES_PROCESSED does not prove CSV origin or Kafka integration.'}


def audit_flask():
    try:
        with urllib.request.urlopen('http://127.0.0.1:5000/api/health',timeout=2) as r:
            body=json.loads(r.read(4096))
            from instance_identity import get_instance_id
            if (r.status==200 and body.get('ok') is True
                    and body.get('service')=='streamguard'
                    and body.get('instance_id')==get_instance_id(ROOT)
                    and body.get('runtime_python') in ('3.13','3.14','3.15')):
                return {'status':'HTTP_HEALTH_PASS','mode':body.get('mode'),
                        'note':'This only checks /api/health; not role, workflow or browser tests.'}
    except Exception as exc:
        return {'status':'NOT_VERIFIED','reason':type(exc).__name__}
    return {'status':'NOT_VERIFIED'}


def audit_kafka():


    info={'status':'NOT_VERIFIED','docker_engine':'NOT_AVAILABLE',
          'required_proof':'New order ID + docker compose ps + publisher/consumer logs + verify_stream.py'}
    if shutil.which('docker'):
        try:
            r=subprocess.run(['docker','info','--format','{{.ServerVersion}}'],
                             text=True,capture_output=True,timeout=8)
            info['docker_engine']='AVAILABLE' if r.returncode==0 else 'NOT_RUNNING'
        except (OSError,subprocess.TimeoutExpired):info['docker_engine']='UNRESPONSIVE'
    return info


def verdict(report):

    tests=report['tests']
    datasets=report['research']
    if tests['status']=='PASS_WITH_SKIPS':return 'INCOMPLETE_HTTP_TESTS'
    if tests['status']!='PASS':return 'INCOMPLETE_TESTS'
    if datasets['status']!='FULL_LOCAL_FILES_PROCESSED':return 'READY_FOR_DEMO_NOT_FINAL_RESEARCH'
    return 'RESEARCH_DATA_PROCESSED_AWAITING_LIVE_AND_MANUAL_REVIEW'


def make_html(report):
    values=[('Python runtime',report.get('python_runtime',{}).get('running_python','NOT_RECORDED')),
            ('Automated tests',report['tests']['status']),('Dataset 1/2/3',report['research']['status']),
            ('Flask HTTP',report['http']['status']),('Kafka live',report['kafka']['status']),
            ('Final decision',report['verdict'])]
    rows=''.join(f'<tr><th>{escape(k)}</th><td>{escape(v)}</td></tr>' for k,v in values)
    datasets=''.join(f'<tr><th>{escape(k)}</th><td>{escape(v["status"])}</td></tr>'
                     for k,v in report['sources'].items())
    return f'''<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>StreamGuard | Kiểm chứng báo cáo</title><style>
    body{{font-family:system-ui,sans-serif;background:#f5f7fd;color:#23314d;margin:0;padding:32px}}
    main{{max-width:920px;margin:auto}}h1{{font-size:30px}}p{{line-height:1.65}}.panel{{background:white;border:1px solid #e3e7f1;border-radius:18px;padding:24px;margin:16px 0;box-shadow:0 6px 25px #13234a08}}
    th,td{{padding:12px;border-bottom:1px solid #eff0f5;text-align:left}}table{{width:100%;border-collapse:collapse}}
    .warn{{border-left:5px solid #dd9145}}.small{{color:#69758b;font-size:13px}}
    </style></head><body><main><h1>StreamGuard — Hồ sơ kiểm chứng NCKH</h1>
    <p class="small">Tạo lúc {escape(report['created_utc'])}. Đây là báo cáo trạng thái đo được, KHÔNG phải chứng nhận nghiệm thu.</p>
    <section class="panel"><h2>Trạng thái hiện tại</h2><table>{rows}</table></section>
    <section class="panel"><h2>Ba bộ dữ liệu Kaggle</h2><table>{datasets}</table></section>
    <section class="panel warn"><h2>Lưu ý khoa học</h2><p>Online Retail và Cosmetics không có nhãn gian lận chuẩn. Không được báo cáo Precision/Recall/F1 cho dữ liệu không có nhãn. Mã SHA-256 chỉ cho biết file không đổi, không xác minh được nguồn Kaggle. Kafka phải được chạy và xác minh riêng trên Docker.</p></section>
    <section class="panel"><h2>Thứ tự báo cáo</h2><p>1. Đăng nhập Customer/Seller/Admin. 2. Đặt 5 đơn trong 60 giây. 3. Seller xử lý cảnh báo, Admin chỉ xem. 4. Chạy ba thực nghiệm. 5. Trình bày biểu đồ và các giới hạn thực nghiệm. 6. Xác minh Kafka nếu có Docker.</p></section>
    </main></body></html>'''


def generate(out,run_tests=True):
    folder=Path(out);folder.mkdir(parents=True,exist_ok=True)
    report={'created_utc':datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'python_runtime':audit_python_runtime(),
            'tests':audit_tests(run_tests),'sources':audit_sources(),'research':audit_research(),
            'http':audit_flask(),'kafka':audit_kafka()}
    report['verdict']=verdict(report)
    (folder/'ACCEPTANCE_STATUS.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
    md=['# StreamGuard – Kiểm tra trước khi báo cáo NCKH','',
        f'**Thời điểm (UTC):** {report["created_utc"]}',
        f'**Trạng thái:** {report["verdict"]}','',
        '| Hạng mục | Trạng thái |','|---|---|',
        f'| Pytest | {report["tests"]["status"]} |',
        f'| Ba bộ Kaggle | {report["research"]["status"]} |',
        f'| HTTP | {report["http"]["status"]} |',
        f'| Kafka | {report["kafka"]["status"]} |','',
        '## Dữ liệu','']
    for kind,src in report['sources'].items():
        md.append(f'- **{kind}:** {src["status"]} — `{src["path"]}`')
    md+=['','## Điều kiện nghiệm thu còn phải xác minh',
         '1. Chạy Flask và toàn bộ nhóm kiểm thử HTTP và kiểm tra giao diện thực tế trên Windows/PyCharm.',
         '2. Chạy toàn bộ 3 nguồn CSV thực với `python research.py --full`; ghi lại SHA-256, số dòng, tỷ lệ nhãn.',
         '3. Kiểm chứng nguồn tải Kaggle và điều kiện sử dụng của từng file.',
         '4. Chạy Kafka với Docker và lưu transaction ID, logs publisher/consumer, độ trễ và CPU/RAM.',
         '5. Đánh giá kết quả định lượng và các giới hạn, không tự suy diễn ưu thế của Adaptive Learning.',
         '','**Nguyên tắc:** cảnh báo bất thường KHÔNG kết luận gian lận, không tự động hủy đơn.']
    (folder/'ACCEPTANCE_STATUS.md').write_text('\n'.join(md)+'\n',encoding='utf8')
    (folder/'evidence_dashboard.html').write_text(make_html(report),encoding='utf8')
    files=['ACCEPTANCE_STATUS.json','ACCEPTANCE_STATUS.md','evidence_dashboard.html']
    manifest={'generated_utc':report['created_utc'],
              'files':{name:sha256(folder/name) for name in files}}
    (folder/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
    return report


def main():
    p=argparse.ArgumentParser(description='StreamGuard science handoff audit')
    p.add_argument('--out',default='reports/acceptance')
    p.add_argument('--no-tests',action='store_true',help='Fast status-only audit (NOT a test pass)')
    args=p.parse_args()
    r=generate(args.out,run_tests=not args.no_tests)
    print(json.dumps({'verdict':r['verdict'],'tests':r['tests']['status'],
        'research':r['research']['status'],'http':r['http']['status'],
        'kafka':r['kafka']['status']},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
