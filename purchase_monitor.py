"""Monitor unfulfilled purchase requests separately from genuine transactions.

An over-stock request is an observable event, NOT an order, successful payment,
model prediction, or proof of fraud. Only the seller may resolve it.
"""
import time

SOURCE_TYPES = frozenset(('cart_add', 'cart_update', 'checkout'))


def record_overstock_request(db, customer_id, product, requested, source, *, checkout_key=None):
    """Persist an over-stock attempt within the caller's SQLite transaction.

    Returns True if a new monitoring event was inserted. Callers MUST NOT
    deduct inventory or create a real order when this function is needed.
    """
    if source not in SOURCE_TYPES:
        raise ValueError('Invalid source')
    available = int(product['stock'])
    requested = int(requested)
    if requested <= available or requested < 1 or requested > 1_000_000:
        return False
    if checkout_key is not None and source != 'checkout':
        raise ValueError('Checkout key only valid for checkout attempts')
    key = f'{customer_id}:{checkout_key}:{product["id"]}' if checkout_key else None
    now = time.time_ns()


    if key is None:
        previous = db.execute('''SELECT 1 FROM purchase_attempts
            WHERE customer_id=? AND product_id=? AND requested_quantity=?
              AND available_stock=? AND source=? AND created_ns>=? LIMIT 1''',
            (customer_id, product['id'], requested, available, source,
             now - 10 * 1_000_000_000)).fetchone()
        if previous:
            return False
    result = db.execute('''INSERT OR IGNORE INTO purchase_attempts
        (customer_id,store_id,product_id,requested_quantity,available_stock,
         source,request_key,created_ns) VALUES(?,?,?,?,?,?,?,?)''',
        (customer_id,product['store_id'],product['id'],requested,available,
         source,key,now))
    return result.rowcount == 1


def list_overstock_requests(db, *, store_id=None, state='', limit=100, offset=0):
    """Return only the seller's shop events, or all events for Admin.

    Caller must enforce its own role before using the global view.
    """
    sql = '''SELECT a.*,p.name product_name,u.name customer_name,s.name seller_name
             FROM purchase_attempts a
             JOIN products p ON p.id=a.product_id
             JOIN users u ON u.id=a.customer_id
             JOIN stores s ON s.id=a.store_id'''
    clauses = []
    args = []
    if store_id is not None:
        clauses.append('a.store_id=?')
        args.append(int(store_id))
    if state in ('new', 'resolved'):
        clauses.append('a.state=?')
        args.append(state)
    if clauses:
        sql += ' WHERE ' + ' AND '.join(clauses)


    sql += " ORDER BY CASE WHEN a.state='new' THEN 0 ELSE 1 END,a.created_ns DESC,a.id DESC LIMIT ? OFFSET ?"
    args.extend((min(500,max(1,int(limit))),max(0,int(offset))))
    return db.execute(sql,args).fetchall()


def resolve_overstock_request(db, attempt_id, seller_id, store_id, notes=''):
    """Atomically mark a monitoring event handled by the owning seller only."""
    if len(notes) > 300:
        raise ValueError('Notes too long')
    updated = db.execute('''UPDATE purchase_attempts
        SET state='resolved',resolved_ns=?,resolved_by=?,notes=?
        WHERE id=? AND store_id=? AND state='new' ''',
        (time.time_ns(),seller_id,notes,attempt_id,store_id))
    return updated.rowcount == 1
