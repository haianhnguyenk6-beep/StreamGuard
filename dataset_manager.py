"""Safe local Kaggle CSV/ZIP import; no login secrets and no shell commands.

No inference about source provenance: a CSV header is only a shape check.
"""
from __future__ import annotations
import csv
import hashlib
import os
import tempfile
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent
TARGETS={
    'retail': ROOT/'data'/'kaggle'/'online_retail'/'data.csv',
    'credit': ROOT/'data'/'kaggle'/'creditcard'/'creditcard.csv',
    'cosmetics': ROOT/'data'/'kaggle'/'cosmetics'/'2019-Oct.csv',
}
COSMETICS_MONTHS=('2019-Oct.csv','2019-Nov.csv','2019-Dec.csv','2020-Jan.csv','2020-Feb.csv')

def source_path(kind,path):
    path=Path(path)
    if kind=='cosmetics' and path.name=='2019-Oct.csv' and all((path.parent/name).is_file() for name in COSMETICS_MONTHS):
        return path.parent
    return path

def source_files(path):
    path=Path(path)
    if path.is_dir():
        files=[path/name for name in COSMETICS_MONTHS]
        if not all(f.is_file() for f in files):raise ValueError('All five Cosmetics months are required for directory input')
        return files
    return [path]

def source_digest(path):
    files=source_files(path)
    h=hashlib.sha256()
    for file in files:
        if len(files)>1:

            h.update(file.name.encode('ascii')+b'\0')
            part=hashlib.sha256()
        else:part=h
        with file.open('rb') as fh:
            for block in iter(lambda:fh.read(4*1024*1024),b''):part.update(block)
        if len(files)>1:h.update(part.digest())
    return h.hexdigest()

REQUIRED={
    'retail':{'InvoiceNo','InvoiceDate','Quantity','UnitPrice','CustomerID'},
    'credit':{'Time','Amount','Class',*('V'+str(i) for i in range(1,29))},
    'cosmetics':{'event_time','event_type','user_id','user_session','price'},
}
SOURCE_URLS={
    'retail':'https://www.kaggle.com/datasets/carrie1/ecommerce-data',
    'credit':'https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud',
    'cosmetics':'https://www.kaggle.com/datasets/mkechinov/ecommerce-events-history-in-cosmetics-shop',
}

def header_ok(path,kind):


    with Path(path).open('r',encoding='utf-8-sig',errors='replace',newline='') as fh:
        return REQUIRED[kind].issubset(set(next(csv.reader(fh))))

def dataset_state(kind):
    path=TARGETS[kind]
    if not path.is_file() or path.stat().st_size==0:
        return {'present':False,'path':str(path),'size':0,'valid_header':False}
    try:good=header_ok(path,kind)
    except (UnicodeError,OSError,StopIteration,csv.Error):good=False
    return {'present':True,'path':str(path),'size':path.stat().st_size,'valid_header':good}

def _copy_stream(src,target,limit_bytes=None):
    total=0
    with Path(target).open('wb') as dest:
        while True:
            block=src.read(1024*1024)
            if not block:break
            total+=len(block)
            if limit_bytes is not None and total>limit_bytes:
                raise ValueError('File larger than expected size limit')
            dest.write(block)
    if not total:raise ValueError('CSV is empty')

def import_file(source,kind,*,month=None):
    """Copy a CSV, or safely stream a matching CSV member out of a Kaggle ZIP.

    Existing validated data is untouched until the temporary CSV passes checks.
    """
    if kind not in TARGETS:raise ValueError('Unknown dataset kind')
    source=Path(source)
    if not source.is_file():raise FileNotFoundError(str(source))
    if source.suffix.lower() not in ('.csv','.zip'):
        raise ValueError('Chỉ nhận file CSV hoặc ZIP tải từ Kaggle')
    target=TARGETS[kind]
    if month is not None:
        if kind!='cosmetics' or month not in COSMETICS_MONTHS:raise ValueError('Unknown Cosmetics month')
        target=target.parent/month
    target.parent.mkdir(parents=True,exist_ok=True)


    with tempfile.NamedTemporaryFile(dir=target.parent,prefix=target.name+'.',suffix='.importing',delete=False) as handle:
        tmp=Path(handle.name)
    try:
        if source.suffix.lower()=='.csv':
            with source.open('rb') as stream:_copy_stream(stream,tmp)
        else:
            with zipfile.ZipFile(source) as archive:
                matches=[info for info in archive.infolist()
                         if not info.is_dir() and Path(info.filename).name.lower()==target.name.lower()]
                if len(matches)!=1:raise ValueError('ZIP phải chứa đúng một file '+target.name)
                info=matches[0]
                if info.file_size<=0:raise ValueError('CSV trong ZIP bị rỗng')

                if info.file_size>5*1024**3:raise ValueError('CSV lớn hơn giới hạn 5 GB của trình nhập')
                with archive.open(info) as stream:_copy_stream(stream,tmp,info.file_size)
        if not header_ok(tmp,kind):raise ValueError('Tên cột không phù hợp: '+', '.join(sorted(REQUIRED[kind])))
        os.replace(tmp,target)
        return {'present':True,'path':str(target),'size':target.stat().st_size,'valid_header':True}
    finally:
        if tmp.exists():tmp.unlink()


LOCAL_ARCHIVES={'retail':'Online Retail.zip','credit':'Credit Card Fraud Detection.zip','cosmetics':'Cosmetics Shops.zip'}

def import_local_archives(folder=None):
    """Import missing CSVs from the user's original ZIPs, without overwriting valid files."""
    base=Path(folder) if folder is not None else ROOT/'data'/'incoming'
    results={}
    for kind,name in LOCAL_ARCHIVES.items():
        archive=base/name
        if not archive.is_file():continue
        for month in (COSMETICS_MONTHS if kind=='cosmetics' else (None,)):
            target=TARGETS[kind] if month is None else TARGETS[kind].parent/month
            key=month or kind
            try:
                if target.is_file() and target.stat().st_size and header_ok(target,kind):
                    results[key]='EXISTING_VALID_HEADER';continue
                import_file(archive,kind,month=month)
                results[key]='IMPORTED'
            except (OSError,ValueError,zipfile.BadZipFile,StopIteration,csv.Error) as exc:
                results[key]=f'ERROR: {type(exc).__name__}: {exc}'
    return results
