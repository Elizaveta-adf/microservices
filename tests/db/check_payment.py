from concurrent.futures import ThreadPoolExecutor
import json
from unittest import TestCase
from unittest.mock import Mock

import grpc
import psycopg

from grpc_server import PaymentServicer
from main import process_order
from payment_pb2 import PaymentRequest
from payment_pb2_grpc import PaymentServiceStub, add_PaymentServiceServicer_to_server


class Payments(TestCase):
    def test_redelivery_and_grpc_lookup(self):
        channel, delivery, props = Mock(), Mock(), Mock(headers={})
        for number in (1, 1, 2):
            process_order(channel, delivery, props, json.dumps(
                {"data": {"order_id": number, "amount": 350.25}}
            ))
        messages = [json.loads(c.kwargs["body"]) for c in channel.basic_publish.call_args_list]
        self.assertEqual(messages[0], messages[1])
        self.assertEqual(messages[2]["event_type"], "PaymentFailed")
        with psycopg.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM payments").fetchone()[0], 2)
        server = grpc.server(ThreadPoolExecutor(2))
        add_PaymentServiceServicer_to_server(PaymentServicer(), server)
        port = server.add_insecure_port("127.0.0.1:0")
        server.start()
        try:
            with grpc.insecure_channel(f"127.0.0.1:{port}") as client:
                check = PaymentServiceStub(client).CheckPaymentStatus
                paid = check(PaymentRequest(order_id="1"), timeout=3)
                self.assertEqual(paid.transaction_id, messages[0]["data"]["transaction_id"])
                self.assertEqual(paid.status, "SUCCESS")
                self.assertEqual(check(PaymentRequest(order_id="2"), timeout=3).status, "FAILED")
                self.assertEqual(check(PaymentRequest(order_id="3"), timeout=3).status, "PROCESSING")
                with self.assertRaises(grpc.RpcError) as failure:
                    check(PaymentRequest(order_id="1", simulate_failure=True), timeout=3)
                self.assertEqual(failure.exception.code(), grpc.StatusCode.UNAVAILABLE)
        finally:
            server.stop(0).wait()
