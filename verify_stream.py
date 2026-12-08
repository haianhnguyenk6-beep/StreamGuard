"""Evidence-focused probe: checks a specific LIVE website transaction ID.

A local inline transaction can NEVER pass a Kafka verification because the
outbox row must be explicitly tagged `published_via=kafka` by the producer.
"""
import argparse
import json
import math
import os
import subprocess
from pathlib import Path
from storage import session


def verify(txid):
    with session() as db:
        row=db.execute('''SELECT t.id,t.status,t.analysis_via,t.analyzed_ns,t.occurred_ns,t.anomaly_score,t.model_source,
                    o.published_ns,o.published_via FROM transactions t
                    JOIN outbox o ON o.transaction_id=t.id WHERE t.id=?''',(txid,)).fetchone()
    if row is None:return {'verified':False,'reason':'Unknown transaction ID'}
    evidence=dict(row)
    good=(evidence['published_via']=='kafka' and evidence['published_ns'] is not None
          and evidence['analysis_via']=='kafka'
          and evidence['status']!='pending' and evidence['analyzed_ns'] is not None
          and evidence['analyzed_ns']>=evidence['occurred_ns'])
    model_scored=(evidence['status'] in ('normal','anomaly')
                  and evidence['anomaly_score'] is not None
                  and isinstance(evidence['anomaly_score'], (int,float))
                  and math.isfinite(evidence['anomaly_score'])
                  and isinstance(evidence['model_source'], str)
                  and evidence['model_source'].startswith('isolation_forest'))
    return {'verified':good,'model_scored':model_scored if good else False,
            'reason':('Kafka publication and a Kafka-path analysis were recorded for this exact ID; '
                      'broker logs and an independent live run are still required'
                      if good else 'Missing Kafka publication, Kafka-path analysis, or valid timestamps'),
            'note':'Pipeline delivery and a scored ML prediction are separate evidence levels.',
            'transaction':evidence,
            'end_to_end_ms':round((evidence['analyzed_ns']-evidence['occurred_ns'])/1e6,3) if good else None}


def main():
    p=argparse.ArgumentParser();p.add_argument('--transaction-id',required=True)
    p.add_argument('--out',default='reports/stream_verification.json')
    a=p.parse_args();report=verify(a.transaction_id)
    path=Path(a.out);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    raise SystemExit(0 if report['verified'] else 2)

if __name__=='__main__':main()
