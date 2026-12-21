from unittest import TestCase

import psycopg

from main import get_summary, process_event


class Analytics(TestCase):
    def test_duplicates_and_reordered_events(self):
        self.assertEqual(get_summary()["total_orders"], 0)
        created = dict(orderId=1, version=1, eventType="OrderCreated", payload={"amount": 350.25})
        paid = dict(orderId=1, version=2, eventType="OrderPaid", payload={})
        cancelled = dict(orderId=2, version=2, eventType="OrderCancelled", payload={})
        with psycopg.connect() as conn:
            for event in [paid, created, paid, created, dict(created, orderId=2),
                          cancelled, cancelled]:
                process_event(conn, event)
        self.assertEqual(get_summary(), {
            "total_orders": 2, "paid_amount": 350.25, "average_amount": 350.25,
            "status_counts": {"CREATED": 0, "CONFIRMED": 1, "CANCELLED": 1},
        })
        with psycopg.connect() as conn:
            process_event(conn, dict(cancelled, orderId=1, version=3))
            process_event(conn, paid)
        self.assertEqual(get_summary()["paid_amount"], 0)
