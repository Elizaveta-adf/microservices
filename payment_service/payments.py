from uuid import uuid4

import psycopg
from psycopg.rows import dict_row


def find_payment(order_id):
    with psycopg.connect(row_factory=dict_row) as conn:
        return conn.execute(
            "SELECT * FROM payments WHERE order_id = %s", (order_id,)
        ).fetchone()


def record_payment(order_id, amount):
    # The teaching scenario approves odd order numbers and declines even ones.
    approved = order_id % 2 == 1
    with psycopg.connect(row_factory=dict_row) as conn:
        payment = conn.execute(
            """
            INSERT INTO payments (order_id, amount, status, transaction_id, reason)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (order_id) DO NOTHING RETURNING *
            """,
            (order_id, amount, "SUCCESS" if approved else "FAILED",
             uuid4() if approved else None,
             None if approved else "Payment declined (test scenario)"),
        ).fetchone()
        if payment is not None:
            return payment, True
        # A redelivery after a broker failure must repeat the original result.
        return conn.execute(
            "SELECT * FROM payments WHERE order_id = %s", (order_id,)
        ).fetchone(), False
