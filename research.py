"""Reproducible offline evaluations for the three separate public datasets.

IMPORTANT: Retail and cosmetics have NO validated fraud labels. Their model
metrics are anomaly rates/drift indicators, not fraud detection accuracy.
Cosmetics session-second grouping is an event proxy, not verified orders.
"""
from __future__ import annotations

from python_compat import require_supported_python
require_supported_python(scientific=True)
import argparse
import csv
import hashlib
import json
import math
import time
import os
from collections import defaultdict,deque
from pathlib import Path
import numpy as np

from ml_engine import FEATURES
from dataset_manager import source_path,source_files,source_digest

MAX_EVENTS=int(os.getenv("STREAMGUARD_RESEARCH_MAX_ROWS","200000"))
EXPECTED_MIN_RAW={'retail':500_000,'credit':280_000,'cosmetics':1_000_000}

MAX_FIT=2500
MAX_TEST=6000


def fingerprint(path):
    return source_digest(path)


def parse_time(text):
    import pandas as pd
    t=pd.to_datetime(text,errors='coerce',utc=True,dayfirst=False)
    return None if pd.isna(t) else t


def _rows_to_features(rows):
    """rows list {customer,time,qty,unit,amount}; only past customer history used."""
    rows.sort(key=lambda r:(r['time'],str(r['customer'])))
    clocks=defaultdict(deque);hist=defaultdict(lambda:[0.,0]);samples=[]
    for row in rows:
        now=row['time'];customer=row['customer']
        window=clocks[customer]
        while window and (now-window[0]).total_seconds()>60:window.popleft()
        freq=len(window)+1
        avg=hist[customer][0]/hist[customer][1] if hist[customer][1] else row['amount']
        samples.append([row['qty'],row['unit'],row['amount'],now.hour,freq,avg])
        window.append(now);hist[customer][0]+=row['amount'];hist[customer][1]+=1
    return np.asarray(samples,dtype=float).reshape(-1,6)


def retail_encoding(path):
    """Detect UTF-8 or Windows/Latin-1 retail exports before parsing chunks.

    Validate the entire UTF-8 stream so a late accented description cannot
    cause a half-read dataset. Latin-1 preserves every byte on fallback.
    """
    try:
        with Path(path).open('r', encoding='utf-8-sig') as fh:
            while fh.read(1024*1024):
                pass
        return 'utf-8-sig'
    except UnicodeDecodeError:
        return 'latin-1'


def _read_capped(files, columns, dtypes, limit, encoding):
    """Yield CSV chunks while enforcing the limit across every source file."""
    import pandas as pd
    remaining=limit
    for file in files:
        for frame in pd.read_csv(file,usecols=columns,dtype=dtypes,encoding=encoding,
                                 chunksize=200000,low_memory=False):
            if limit>0 and len(frame)>remaining:
                yield frame.iloc[:remaining],True
                return
            yield frame,False
            if limit>0:remaining-=len(frame)


def _group_features(frame, customer='customer'):
    """Vectorized chronological features equivalent to the historical deque."""
    import pandas as pd
    if frame.empty:return np.empty((0,6),dtype=float)
    frame=frame.sort_values(['time',customer],kind='stable').reset_index(drop=True)

    order=np.argsort(frame[customer].to_numpy(),kind='stable')
    f=frame.iloc[order]
    codes=pd.factorize(f[customer],sort=False)[0].astype(np.int64)
    seconds=f['time'].dt.as_unit('s').astype('int64').to_numpy()
    relative=seconds-seconds.min()
    stride=int(relative.max())+62
    if int(codes.max())*stride+int(relative.max())>np.iinfo(np.int64).max:
        raise ValueError('Timestamp range too large for velocity feature')
    keys=codes*stride+relative
    freq=np.arange(len(f))-np.searchsorted(keys,keys-60,side='left')+1

    starts=np.maximum.accumulate(np.where(np.r_[True,codes[1:]!=codes[:-1]],np.arange(len(f)),0))
    freq=np.minimum(freq,np.arange(len(f))-starts+1)
    g=f.groupby(customer,sort=False)['amount']
    prior_count=g.cumcount().to_numpy()
    amount=f['amount'].to_numpy(dtype=float)
    prior_sum=g.cumsum().to_numpy()-amount
    avg=np.divide(prior_sum,prior_count,out=amount.copy(),where=prior_count>0)
    qty=f['qty'].to_numpy(dtype=float)
    ordered=np.column_stack((qty,amount/qty,amount,f['time'].dt.hour.to_numpy(),freq,avg))
    result=np.empty_like(ordered);result[order]=ordered
    return result


def prepare_retail(path,limit=MAX_EVENTS):
    import pandas as pd
    parsed=skipped=0;truncated=False;parts=[]
    encoding=retail_encoding(path)
    columns=['InvoiceNo','InvoiceDate','Quantity','UnitPrice','CustomerID']
    for chunk,cut in _read_capped([path],columns,{'InvoiceNo':str,'CustomerID':str},limit,encoding):
        parsed+=len(chunk);truncated|=cut
        q=pd.to_numeric(chunk.Quantity,errors='coerce');price=pd.to_numeric(chunk.UnitPrice,errors='coerce')
        t=pd.to_datetime(chunk.InvoiceDate,format='mixed',errors='coerce',utc=True)
        valid=chunk.CustomerID.notna() & chunk.InvoiceNo.notna() & ~chunk.InvoiceNo.str.upper().str.startswith('C',na=False) & np.isfinite(q) & np.isfinite(price) & (q>0) & (price>0) & t.notna() & np.isfinite(q*price)
        skipped+=int((~valid).sum())
        part=pd.DataFrame({'invoice':chunk.InvoiceNo[valid],'customer':chunk.CustomerID[valid],'time':t[valid],'qty':q[valid].astype(float),'amount':(q*price)[valid].astype(float)})
        parts.append(part.groupby(['invoice','customer'],sort=False,as_index=False).agg(time=('time','first'),qty=('qty','sum'),amount=('amount','sum')))
    frame=pd.concat(parts,ignore_index=True) if parts else pd.DataFrame()
    if not frame.empty:frame=frame.groupby(['invoice','customer'],sort=False,as_index=False).agg(time=('time','first'),qty=('qty','sum'),amount=('amount','sum'))
    return _group_features(frame),None,{'raw_rows_read':parsed,'invalid_or_excluded_rows':skipped,
        'grouped_invoices':len(frame),'source_encoding':encoding,'source_currency':'GBP','truncated':truncated,
        'timestamp_resolution':'minute; 60-second velocity is approximate','label_semantics':'none (no verified fraud labels)'}


def prepare_cosmetics(path,limit=MAX_EVENTS):
    import pandas as pd
    parsed=purchase=skipped=0;truncated=False;parts=[];files=source_files(path)
    columns=['event_time','event_type','user_id','user_session','price']
    for chunk,cut in _read_capped(files,columns,{'user_id':str,'user_session':str},limit,'utf-8-sig'):
        parsed+=len(chunk);truncated|=cut
        chunk=chunk.loc[chunk.event_type=='purchase']
        purchase+=len(chunk)
        price=pd.to_numeric(chunk.price,errors='coerce')
        t=pd.to_datetime(chunk.event_time,format='mixed',errors='coerce',utc=True).dt.floor('s')
        valid=chunk.user_id.notna() & np.isfinite(price) & (price>0) & t.notna()
        skipped+=int((~valid).sum())
        part=pd.DataFrame({'customer':chunk.user_id[valid],'session':chunk.user_session[valid].fillna('unknown'),'time':t[valid],'qty':1.,'amount':price[valid].astype(float)})
        parts.append(part.groupby(['customer','session','time'],sort=False,as_index=False).agg(qty=('qty','sum'),amount=('amount','sum')))
    frame=pd.concat(parts,ignore_index=True) if parts else pd.DataFrame()
    if not frame.empty:frame=frame.groupby(['customer','session','time'],sort=False,as_index=False).agg(qty=('qty','sum'),amount=('amount','sum'))
    features=_group_features(frame)
    return features,None,{'raw_rows_read':parsed,'purchase_events':purchase,
      'source_scope':'FIVE_COSMETICS_MONTHS' if len(files)==5 else 'ONE_COSMETICS_MONTH_ONLY',
      'source_files':[f.name for f in files],
      'dataset_coverage':'Five supplied monthly CSVs; provenance unverified' if len(files)==5 else 'Only the supplied CSV; the Kaggle source describes 5 months, Oct 2019–Feb 2020',
      'estimated_purchase_groups':len(frame),'excluded_purchase_events':skipped,
      'velocity_proxy_hits':int(np.sum(features[:,4]>=5)) if len(features) else 0,'truncated':truncated,
      'source_currency':'dataset-specific','label_semantics':'none',
      'unit_of_analysis':'user/session/second clusters; NOT verified distinct orders',
      'velocity_interpretation':'5 purchase event-groups / 60 seconds; not 5 known orders'}


def prepare_credit(path,limit=MAX_EVENTS):
    import pandas as pd
    df=pd.read_csv(path,nrows=limit+1 if limit>0 else None)
    needed={'Class','Time','Amount'}|{'V'+str(i) for i in range(1,29)}
    if not needed.issubset(df.columns):raise ValueError('Credit Card missing: '+str(sorted(needed-set(df.columns))))
    truncated=limit>0 and len(df)>limit;df=(df.head(limit) if limit>0 else df).copy()
    cols=['Time','Amount']+['V'+str(i) for i in range(1,29)]
    for c in cols+['Class']:df[c]=pd.to_numeric(df[c],errors='coerce')
    valid=df.replace([np.inf,-np.inf],np.nan).dropna(subset=cols+['Class'])
    valid=valid[valid['Class'].isin([0,1]) & (valid['Time']>=0) & (valid['Amount']>=0)].sort_values('Time',kind='stable')
    return valid[cols].to_numpy(dtype=float),valid['Class'].astype(int).to_numpy(),{
      'raw_rows_read':len(df),'valid_rows':len(valid),'fraud_label_count':int((valid['Class']==1).sum()),
      'truncated':truncated,'label_semantics':'public Class=1 confirmed in dataset',
      'features':cols,'customer_id_available':False,
      'velocity_interpretation':'cannot evaluate per-customer 5/60 rule without customer identifiers'}


def psi(expected,actual,bins=10):
    a=np.asarray(expected,dtype=float);b=np.asarray(actual,dtype=float)
    if len(a)<10 or len(b)<10:return None
    edges=np.unique(np.quantile(a,np.linspace(0,1,bins+1)))
    if len(edges)==1:


        center=float(edges[0]);eps=max(abs(center),1.0)*1e-6
        edges=np.array([-np.inf,center-eps,center+eps,np.inf])
    elif len(edges)==2:
        edges=np.array([-np.inf,float(np.mean(edges)),np.inf])
    else:
        edges[0]=-np.inf;edges[-1]=np.inf
    p=np.histogram(a,edges)[0]/len(a);q=np.histogram(b,edges)[0]/len(b)
    p=np.maximum(p,1e-6);q=np.maximum(q,1e-6)
    return round(float(np.sum((p-q)*np.log(p/q))),6)


def evaluate(x,labels=None):
    from sklearn.preprocessing import StandardScaler
    from sklearn.ensemble import IsolationForest
    from sklearn.neighbors import LocalOutlierFactor
    from sklearn.svm import OneClassSVM
    from sklearn.metrics import precision_recall_fscore_support,confusion_matrix
    from scipy.stats import ks_2samp
    if len(x)<100:raise ValueError('Need >=100 transactions or grouped events')
    pivot=int(len(x)*0.7)
    fit=x[:pivot]
    if labels is not None:
        fit=fit[np.asarray(labels[:pivot])==0]
    if len(fit)<80:raise ValueError('Insufficient baseline rows')
    fit=fit[:MAX_FIT];test=x[pivot:pivot+MAX_TEST]
    truth=labels[pivot:pivot+len(test)] if labels is not None else None
    scaler=StandardScaler().fit(fit);a=scaler.transform(fit);b=scaler.transform(test)
    models={'Isolation Forest':IsolationForest(n_estimators=130,contamination=.03,random_state=42,n_jobs=1),
            'Local Outlier Factor':LocalOutlierFactor(n_neighbors=min(20,len(a)-1),contamination=.03,novelty=True,n_jobs=1),
            'One-Class SVM':OneClassSVM(nu=.03,kernel='rbf',gamma='scale')}
    comparisons=[]
    for name,model in models.items():
        start=time.perf_counter();model.fit(a);training=time.perf_counter()-start
        start=time.perf_counter();pred=(model.predict(b)==-1).astype(int);prediction=time.perf_counter()-start
        entry={'model':name,'fit_rows':len(a),'test_rows':len(b),'fit_ms':round(training*1000,2),
               'prediction_ms':round(prediction*1000,2),
               'prediction_rate_events_s':round(len(b)/max(prediction,1e-9),2),
               'flagged_rate':round(float(pred.mean()),5),
               'precision':None,'recall':None,'f1':None,'fpr':None}
        if truth is not None:
            prec,rec,f1,_=precision_recall_fscore_support(truth,pred,average='binary',zero_division=0)
            tn,fp,fn,tp=confusion_matrix(truth,pred,labels=[0,1]).ravel()


            valid_positive=bool(np.any(truth==1))
            entry.update(precision=round(float(prec),5) if valid_positive else None,
                         recall=round(float(rec),5) if valid_positive else None,
                         f1=round(float(f1),5) if valid_positive else None,
                         fpr=round(float(fp)/float(fp+tn),5) if fp+tn else None,tp=int(tp),fp=int(fp),tn=int(tn),fn=int(fn))
        comparisons.append(entry)

    drift_index=1 if x.shape[1]==30 else 2
    baseline=x[:pivot,drift_index]
    ref=baseline[:min(MAX_FIT,len(baseline))]
    windows=[]
    for i in range(0,len(test),1000):
        tchunk=test[i:i+1000]
        if len(tchunk)<50:continue
        value=psi(ref,tchunk[:,drift_index]);ks=float(ks_2samp(ref,tchunk[:,drift_index]).statistic)
        windows.append({'window':len(windows)+1,'start_row':pivot+i,'end_row':pivot+i+len(tchunk),
                        'psi':value,'ks_statistic':round(ks,5),'drift_flag':value is not None and value>=.2})
    policies=adaptive_policy_experiment(x,labels=labels)
    return {'total_rows':len(x),'training_rows':len(fit),'test_rows':len(test),
            'test_positive_count':int(sum(truth)) if truth is not None else None,
            'labeled':labels is not None,'models':comparisons,'drift_windows':windows,'adaptation_policies':policies,
            'methodology':'Chronological split; train baseline from earliest rows. Credit-card train baseline contains labeled normal only (semi-supervised); future windows NEVER used to fit before their predictions. Adaptive updates use past model-predicted normal points, not future labels; selection bias remains possible. Drift signals are amount-based PSI >= 0.2. Scores are not fraud probabilities.',
            'sampling':{'input_cap':MAX_EVENTS,'fit_cap':MAX_FIT,'test_cap':MAX_TEST}}


def adaptive_policy_experiment(x,labels=None):
    from sklearn.ensemble import IsolationForest
    from sklearn.preprocessing import StandardScaler
    from sklearn.metrics import f1_score

    pivot=int(len(x)*.7)
    initial_baseline=x[max(0,pivot-MAX_FIT):pivot].copy()
    if labels is not None:
        subset_labels=labels[max(0,pivot-MAX_FIT):pivot]
        initial_baseline=initial_baseline[subset_labels==0]
    test=x[pivot:pivot+MAX_TEST]
    if len(initial_baseline)<80 or len(test)<100:return []
    drift_col=1 if x.shape[1]==30 else 2
    result=[]
    for policy in ('Fixed','Periodic','Drift-triggered'):


        raw_baseline=initial_baseline.copy()
        scaler=StandardScaler().fit(raw_baseline)
        model=IsolationForest(n_estimators=90,contamination=.03,random_state=42,n_jobs=1).fit(scaler.transform(raw_baseline))
        points=[];ref=raw_baseline[:,drift_col].copy();updates=0;timings=[]
        for offset in range(0,len(test),1000):
            future=test[offset:offset+1000]
            if len(future)<50:continue
            begin=time.perf_counter()
            predictions=(model.predict(scaler.transform(future))==-1).astype(int)
            timings.append((time.perf_counter()-begin)*1000)
            point={'window':len(points)+1,'size':len(future),
                   'flagged_rate':round(float(predictions.mean()),5)}
            if labels is not None:
                y=labels[pivot+offset:pivot+offset+len(future)]


                point['positive_count']=int(np.count_nonzero(y==1))
                point['f1']=(round(float(f1_score(y,predictions,zero_division=0)),5)
                             if point['positive_count'] else None)
            points.append(point)
            drift=psi(ref,future[:,drift_col])
            refresh=(policy=='Periodic' and (len(points)%2==0)) or (policy=='Drift-triggered' and drift is not None and drift>=.2)
            if refresh:


                approved=future[predictions==0]
                if len(approved)>=20:
                    past=np.concatenate((raw_baseline,approved),axis=0)[-MAX_FIT:]
                    scaler=StandardScaler().fit(past)
                    model=IsolationForest(n_estimators=90,contamination=.03,random_state=42,n_jobs=1).fit(scaler.transform(past))
                    ref=past[:,drift_col].copy();raw_baseline=past;updates+=1
        available_f1=[v['f1'] for v in points if v.get('f1') is not None]
        result.append({'policy':policy,'update_count':updates,'mean_f1':round(float(np.mean(available_f1)),5) if available_f1 else None,
                      'mean_flagged_rate':round(float(np.mean([v['flagged_rate'] for v in points])),5) if points else None,
                      'predict_time_ms_total':round(float(sum(timings)),2),'windows':points})
    return result


def _write_csv(path,rows):
    if not rows:return
    keys=list(rows[0]);
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=keys,extrasaction='ignore');w.writeheader();w.writerows(rows)


def _svg(path,models):
    """Static chart from actual metrics only; missing values are not zeros."""
    from html import escape
    bars=[]
    for i,row in enumerate(models):
        val=row['f1'] if row['f1'] is not None else row['flagged_rate']
        color=['#6246ed','#12a37d','#f4a144'][i%3]
        bars.append(f'<text x="20" y="{55+i*62}" font-size="13" fill="#23314b">{escape(row["model"])}</text>'
                    f'<rect x="225" y="{37+i*62}" width="{max(0,min(1,val))*390:.1f}" height="24" rx="6" fill="{color}"/>'
                    f'<text x="{236+max(0,min(1,val))*390:.1f}" y="{54+i*62}" font-size="13" fill="#253451">{val:.3f}</text>')
    title='F1-score (labeled)' if models[0]['f1'] is not None else 'Fraction flagged (UNLABELED; not accuracy)'
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="700" height="270" viewBox="0 0 700 270"><rect width="700" height="270" fill="#ffffff"/><text x="20" y="20" font-size="16" font-weight="bold" fill="#23314b">{title}</text>'+''.join(bars)+'</svg>',encoding='utf-8')


def run_one(kind,source,out,limit=None):
    path=source_path(kind,source)
    if not (path.is_file() or (kind=='cosmetics' and path.is_dir())):raise FileNotFoundError(str(path))
    if limit is None:limit=MAX_EVENTS
    if kind=='retail':features,labels,quality=prepare_retail(path,limit=limit)
    elif kind=='credit':features,labels,quality=prepare_credit(path,limit=limit)
    elif kind=='cosmetics':features,labels,quality=prepare_cosmetics(path,limit=limit)
    else:raise ValueError('Invalid dataset kind')
    if len(features)<100:raise ValueError('At least 100 valid/grouped records needed')
    result=evaluate(features,labels)
    target=Path(out);target.mkdir(parents=True,exist_ok=True)
    evidence={'kind':kind,'data_file':str(path),'source_sha256':fingerprint(path),'raw_quality':quality,
              'research':result,'verified_fraud_labels':bool(kind=='credit'),
              'sampling_notice':('Input limited to first '+str(limit)+' raw rows; results are PARTIAL' if quality['truncated']
                                 else 'Entire supplied file was examined; source provenance has NOT been independently authenticated'),
              'source_provenance':'user_provided_unverified',
              'minimum_expected_rows':EXPECTED_MIN_RAW[kind]}
    (target/'evidence.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    _write_csv(target/'model_comparison.csv',result['models'])
    _write_csv(target/'drift_windows.csv',result['drift_windows'])
    _write_csv(target/'adaptation_policies.csv',[{k:v for k,v in row.items() if k!='windows'} for row in result['adaptation_policies']])
    _svg(target/'model_comparison.svg',result['models'])
    return evidence


def run_all(paths,output,limit=None):
    """Three independent experiments with honest evidence gates.

    research_complete means three local files were processed without truncation
    AND minimum plausible raw volumes. It is NOT proof of real Kaggle provenance,
    live Kafka, or full scientific reproducibility.
    """
    folder=Path(output);folder.mkdir(parents=True,exist_ok=True)
    if limit is None:limit=MAX_EVENTS
    if limit<0:raise ValueError('max rows cannot be negative')
    summary={'datasets':{},'research_complete':False,'all_available_inputs_processed':False,
             'source_provenance_verified':False,
             'kafka_live_verified':False,'configured_row_cap':limit}
    for kind in ('retail','credit','cosmetics'):
        path=paths.get(kind)
        if path:path=source_path(kind,path)
        if not path or not (Path(path).is_file() or (kind=='cosmetics' and Path(path).is_dir())):
            summary['datasets'][kind]={'status':'MISSING','file':str(path or '')};continue
        try:
            evidence=run_one(kind,path,folder/kind,limit=limit)
            quality=evidence['raw_quality']
            minrows=EXPECTED_MIN_RAW[kind]
            size_ok=quality['raw_rows_read']>=minrows
            truncated=quality['truncated']


            limited=kind=='cosmetics' and quality.get('source_scope')!='FIVE_COSMETICS_MONTHS'
            state=('PARTIAL' if truncated or not size_ok else
                   'SCOPE_LIMITED' if limited else 'PROCESSED')
            warnings=[]
            if truncated:warnings.append('Source truncated by row cap')
            if not size_ok:warnings.append(f'Raw rows {quality["raw_rows_read"]} below plausibility threshold {minrows}')
            if limited:
                warnings.append('One selected CSV covers only a single month of the five-month Cosmetics source')
            warnings.append('CSV origin is not independently authenticated as Kaggle source')
            summary['datasets'][kind]={'status':state,'file':str(path),
                'input_sha256':evidence['source_sha256'],
                'records':evidence['research']['total_rows'],
                'raw_rows':quality['raw_rows_read'],'labeled':evidence['research']['labeled'],
                'truncated':truncated,'source_provenance':'unverified',
                'warnings':warnings}
        except Exception as exc:
            summary['datasets'][kind]={'status':'ERROR','file':str(path),
                'error':f'{type(exc).__name__}: {exc}'}
    summary['all_available_inputs_processed']=all(v['status'] in ('PROCESSED','SCOPE_LIMITED')
                                                    for v in summary['datasets'].values())
    summary['research_complete']=all(v['status']=='PROCESSED' for v in summary['datasets'].values())
    (folder/'RUN_STATUS.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# StreamGuard – Trạng thái thực nghiệm','',
           '**Ba nguồn đã xử lý đủ số dòng tối thiểu (chưa xác minh nguồn):** '+str(summary['research_complete']),
           '**Đã xác thực nguồn Kaggle độc lập:** Không',
           '**Kafka end-to-end được kiểm chứng:** Không (quy trình này không chạy Kafka)','',
           '| Bộ dữ liệu | Trạng thái | Dòng CSV đọc | Bản ghi sau tiền xử lý | Ghi chú |',
           '|---|---|---:|---:|---|']
    for k,v in summary['datasets'].items():
        notes='; '.join(v.get('warnings',[])) if 'warnings' in v else v.get('error','Chưa tải file')
        lines.append(f'| {k} | {v["status"]} | {v.get("raw_rows","—")} | {v.get("records","—")} | {notes} |')
    lines+=['','**Cách chạy đủ nguồn:** `python research.py --full --out reports/research`',
            'Không dùng số liệu đánh giá từ file nhỏ/partial để kết luận trên toàn dataset.','',
            'Credit Card có nhãn Class; Online Retail và Cosmetics không có nhãn fraud chuẩn. Không báo cáo F1 cho hai bộ không nhãn.','',
            'Cosmetics tự chọn đủ 5 CSV tháng khi có; chỉ một tháng thì SCOPE_LIMITED. SHA-256 thư mục là hash tên và hash từng CSV theo thứ tự thời gian.',
            'Nhóm purchase theo user/session/giây ở Cosmetics chỉ là proxy, không phải đơn hàng xác thực.','',
            'Để nghiệm thu streaming, chạy Docker/Kafka và kiểm tra giao dịch thật độc lập.']
    (folder/'RUN_STATUS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return summary

def main():
    p=argparse.ArgumentParser(description='StreamGuard three-dataset evidence run')
    p.add_argument('--retail',default='data/kaggle/online_retail/data.csv')
    p.add_argument('--credit',default='data/kaggle/creditcard/creditcard.csv')
    p.add_argument('--cosmetics',default='data/kaggle/cosmetics/2019-Oct.csv')
    p.add_argument('--out',default='reports/research')
    p.add_argument('--full',action='store_true',help='Read entire supplied CSV files, no row cap')
    p.add_argument('--max-rows',type=int,default=None,help='Override the per-dataset raw row limit (0 = full)')
    a=p.parse_args()
    limit=0 if a.full else a.max_rows
    print(json.dumps(run_all({'retail':a.retail,'credit':a.credit,'cosmetics':a.cosmetics},a.out,limit=limit),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
