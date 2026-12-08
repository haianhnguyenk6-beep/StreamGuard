"""Transaction analysis occurs after persistence; seller alerts never cancel orders."""
import json
import os
import time
from storage import session
from ml_engine import predict

THRESHOLD=max(2,int(os.getenv('VELOCITY_THRESHOLD','5')))
WINDOW=max(1,int(os.getenv('VELOCITY_WINDOW_SECONDS','60')))

HIGH_QUANTITY_THRESHOLD=max(2,int(os.getenv('HIGH_QUANTITY_THRESHOLD','100')))


def process_transaction(txid, *, processing_via='inline'):
    if processing_via not in ('inline','kafka'):
        raise ValueError('Unknown transaction processing path')
    with session() as db:
        tx=db.execute('SELECT * FROM transactions WHERE id=?',(txid,)).fetchone()
        if tx is None:return {'ok':False,'reason':'unknown'}
        if tx['status']!='pending':return {'ok':True,'duplicate':True,'status':tx['status'],
                                          'analysis_via':tx['analysis_via']}
        values=dict(tx)
    try:
        ml=predict(values)
    except Exception as e:

        ml={'status':'unscored','score':None,'model_source':'model_error:'+type(e).__name__}
    frequent=values['frequency']>=THRESHOLD
    unusually_large=values['quantity']>=HIGH_QUANTITY_THRESHOLD
    status='anomaly' if frequent or unusually_large or ml['status']=='anomaly' else ml['status']
    reasons=[]
    if frequent:reasons.append("velocity")
    if unusually_large:reasons.append("high_quantity_rule")
    if ml['status']=='anomaly':reasons.append("iforest")
    if status=='unscored':reasons.append("untrained")
    now=time.time_ns()
    with session() as db:
        row=db.execute('''UPDATE transactions SET status=?,anomaly_score=?,model_source=?,reason=?,
                            analyzed_ns=?,analysis_via=? WHERE id=? AND status='pending' ''',
                       (status,ml['score'],ml['model_source'],'; '.join(reasons),now,processing_via,txid))
        if row.rowcount==0:return {'ok':True,'duplicate':True}
        if status=='anomaly':
            insert=db.execute('INSERT OR IGNORE INTO alerts(transaction_id,store_id,created_ns) VALUES(?,?,?)',
                       (txid,values['store_id'],now))
            if insert.rowcount:
                db.execute('INSERT INTO alert_history(alert_id,actor_id,event,notes,created_ns) VALUES(?,?,?,?,?)',
                           (insert.lastrowid,None,'created','',now))
    if status=='normal':
        try:
            from adaptive_online import maybe_retrain
            maybe_retrain()
        except Exception:

            pass
    return {'ok':True,'status':status,'source':ml['model_source'],'velocity':frequent,
            'analysis_via':processing_via}


def pending_inline_ids(db, limit=25):
    """Recover pending analysis even after Kafka already acknowledged delivery."""
    return [r[0] for r in db.execute(
        """SELECT o.transaction_id FROM outbox o JOIN transactions t ON t.id=o.transaction_id
           WHERE t.status='pending' ORDER BY t.occurred_ns,t.id LIMIT ?""", (limit,))]
