from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from event_store import get_events, is_live_event, next_order_id, save_event
from kafka_producer import publish_one
from main import app
from order_commands import create_order, pay_order
from order_projection import apply_projection, get_order_projection, get_all_projections
from recovery import restore_history


class Orders(TestCase):
    def test_swagger_authorization_for_all_order_operations(self):
        paths = app.openapi()["paths"]
        for path, methods in paths.items():
            for method, operation in methods.items():
                with self.subTest(path=path, method=method):
                    self.assertIn({"HTTPBearer": []}, operation.get("security", []))
                    params = {p["name"].lower() for p in operation.get("parameters", [])}
                    self.assertNotIn("x-user-role", params)

    def test_import_restart_and_outbox_retry(self):
        items = [{"product_id": 1, "quantity": 1}]
        old = dict(orderId=2882, eventId=str(uuid4()), version=1, eventType="OrderCreated",
                   timestamp=datetime.now(timezone.utc).isoformat(),
                   payload=dict(user_id=7, items=items, amount=350.25))
        restore_history(lambda: [old, old])
        self.assertEqual(get_order_projection(2882)["user_id"], 7)
        self.assertFalse(is_live_event(old))
        uid = str(uuid4())
        number = next_order_id()
        self.assertGreater(number, old["orderId"])
        created = create_order(number, uid, items, 350.25)
        self.assertTrue(is_live_event(created))
        with self.assertRaises(ValueError):
            save_event(number, "OrderCreated", {}, 0)
        paid = pay_order(number)
        apply_projection(paid)
        apply_projection(created)
        restore_history(lambda: self.fail("unexpected re-import"))
        self.assertEqual(get_all_projections(uid), [dict(
            id=number, user_id=uid, items=items, amount=350.25, status="CONFIRMED"
        )])
        self.assertEqual(len(get_events(number)), 2)
        broker = Mock()
        broker.send.return_value.get.side_effect = [TimeoutError(), None, None]
        with psycopg.connect(autocommit=True, row_factory=dict_row) as conn:
            with self.assertRaises(TimeoutError):
                publish_one(conn, broker)
            self.assertTrue(publish_one(conn, broker))
            self.assertTrue(publish_one(conn, broker))
            self.assertFalse(publish_one(conn, broker))
        self.assertEqual([call.args[1] for call in broker.send.call_args_list],
                         [created, created, paid])
        with ThreadPoolExecutor(4) as pool:
            numbers = list(pool.map(lambda _: next_order_id(), range(16)))
        self.assertEqual(len(set(numbers)), 16)
        self.assertGreater(min(numbers), number)
