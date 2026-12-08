import json
from pathlib import Path
from docx import Document
import build_research_report
import acceptance


def test_docx_does_not_include_stale_unverified_metrics(tmp_path,monkeypatch):

    reports=tmp_path/'reports';folder=reports/'research'/'credit';folder.mkdir(parents=True)
    folder.joinpath('evidence.json').write_text(json.dumps({'source_sha256':'deadbeef',
        'research':{'total_rows':123,'models':[{'model':'FABRICATED_MODEL',
        'f1':0.99,'precision':0.99,'recall':0.99,'flagged_rate':0.99,'fit_ms':1}]},
        'raw_quality':{'truncated':False}}))
    (reports/'research'/'RUN_STATUS.json').write_text(json.dumps({'datasets':{'credit':{
        'status':'PROCESSED','input_sha256':'deadbeef'}}}))
    monkeypatch.setattr(build_research_report,'DATA_PATHS',{
        k:tmp_path/k for k in ('retail','credit','cosmetics')})
    output=tmp_path/'out.docx'
    result=build_research_report.build(output,report_root=reports)
    assert result['draft_only'] is True
    doc=Document(output)
    text=' '.join(p.text for p in doc.paragraphs)
    assert 'FABRICATED_MODEL' not in text
    assert 'chưa có số liệu' in text.lower() or 'chưa có kết quả' in text.lower()
