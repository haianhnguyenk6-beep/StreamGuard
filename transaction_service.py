"""Seller/admin transaction search. Filters apply in SQL before pagination."""
from __future__ import annotations
from datetime import datetime,timezone,timedelta
import re


def list_transactions(db,scope,store_id=None,query='',status='',filter_store='',date_from='',date_to='',
                      alerts_only=False,alert_state='',limit=500,offset=0):
    if scope not in ('seller','admin'):raise ValueError('Invalid access scope')
    terms=[];args=[]
    if scope=='seller':
        if store_id is None:raise ValueError('Seller store ID required')
        terms.append('t.store_id=?');args.append(store_id)
    if alerts_only:terms.append('a.id IS NOT NULL')
    if alert_state in ('new','resolved'):
        terms.append('a.state=?');args.append(alert_state)
    if query:
        terms.append('(t.id LIKE ? OR t.order_id LIKE ?)')
        args.extend(['%'+query[:70]+'%']*2)
    if status in ('pending','normal','anomaly','unscored'):
        terms.append('t.status=?');args.append(status)
    if scope=='admin' and filter_store:
        raw=str(filter_store)

        if raw.isdecimal() and len(raw)<=19 and int(raw)<=2**63-1:
            terms.append('t.store_id=?');args.append(int(raw))
        else:terms.append('0=1')
    for value,operator in ((date_from,'>='),(date_to,'<=')):
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value or ''):continue
        try:

            midnight=datetime.strptime(value,'%Y-%m-%d').replace(tzinfo=timezone(timedelta(hours=7)))
            unix=int(midnight.timestamp())*1_000_000_000
        except (ValueError,OverflowError):continue
        if operator=='<=':unix+=86_400_000_000_000-1


        unix=max(-(2**63),min(2**63-1,unix))
        terms.append(f't.occurred_ns {operator} ?');args.append(unix)
    where='WHERE '+' AND '.join(terms) if terms else ''
    order_by="CASE WHEN a.state='new' THEN 0 ELSE 1 END, t.occurred_ns DESC, t.id DESC" if alerts_only else 't.occurred_ns DESC, t.id DESC'
    return db.execute('''SELECT t.*,u.name customer_name,s.name seller_name,a.state alert_state,a.id alert_id
        FROM transactions t JOIN users u ON u.id=t.customer_id JOIN stores s ON s.id=t.store_id
        LEFT JOIN alerts a ON a.transaction_id=t.id '''+where+
        ' ORDER BY '+order_by+' LIMIT ? OFFSET ?',(*args,max(1,min(int(limit),500)),max(0,int(offset)))).fetchall()
