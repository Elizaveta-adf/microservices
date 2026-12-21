import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from event_store import read_stream
from order_aggregate import rehydrate


def refresh_order(conn, order_id):
    # Rebuild just this order. A duplicate or delayed Kafka message cannot
    # roll back a newer projection or skip an intervening status transition.
    events = read_stream(conn, order_id)
    if not events or events[0]["eventType"] != "OrderCreated":
        return
    order = rehydrate(events)
    conn.execute(
        """
        INSERT INTO orders (id, user_id, items, amount, status, version)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE SET status = excluded.status, version = excluded.version
        WHERE orders.version < excluded.version
        """,
        (order_id, str(order["user_id"]), Jsonb(order["items"]),
         order["amount"], order["status"], events[-1]["version"]),
    )


def apply_projection(event):
    with psycopg.connect(row_factory=dict_row) as conn:
        refresh_order(conn, event["orderId"])


def public_order(row):
    if row is None:
        return None
    # Legacy clients used integer user IDs, Auth issues UUIDs.
    if row["user_id"].isdigit():
        row["user_id"] = int(row["user_id"])
    row["amount"] = float(row["amount"])
    return row


def get_order_projection(order_id):
    with psycopg.connect(row_factory=dict_row) as conn:
        return public_order(conn.execute(
            "SELECT id, user_id, items, amount, status FROM orders WHERE id = %s",
            (order_id,),
        ).fetchone())


def get_all_projections(user_id=None):
    query = "SELECT id, user_id, items, amount, status FROM orders"
    params = ()
    if user_id is not None:
        query += " WHERE user_id = %s"
        params = (str(user_id),)
    with psycopg.connect(row_factory=dict_row) as conn:
        return [public_order(row) for row in conn.execute(query + " ORDER BY id", params)]
