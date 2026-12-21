import json
from unittest import TestCase
from unittest.mock import Mock, patch

import psycopg

from main import handle_event


class Notifications(TestCase):
    def test_duplicates_and_ack(self):
        channel, delivery, props = Mock(), Mock(delivery_tag=42), Mock(headers={})
        for number, name in [(1, "PaymentCompleted"), (1, "PaymentCompleted"), (2, "OrderCancelled")]:
            body = json.dumps({"data": {"order_id": number}, "event_type": name})
            handle_event(channel, delivery, props, body)
        self.assertEqual(channel.basic_ack.call_count, 3)
        with psycopg.connect() as conn:
            rows = conn.execute("SELECT order_id, event_type FROM notifications ORDER BY order_id")
            self.assertEqual(rows.fetchall(), [(1, "PaymentCompleted"), (2, "OrderCancelled")])
        with patch("psycopg.connect", side_effect=psycopg.OperationalError):
            with self.assertRaises(psycopg.OperationalError):
                handle_event(channel, delivery, props, body)
        self.assertEqual(channel.basic_ack.call_count, 3)
