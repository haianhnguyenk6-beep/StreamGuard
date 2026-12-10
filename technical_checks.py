"""Static self-review that does not require running Flask/Docker or claiming it did."""
from __future__ import annotations
import ast
import json
import re
from pathlib import Path
from jinja2 import Environment,FileSystemLoader,select_autoescape
from storage import ROOT
from translations import VI,EN


def declared_route_names(source):
    names={'static'}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator,ast.Call):
                continue
            func=decorator.func
            if not (isinstance(func,ast.Attribute) and isinstance(func.value,ast.Name)
                    and func.value.id=='app' and func.attr in
                    {'route','get','post','put','patch','delete'}):
                continue
            endpoint=next((kw.value for kw in decorator.keywords if kw.arg=='endpoint'),None)
            if endpoint is None:
                names.add(node.name)
            elif isinstance(endpoint,ast.Constant) and isinstance(endpoint.value,str):
                names.add(endpoint.value)
    return names


def inspect_project(root=ROOT):
    root=Path(root)
    route_src=(root/'app.py').read_text(encoding='utf8')
    names=declared_route_names(route_src)
    templates=sorted((root/'templates').glob('*.html'))
    env=Environment(loader=FileSystemLoader(str(root/'templates')),
                    autoescape=select_autoescape(['html','xml']))
    errors=[]
    for path in templates:
        try:env.get_template(path.name)
        except Exception as exc:errors.append(f'Template syntax {path.name}: {type(exc).__name__}: {exc}')
        body=path.read_text(encoding='utf8')
        for endpoint in re.findall(r"url_for\(\s*['\"]([^'\"]+)['\"]",body):
            if endpoint not in names:
                errors.append(f'Template {path.name} references missing endpoint: {endpoint}')
    if VI.keys()!=EN.keys():errors.append('VI/EN translation dictionary keys differ')
    for sku in ('SG-100','SG-101','SG-102','SG-200','SG-201','SG-300','SG-301','SG-302'):
        if not (root/'static/img'/f'{sku}.png').is_file():errors.append(f'Missing product image: {sku}')
    bat_files=sorted(p.name for p in root.glob('*.bat'))
    if bat_files!=['START_ALL.bat']:errors.append('Expected one .bat: START_ALL.bat; got '+str(bat_files))
    required=['app.py','storage.py','analysis_service.py','adaptive_online.py','ml_engine.py',
              'kafka_worker.py','research.py','acceptance.py','build_research_report.py',
              'report_worker.py','Dockerfile','compose.yaml']
    for filename in required:
        if not (root/filename).is_file():errors.append('Missing file: '+filename)
    return {'status':'PASS' if not errors else 'FAIL','templates':len(templates),
            'route_names':len(names),'bat_files':bat_files,'translation_key_count':len(VI),
            'products_with_offline_images':8,'errors':errors,
            'note':'Static source check only. It does not verify HTTP routes, live browser appearance or Docker.'}


def main():
    result=inspect_project()
    target=ROOT/'reports/acceptance/TECHNICAL_CHECKS.json';target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(0 if result['status']=='PASS' else 1)

if __name__=='__main__':main()
