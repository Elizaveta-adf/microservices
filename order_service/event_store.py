from datetime import datetime, timezone
from uuid import uuid4

import psycopg
from opentelemetry import propagate
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def next_order_id():
    with psycopg.connect() as conn:
        return conn.execute("SELECT nextval('order_id_seq')").fetchone()[0]


def as_event(row):
    return {
        "eventId": str(row["event_id"]),
        "orderId": row["order_id"],
        "eventType": row["event_type"],
        "payload": row["payload"],
        "timestamp": row["occurred_at"].isoformat(),
        "version": row["version"],
    }


def read_stream(conn, order_id):
    rows = conn.execute(
        "SELECT * FROM order_events WHERE order_id = %s ORDER BY version", (order_id,)
    )
    return [as_event(row) for row in rows]


def get_events(order_id):
    with psycopg.connect(row_factory=dict_row) as conn:
        return read_stream(conn, order_id)


def save_event(order_id, event_type, payload, expected_version):
    # The event itself is the durable outbox entry until Kafka acknowledges it.
    headers = {}
    propagate.inject(headers)
    with psycopg.connect(row_factory=dict_row) as conn:
        row = conn.execute(
            """
            INSERT INTO order_events
                (order_id, version, event_id, event_type, payload, occurred_at, trace_headers)
            SELECT %s, %s, %s, %s, %s, %s, %s
            WHERE (SELECT COALESCE(max(version), 0) FROM order_events WHERE order_id = %s) = %s
            ON CONFLICT (order_id, version) DO NOTHING
            RETURNING *
            """,
            (order_id, expected_version + 1, uuid4(), event_type, Jsonb(payload),
             datetime.now(timezone.utc), Jsonb(headers), order_id, expected_version),
        ).fetchone()
        if row is None:
            raise ValueError("Order version conflict")
        return as_event(row)


def is_live_event(event):
    # A replay of the lab topic must never initiate a second payment.
    with psycopg.connect() as conn:
        return conn.execute(
            "SELECT 1 FROM order_events WHERE event_id = %s AND NOT imported",
            (event["eventId"],),
        ).fetchone() is not None
