"""Run from the repository root with the GraphQL service dependencies."""
import sys
import unittest
from pathlib import Path
from uuid import uuid4

import httpx

sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "graphql_gateway"))
from main import schema


class GraphQL(unittest.IsolatedAsyncioTestCase):
    async def test_orders_with_uuid_and_numeric_ids(self):
        for uid in (str(uuid4()), 42):
            def respond(request):
                if request.url.path.endswith("/api/catalog/products/1"):
                    return httpx.Response(200, json={
                        "product": {"id": 1, "name": "Ёлочный шар", "price": 350.25}
                    })
                self.assertEqual(request.url.path, f"/orders/user/{uid}")
                return httpx.Response(200, json=[{
                    "id": 1, "user_id": uid, "items": [{"product_id": 1, "quantity": 2}]
                }])

            async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
                result = await schema.execute(
                    "query($uid: ID!){ orders(userId: $uid){ userId items{ product{ price } } } }",
                    variable_values={"uid": uid}, context_value={"client": client, "product_cache": {}},
                )
                self.assertIsNone(result.errors)
                self.assertEqual(result.data["orders"], [
                    {"userId": str(uid), "items": [{"product": {"price": 350.25}}]}
                ])


if __name__ == "__main__":
    unittest.main()
