import json
import os
import time

import psycopg
from kafka import KafkaProducer
from opentelemetry import trace, propagate
from opentelemetry.trace import SpanKind
from psycopg.rows import dict_row

from event_store import as_event
from json_logger import log_event


KAFKA_SERVER = os.getenv("KAFKA_SERVER", "kafka:9092")
TOPIC = "orders-events"
tracer = trace.get_tracer(__name__)


def publish_one(conn, producer):
    # Hold the row lock until Kafka confirms delivery. After a crash the same
    # event may be delivered twice, always with the same id and version.
    with conn.transaction():
        row = conn.execute(
            """
            SELECT * FROM order_events AS e
            WHERE published_at IS NULL AND NOT EXISTS (
                SELECT FROM order_events AS prev
                WHERE prev.order_id = e.order_id AND prev.version < e.version
                  AND prev.published_at IS NULL
            )
            ORDER BY occurred_at, order_id, version
            LIMIT 1 FOR UPDATE SKIP LOCKED
            """
        ).fetchone()
        if row is None:
            return False
        event = as_event(row)
        with tracer.start_as_current_span(
            "Kafka publish " + event["eventType"],
            context=propagate.extract(row["trace_headers"]),
            kind=SpanKind.PRODUCER,
        ) as span:
            span.set_attribute("messaging.system", "kafka")
            span.set_attribute("messaging.destination.name", TOPIC)
            span.set_attribute("order.id", event["orderId"])
            carrier = {}
            propagate.inject(carrier)
            producer.send(
                TOPIC, event,
                key=str(event["orderId"]).encode(),
                headers=[(key, value.encode()) for key, value in carrier.items()],
            ).get(timeout=10)
            conn.execute(
                "UPDATE order_events SET published_at = now() WHERE event_id = %s",
                (row["event_id"],),
            )
            log_event("orders", "INFO", "Kafka event published",
                      event_type=event["eventType"], order_id=event["orderId"])
        return True


def publish_pending_events():
    while True:
        producer = None
        try:
            producer = KafkaProducer(
                bootstrap_servers=KAFKA_SERVER,
                value_serializer=lambda value: json.dumps(value).encode(),
                acks="all",
            )
            with psycopg.connect(autocommit=True, row_factory=dict_row) as conn:
                while True:
                    if not publish_one(conn, producer):
                        time.sleep(0.2)
        except Exception as error:
            log_event("orders", "ERROR", "Kafka outbox retry", error=str(error))
            time.sleep(2)
        finally:
            if producer is not None:
                producer.close(timeout=5)
