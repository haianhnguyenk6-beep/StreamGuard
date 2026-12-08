"""Download official Kaggle archives, then validate/atomically import each CSV.

Requires internet and user-authenticated Kaggle CLI. No credentials are stored.
"""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from dataset_manager import SOURCE_URLS, TARGETS, COSMETICS_MONTHS, import_file


def main():
    p=argparse.ArgumentParser();p.add_argument('--kind',choices=[*TARGETS,'all'],default='all')
    a=p.parse_args()
    cli=shutil.which('kaggle') or shutil.which('kaggle',path=str(Path(sys.executable).parent))
    if not cli:
        raise SystemExit('Install/authenticate Kaggle CLI first (pip install kaggle; kaggle auth login).')
    for kind in TARGETS if a.kind=='all' else (a.kind,):
        slug=SOURCE_URLS[kind].split('/datasets/',1)[1]
        with tempfile.TemporaryDirectory(prefix='streamguard-kaggle-') as folder:
            print('Downloading',kind,flush=True)
            subprocess.run([cli,'datasets','download','-d',slug,'-p',folder],check=True)
            archives=list(Path(folder).glob('*.zip'))
            if len(archives)!=1:
                raise RuntimeError('Expected exactly one downloaded ZIP for '+kind)
            for month in COSMETICS_MONTHS if kind=='cosmetics' else (None,):
                state=import_file(archives[0],kind,month=month)
                print('Imported:',state,flush=True)
    print('Validated CSV headers; origin still requires independent verification. Cosmetics imports all five months.')

if __name__=='__main__':main()
