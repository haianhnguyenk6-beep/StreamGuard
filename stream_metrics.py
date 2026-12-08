"""Conservative observed StreamGuard metrics with explicit measurement scope.

An SQLite snapshot alone cannot establish Kafka throughput. The independent
Docker snapshot is optional and is never represented as a performance test.
"""
import argparse
import json
import math
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from storage import session, init_db


def percentile(samples, proportion):
    """Nearest-rank percentile, not a rounded array index."""
    if not samples:
        return None
    ranked = sorted(samples)
    return ranked[max(0, math.ceil(proportion * len(ranked)) - 1)]


def docker_resource_snapshot(timeout=12):
    """Sample actual containers with Docker Compose; NOT this metrics process."""
    if not shutil.which('docker'):
        return {'status': 'NOT_AVAILABLE', 'containers': []}
    try:
        result = subprocess.run(
            ['docker', 'compose', 'stats', '--no-stream', '--format', 'json'],
            capture_output=True, text=True, timeout=timeout, check=False,
            cwd=Path(__file__).resolve().parent,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {'status': 'NOT_VERIFIED', 'reason': type(exc).__name__, 'containers': []}
    if result.returncode != 0:
        return {'status': 'NOT_RUNNING_OR_STATS_UNAVAILABLE',
                'reason': result.stderr.strip()[:300], 'containers': []}
    raw = result.stdout.strip()
    if not raw:
        return {'status': 'NO_CONTAINERS', 'containers': []}
    try:

        try:
            parsed = json.loads(raw)
            containers = parsed if isinstance(parsed, list) else [parsed]
        except json.JSONDecodeError:
            containers = [json.loads(line) for line in raw.splitlines() if line.strip()]
        safe = []
        for item in containers:
            if not isinstance(item, dict):
                continue
            safe.append({key: item.get(key) for key in
                         ('Name', 'Service', 'CPUPerc', 'MemUsage', 'MemPerc',
                          'NetIO', 'BlockIO', 'PIDs')})
        return {'status': 'SNAPSHOT_ONLY', 'containers': safe,
                'note': 'One container resource snapshot, not benchmark averages or Kafka E2E proof.'}
    except (json.JSONDecodeError, TypeError):
        return {'status': 'UNPARSEABLE_DOCKER_OUTPUT', 'containers': []}


def summarize(include_docker=True):
    init_db()
    with session() as db:
        rows = db.execute('''SELECT occurred_ns,analyzed_ns,status,analysis_via,amount FROM transactions
                            ORDER BY occurred_ns DESC LIMIT 10000''').fetchall()
        outbox = db.execute('SELECT COUNT(*) FROM outbox WHERE published_ns IS NULL').fetchone()[0]
    completed = [r for r in rows if r['analyzed_ns'] is not None]
    latency = [max(0, (r['analyzed_ns']-r['occurred_ns'])/1e6)
               for r in completed if r['analyzed_ns'] >= r['occurred_ns']]
    arrivals = [r['occurred_ns'] for r in completed]
    arrival_span = (max(arrivals)-min(arrivals))/1e9 if len(arrivals)>1 else 0
    kafka_scored = sum(1 for r in completed if r['analysis_via'] == 'kafka')
    unknown_scored = sum(1 for r in completed if r['analysis_via'] == 'unknown')
    return {
        'sampled_at_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'measurement_scope': 'MOST_RECENT_10000_DATABASE_TRANSACTIONS',
        'sample_count': len(rows),
        'analyzed': len(completed),
        'analysis_via_kafka_count': kafka_scored,
        'analysis_via_unknown_count': unknown_scored,
        'pending_outbox': outbox,


        'throughput_events_per_second': None,
        'observed_completed_transaction_arrival_rate_events_per_second':
            round(len(completed)/arrival_span, 4) if arrival_span>0 else None,
        'latency_ms_median': round(median(latency), 3) if latency else None,
        'latency_ms_p95': round(percentile(latency, .95), 3) if latency else None,
        'latency_scope': 'database occurred_ns -> analyzed_ns, including wait and processing',
        'docker_container_resources': docker_resource_snapshot() if include_docker else
            {'status': 'NOT_MEASURED', 'containers': []},
        'current_process_ram_mb': None,
        'current_process_cpu_percent': None,
        'live_kafka_verified': False,
        'notes': ('Observed database arrival rate is NOT verified Kafka throughput. '
                  'Docker stats is a point-in-time resource snapshot, NOT a load-test mean. '
                  'Verification requires a new real Kafka transaction and live evidence.'),
    }


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--out', default='reports/stream_metrics.json')
    p.add_argument('--no-docker', action='store_true')
    args=p.parse_args()
    report=summarize(include_docker=not args.no_docker)
    path=Path(args.out)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
