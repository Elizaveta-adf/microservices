"""One-time import of the retained pre-PostgreSQL order history."""

import json
import time

import psycopg
from kafka import KafkaConsumer, TopicPartition
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from kafka_producer import KAFKA_SERVER, TOPIC
from order_projection import refresh_order


def retained_events():
    consumer = KafkaConsumer(
        bootstrap_servers=KAFKA_SERVER, group_id=None, enable_auto_commit=False,
        auto_offset_reset="earliest", value_deserializer=json.loads,
    )
    try:
        # The default single-broker Compose setup creates the topic on first use.
        parts = [TopicPartition(TOPIC, p) for p in consumer.partitions_for_topic(TOPIC)]
        if not parts:
            if TOPIC in consumer.topics():
                raise RuntimeError("Cannot determine order topic partitions")
            return
        consumer.assign(parts)
        for part, offset in consumer.beginning_offsets(parts).items():
            consumer.seek(part, offset)
        end = consumer.end_offsets(parts)
        deadline = time.monotonic() + 30
        while any(consumer.position(p) < end[p] for p in parts):
            batch = consumer.poll(timeout_ms=1000)
            if batch:
                deadline = time.monotonic() + 30
            elif time.monotonic() > deadline:
                raise TimeoutError("Cannot finish order history import")
            for part, records in batch.items():
                for record in records:
                    if record.offset < end[part]:
                        yield record.value
    finally:
        consumer.close()


def restore_history(source=retained_events):
    with psycopg.connect(row_factory=dict_row) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(8031)")
        if conn.execute("SELECT 1 FROM order_events LIMIT 1").fetchone():
            return
        ids = set()
        with conn.cursor() as cur:
            def history():
                for event in source():
                    ids.add(event["orderId"])
                    yield (
                        event["orderId"], event["version"], event["eventId"],
                        event["eventType"], Jsonb(event["payload"]), event["timestamp"],
                    )

            # The old service could reuse a number on restart. Keep the first
            # event for each version, as the original read model did.
            cur.executemany(
                """
                INSERT INTO order_events
                    (order_id, version, event_id, event_type, payload, occurred_at,
                     imported, published_at)
                VALUES (%s, %s, %s, %s, %s, %s, true, now())
                ON CONFLICT DO NOTHING
                """, history(),
            )
        for order_id in ids:
            refresh_order(conn, order_id)
        if ids:
            conn.execute(
                "SELECT setval('order_id_seq', greatest(last_value, %s)) FROM order_id_seq",
                (max(ids),),
            )
