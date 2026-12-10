"""Runs a research pass then an acceptance audit in the separate one-click worker.

It never substitutes sample files for missing Kaggle sources. A research result
is only written for sources that are physically present.
"""
from __future__ import annotations

from python_compat import require_supported_python
require_supported_python(scientific=True)
import argparse
import json
import logging
import os
import traceback
from pathlib import Path
from storage import ROOT
from acceptance import DATA_PATHS,generate
from research import run_all
from dataset_manager import source_path,source_files,import_local_archives


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true", help="Verify and import data without running research comparisons")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    from prepare_datasets import locate_archives
    archive_status = locate_archives()
    logging.info('Original archives: %s', archive_status)
    if not all(value in {'VERIFIED_EXISTING', 'COPIED_AND_VERIFIED'} for value in archive_status.values()):
        logging.error('Original archives incomplete or invalid; benchmark not started.')
        raise SystemExit(2)
    import_status = import_local_archives()
    logging.info('Local archive import: %s', import_status)
    if len(import_status) != 7 or any(value not in {'IMPORTED', 'EXISTING_VALID_HEADER'} for value in import_status.values()):
        logging.error('CSV import incomplete; benchmark not started.')
        raise SystemExit(2)
    if args.prepare_only:
        logging.info('All seven CSVs prepared; benchmarks remain explicit offline research.')
        return
    paths={kind:source_path(kind,path) for kind,path in DATA_PATHS.items()}
    full=all(p.exists() and all(f.is_file() and f.stat().st_size>0 for f in source_files(p)) for p in paths.values())
    cap_raw=os.getenv('STREAMGUARD_RESEARCH_MAX_ROWS')
    cap=int(cap_raw) if cap_raw is not None else (0 if full else 200000)
    logging.info('Research mode: %s; raw row cap: %s', 'ALL_THREE' if full else 'PARTIAL/MISSING',cap)
    failed=False
    try:
        result=run_all(paths,ROOT/'reports/research',limit=cap)
        logging.info('Research results saved: %s',result)
        if result.get('datasets',{}).get('credit',{}).get('status')=='PROCESSED':
            from adaptive_full_benchmark import main as adaptive_main
            adaptive_main(['--credit',str(paths['credit']),'--out',str(ROOT/'reports/research/adaptive_full')])
    except Exception:
        failed=True
        logging.exception('Research run failed (will still emit acceptance status)')
    try:
        status=generate(ROOT/'reports/acceptance',run_tests=True)
        logging.info('Acceptance status: %s',status['verdict'])
        from build_research_report import build
        result=build(ROOT/'reports/BAO_CAO_NCKH_DU_THAO.docx')
        logging.info('Editable NCKH report saved: %s',result)
    except Exception:
        failed=True
        logging.exception('Acceptance report generation failed')


    if failed:raise SystemExit(2)

if __name__=='__main__':main()
