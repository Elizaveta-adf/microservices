import json
import time
import base64
from decimal import Decimal
from uuid import uuid4
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import atexit

from opentelemetry import trace, propagate, context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter


BASE_URL = "http://localhost:8081"
token = None

provider = TracerProvider(
    resource=Resource.create({
        "service.name": "e2e-test"
    })
)

provider.add_span_processor(
    BatchSpanProcessor(
        OTLPSpanExporter(
            endpoint="http://localhost:4318/v1/traces"
        )
    )
)

trace.set_tracer_provider(provider)

tracer = trace.get_tracer("e2e-test")

span = tracer.start_span("Marketplace E2E scenario")

ctx_token = context.attach(
    trace.set_span_in_context(span)
)

print("Trace ID:", format(
    span.get_span_context().trace_id, "032x"
))


@atexit.register
def finish_trace():
    context.detach(ctx_token)
    span.end()
    provider.shutdown()


def request(method, path, data=None, expected=200):
    headers = {"Content-Type": "application/json"}
    propagate.inject(headers)

    if token:
        headers["Authorization"] = f"Bearer {token}"

    body = json.dumps(data).encode() if data is not None else None

    req = Request(
        BASE_URL + path,
        data=body,
        headers=headers,
        method=method
    )

    with urlopen(req, timeout=15) as response:
        assert response.status == expected
        return json.loads(response.read())


def check_graphiql_access():
    url = BASE_URL + "/graphql"
    html = {"Accept": "text/html"}
    for suffix in ("", "/", "?q=%7B__typename%7D&variables=%7B%7D"):
        with urlopen(Request(url + suffix, headers=html), timeout=15) as page:
            assert page.headers.get_content_type() == "text/html"
            assert b"graphiql" in page.read().lower()

    # Only the editor itself should load before the user enters a JWT.
    for req in (
        Request(url + "?query=%7B__typename%7D", headers=html),
        Request(url + "?q=test&query=%7B__typename%7D", headers=html),
        Request(url, data=b'{"query":"{__typename}"}',
                headers={**html, "Content-Type": "application/json"}),
    ):
        try:
            with urlopen(req, timeout=15):
                raise AssertionError(f"Anonymous GraphQL {req.get_method()} accepted")
        except HTTPError as error:
            if error.code != 401:
                raise


def wait_for_order(order_id):
    for attempt in range(32):
        try:
            order = request("GET", f"/orders/{order_id}")

            if order["status"] in ("CONFIRMED", "CANCELLED"):
                return order

        except HTTPError as error:
            if error.code != 404:
                raise

        time.sleep(min(4, attempt + 1))

    raise RuntimeError(f"Order {order_id} processing timeout")


# 1. Registration
user = {
    "email": f"market-{uuid4().hex[:12]}@example.com",
    "password": "Lab9Test123!"
}

request("POST", "/auth/register", user)
print("[PASS] 1. User registered")
print("Email:", user["email"])


# 2. Login and JWT
login = request("POST", "/auth/login", user)
token = login["access_token"]

payload = token.split(".")[1]
payload += "=" * (-len(payload) % 4)

user_id = json.loads(
    base64.urlsafe_b64decode(payload)
)["sub"]

assert request("GET", "/auth/me") == {"email": user["email"], "role": "user"}
print("[PASS] 2. JWT received, account verified")
print("User ID:", user_id)


# 3. Catalog
catalog = request("GET", "/catalog/products")

assert len(catalog["products"]) > 0

product = next(p for p in catalog["products"] if p["price"] > 0)

print("[PASS] 3. Catalog received")
print("Catalog instance:", catalog["instance_id"])
print("Product:", product["name"])
print("Price:", product["price"])


# Analytics before order creation
before = request("GET", "/analytics/summary")


# 4-6. Order creation and automatic payment
order_data = {
    "user_id": user_id,
    "items": [
        {
            "product_id": product["id"],
            "quantity": 1
        }
    ],
    "amount": product["price"]
}

# Run without competing order writers. The mock payment service accepts
# odd order numbers and declines even numbers, so exercise both paths.
orders = {}
for _ in range(2):
    created = request("POST", "/orders", order_data, expected=201)
    order_id = created["order_id"]
    assert order_id not in orders, "Order number reused"
    order = wait_for_order(order_id)
    assert order["id"] == order_id and str(order["user_id"]) == user_id
    assert order["items"] == order_data["items"] and order["amount"] == product["price"]
    expected = "CONFIRMED" if order_id % 2 else "CANCELLED"
    assert order["status"] == expected, order
    orders[order_id] = order
    print("Order", order_id, expected)

assert {o["status"] for o in orders.values()} == {"CONFIRMED", "CANCELLED"}
print("[PASS] 4. Two distinct orders belong to the authenticated user")
print("[PASS] 5. Payment approval and decline verified")

check_graphiql_access()
result = request("POST", "/graphql", {
    "query": """query Orders($uid: ID!) {
        orders(userId: $uid) { id userId items { quantity product { id name price } } }
    }""",
    "variables": {"uid": user_id},
})
assert not result.get("errors"), result
rows = result["data"]["orders"]
assert {row["id"] for row in rows} == set(orders)
for row in rows:
    assert row["userId"] == user_id
    assert row["items"] == [{"quantity": 1, "product": product}]
print("[PASS] 6. GraphiQL, JWT enforcement, orders and products verified")


# 7. Wait for the independent analytics consumer, without floating-point addition.
for _ in range(20):
    after = request("GET", "/analytics/summary")
    if (
        after["total_orders"] >= before["total_orders"] + 2
        and Decimal(str(after["paid_amount"]))
        >= Decimal(str(before["paid_amount"])) + Decimal(str(product["price"]))
        and all(after["status_counts"][s] > before["status_counts"][s]
                for s in ("CONFIRMED", "CANCELLED"))
    ):
        break
    time.sleep(1)
else:
    raise RuntimeError("Analytics was not updated")

print("[PASS] 7. Analytics updated")
print("Orders:", before["total_orders"],
      "->", after["total_orders"])
print("Paid amount:", before["paid_amount"],
      "->", after["paid_amount"])
print("Confirmed:", before["status_counts"]["CONFIRMED"],
      "->", after["status_counts"]["CONFIRMED"])

print()
print("E2E TEST PASSED: 7/7")
