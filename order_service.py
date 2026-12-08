"""Order state machine, seller-scoped transitions, and consistent inventory.

All mutations happen in the caller's SQLite transaction. An anomaly alert is
never a reason to invoke this state machine or to cancel an order automatically.
"""
from __future__ import annotations
import time

TRANSITIONS={
    'pending':frozenset(('confirmed','cancelled')),
    'confirmed':frozenset(('shipping','cancelled')),
    'shipping':frozenset(('completed',)),
    'completed':frozenset(),
    'cancelled':frozenset(),
}

class OrderNotFound(LookupError):pass
class InvalidOrderTransition(ValueError):pass


def change_status(db,order_id,store_id,new_status,now_ns=None):
    """Change a seller-owned order; release cancelled stock exactly once.

    `db` must be a connection inside `storage.session()`.
    """
    row=db.execute('SELECT status FROM orders WHERE id=? AND store_id=?',
                   (order_id,store_id)).fetchone()
    if row is None:raise OrderNotFound(order_id)
    original=row['status']
    if new_status not in TRANSITIONS.get(original,()):
        raise InvalidOrderTransition(f'{original} -> {new_status}')
    moment=time.time_ns() if now_ns is None else int(now_ns)
    updated=db.execute('''UPDATE orders SET status=?,
        completed_at_ns=CASE WHEN ?='completed' THEN ? ELSE completed_at_ns END
        WHERE id=? AND store_id=? AND status=?''',
        (new_status,new_status,moment,order_id,store_id,original))
    if updated.rowcount!=1:raise InvalidOrderTransition('Concurrent order update; please refresh')
    if new_status=='cancelled':
        for item in db.execute('SELECT product_id,quantity FROM order_items WHERE order_id=?',
                               (order_id,)).fetchall():
            db.execute('UPDATE products SET stock=stock+? WHERE id=?',
                       (item['quantity'],item['product_id']))
    return {'previous':original,'status':new_status,'completed_at_ns':moment if new_status=='completed' else None}
