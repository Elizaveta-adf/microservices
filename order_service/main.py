import threading
from contextlib import asynccontextmanager
from decimal import Decimal

from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.security import HTTPBearer
from pydantic import BaseModel, Field

from event_store import next_order_id
from recovery import restore_history
from kafka_producer import publish_pending_events
from order_commands import create_order, pay_order, cancel_order
from order_projection import get_order_projection, get_all_projections
from order_consumer import consume_order_events
from rabbitmq_bridge import consume_bridge_events
from payment_consumer import consume_payment_results

from prometheus_client import Counter
from uuid import UUID
from pydantic import PositiveInt

ORDERS_CREATED = Counter(
    "orders_created_total",
    "Total created orders"
)

ORDERS_AMOUNT = Counter(
    "orders_amount_total",
    "Total amount of created orders"
)

ORDERS_CANCELLED = Counter(
    "orders_cancelled_total",
    "Total cancelled orders"
)

class OrderItem(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(gt=0)


class CreateOrder(BaseModel):
    user_id: PositiveInt | UUID
    items: list[OrderItem] = Field(min_length=1)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


@asynccontextmanager
async def lifespan(app: FastAPI):
    restore_history()
    threading.Thread(target=publish_pending_events, daemon=True).start()

    consumer_thread = threading.Thread(
        target=consume_order_events,
        daemon=True
    )
    consumer_thread.start()

    bridge_thread = threading.Thread(
        target=consume_bridge_events,
        daemon=True
    )
    bridge_thread.start()

    payment_thread = threading.Thread(
        target=consume_payment_results,
        args=(ORDERS_CANCELLED.inc,),
        daemon=True
    )
    payment_thread.start()

    yield


# The gateway verifies JWTs. GraphQL and monitoring also call this service internally.
bearer_scheme = HTTPBearer(auto_error=False)
app = FastAPI(
    title="Order Service — CQRS + Event Sourcing",
    lifespan=lifespan,
    dependencies=[Depends(bearer_scheme)],
    docs_url="/orders/docs",
    openapi_url="/orders/openapi.json"
)


@app.post("/orders", status_code=201)
def create_order_endpoint(
    order_data: CreateOrder,
    x_user_role: str = Header(default="", alias="X-User-Role", include_in_schema=False)
):
    # Создавать заказ могут user и admin
    if x_user_role not in ("user", "admin"):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: authentication required"
        )

    order_id = next_order_id()

    try:
        event = create_order(
            order_id=order_id,
            user_id=order_data.model_dump(mode="json")["user_id"],
            items=[item.model_dump() for item in order_data.items],
            amount=float(order_data.amount)
        )
        ORDERS_CREATED.inc()
        ORDERS_AMOUNT.inc(float(order_data.amount))
        return {
            "order_id": order_id,
            "event": event
        }
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))



@app.post("/orders/{order_id}/pay")
def pay_order_endpoint(order_id: int):
    try:
        event = pay_order(order_id)
        return {"event": event}
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))


@app.post("/orders/{order_id}/cancel")
def cancel_order_endpoint(order_id: int):
    try:
        event = cancel_order(order_id)
        ORDERS_CANCELLED.inc()
        return {"event": event}
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))


@app.get("/orders")
def get_orders():
    return get_all_projections()


@app.get("/orders/user/{user_id}")
def get_user_orders(user_id: PositiveInt | UUID):
    return get_all_projections(user_id)


@app.get("/orders/{order_id}")
def get_order(order_id: int):
    order = get_order_projection(order_id)

    if order is None:
        raise HTTPException(
            status_code=404,
            detail="Order not found in read model"
        )

    return order


# ЛР8. Структурированное логирование
from json_logger import setup_http_logs

setup_http_logs(app, "orders")

from tracing import setup_tracing
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

tracer = setup_tracing("orders")
FastAPIInstrumentor.instrument_app(app)

from metrics import setup_metrics

setup_metrics(app, "orders")
