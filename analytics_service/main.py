import json
import os
import threading
import time
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI
from kafka import KafkaConsumer
from tracing import setup_tracing
from opentelemetry import propagate
from opentelemetry.trace import SpanKind
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

tracer = setup_tracing("analytics")


KAFKA_SERVER = os.getenv("KAFKA_SERVER", "kafka:9092")
TOPIC = "orders-events"

STATUS = {
    "OrderCreated": "CREATED",
    "OrderPaid": "CONFIRMED",
    "OrderCancelled": "CANCELLED",
}


def process_event(conn, event):
    event_type = event["eventType"]
    if event_type not in STATUS:
        return
    amount = event["payload"]["amount"] if event_type == "OrderCreated" else None
    conn.execute(
        """
        INSERT INTO order_stats AS current (order_id, amount, status, version)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (order_id) DO UPDATE SET
            amount = coalesce(current.amount, excluded.amount),
            status = CASE WHEN excluded.version > current.version
                          THEN excluded.status ELSE current.status END,
            version = greatest(current.version, excluded.version)
        WHERE excluded.version > current.version
           OR (current.amount IS NULL AND excluded.amount IS NOT NULL)
        """,
        (event["orderId"], amount, STATUS[event_type], event["version"]),
    )


def consume_batch(conn, batch):
    with conn.transaction():
        for records in batch.values():
            for message in records:
                carrier = {key: value.decode("utf-8") for key, value in (message.headers or [])
                           if value is not None}
                event = message.value
                with tracer.start_as_current_span(
                    "Kafka consume " + event["eventType"],
                    context=propagate.extract(carrier),
                    kind=SpanKind.CONSUMER,
                ) as span:
                    span.set_attribute("messaging.system", "kafka")
                    span.set_attribute("order.id", event["orderId"])
                    process_event(conn, event)


def consume_events():
    while True:
        consumer = None
        try:
            consumer = KafkaConsumer(
                TOPIC,
                bootstrap_servers=KAFKA_SERVER,
                group_id="postgres-analytics",
                auto_offset_reset="earliest",
                enable_auto_commit=False,
                value_deserializer=json.loads,
            )
            with psycopg.connect(autocommit=True) as conn:
                while True:
                    batch = consumer.poll(timeout_ms=1000)
                    if batch:
                        consume_batch(conn, batch)
                        consumer.commit()
        except Exception as error:
            print(f"Analytics consumer error: {error}", flush=True)
            time.sleep(3)
        finally:
            if consumer is not None:
                consumer.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    thread = threading.Thread(
        target=consume_events,
        daemon=True
    )
    thread.start()
    yield


app = FastAPI(
    title="Analytics Service",
    lifespan=lifespan
)


@app.get("/analytics/summary")
def get_summary():
    with psycopg.connect() as conn:
        total, paid, average, created, confirmed, cancelled = conn.execute(
            """
            SELECT count(*),
                   coalesce(sum(amount) FILTER (WHERE status = 'CONFIRMED'), 0),
                   coalesce(avg(amount), 0),
                   count(*) FILTER (WHERE status = 'CREATED'),
                   count(*) FILTER (WHERE status = 'CONFIRMED'),
                   count(*) FILTER (WHERE status = 'CANCELLED')
            FROM order_stats WHERE amount IS NOT NULL
            """
        ).fetchone()
    return {
        "total_orders": total,
        "paid_amount": float(paid),
        "status_counts": {"CREATED": created, "CONFIRMED": confirmed, "CANCELLED": cancelled},
        "average_amount": float(average),
    }


FastAPIInstrumentor.instrument_app(app)
