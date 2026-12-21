import os
import time
from contextlib import asynccontextmanager

from decimal import Decimal

import psycopg
from psycopg.rows import dict_row
import requests
from fastapi import FastAPI, HTTPException, Query, Header, Depends
from fastapi.security import HTTPBearer
from pydantic import BaseModel, Field


INSTANCE_NAME = os.getenv("INSTANCE_NAME", "catalog")
PORT = int(os.getenv("PORT", "8000"))
CONSUL_URL = os.getenv("CONSUL_URL", "http://consul:8500")


class Product(BaseModel):
    name: str = Field(min_length=1, max_length=255, examples=["Ёлочный шар"])
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2, examples=[350.00])


# Регистрация сервиса в Consul
def register_in_consul():
    payload = {
        "Name": "catalog",
        "ID": INSTANCE_NAME,
        "Address": INSTANCE_NAME,
        "Port": PORT
    }

    for attempt in range(10):
        try:
            response = requests.put(
                f"{CONSUL_URL}/v1/agent/service/register",
                json=payload,
                timeout=3
            )
            response.raise_for_status()
            print(f"Registered {INSTANCE_NAME} in Consul")
            return
        except requests.RequestException as error:
            print(f"Consul is not ready: {error}")
            time.sleep(2)

    print("Could not register in Consul")


def deregister_from_consul():
    try:
        requests.put(
            f"{CONSUL_URL}/v1/agent/service/deregister/{INSTANCE_NAME}",
            timeout=3
        )
        print(f"Deregistered {INSTANCE_NAME} from Consul")
    except requests.RequestException as error:
        print(f"Could not deregister from Consul: {error}")


# Запуск и остановка сервиса
@asynccontextmanager
async def lifespan(app: FastAPI):
    with psycopg.connect() as conn:
        conn.execute("SELECT id, name, price FROM products LIMIT 0")
    register_in_consul()
    yield
    deregister_from_consul()


app = FastAPI(
    title="Catalog Service",
    description="REST API каталога товаров с пагинацией",
    version="1.0.0",
    docs_url="/docs",
    lifespan=lifespan
)

bearer_scheme = HTTPBearer(auto_error=False)


def require_admin(
    x_user_role: str = Header(default="", alias="X-User-Role"),
    token=Depends(bearer_scheme),
):
    if x_user_role != "admin":
        raise HTTPException(status_code=403, detail="Forbidden: admin only")


def product_json(row):
    if row is None:
        raise HTTPException(status_code=404, detail="Product not found")
    # Keep prices as JSON numbers for GraphQL, k6 and existing REST clients.
    return {**row, "price": float(row["price"])}


@app.get("/products", include_in_schema=False)
def get_products():
    with psycopg.connect(row_factory=dict_row) as conn:
        rows = conn.execute("SELECT id, name, price FROM products ORDER BY id")
        return {"instance_id": INSTANCE_NAME, "products": [product_json(p) for p in rows]}


@app.get("/api/catalog/products", tags=["Catalog"], summary="Список товаров с пагинацией",
         dependencies=[Depends(bearer_scheme)])
def get_products_paginated(page: int = Query(1, ge=1), size: int = Query(10, ge=1, le=100)):
    with psycopg.connect(row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        total = conn.execute("SELECT count(*) AS n FROM products").fetchone()["n"]
        rows = conn.execute(
            "SELECT id, name, price FROM products ORDER BY id LIMIT %s OFFSET %s",
            (size, min(total, (page - 1) * size)),
        )
        return {
            "instance_id": INSTANCE_NAME,
            "page": page,
            "size": size,
            "total": total,
            "products": [product_json(p) for p in rows],
        }


@app.get("/api/catalog/products/{product_id}", tags=["Catalog"], summary="Товар по ID",
         dependencies=[Depends(bearer_scheme)])
def get_product_by_id(product_id: int):
    with psycopg.connect(row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT id, name, price FROM products WHERE id = %s", (product_id,)
        ).fetchone()
    return {"instance_id": INSTANCE_NAME, "product": product_json(row)}


def change_product(query, params, key="product"):
    try:
        with psycopg.connect(row_factory=dict_row) as conn:
            row = conn.execute(query, params).fetchone()
            return {"instance_id": INSTANCE_NAME, key: product_json(row)}
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail="Product already exists")


@app.post("/products", tags=["Catalog"], summary="Создание товара",
          dependencies=[Depends(require_admin)])
def create_product(product: Product):
    return change_product(
        "INSERT INTO products (name, price) VALUES (%s, %s) RETURNING id, name, price",
        (product.name, product.price),
    )


@app.put("/products/{product_id}", tags=["Catalog"], summary="Изменение товара",
         dependencies=[Depends(require_admin)])
def update_product(product_id: int, product: Product):
    return change_product(
        "UPDATE products SET name = %s, price = %s WHERE id = %s RETURNING id, name, price",
        (product.name, product.price, product_id),
    )


@app.delete("/products/{product_id}", tags=["Catalog"], summary="Удаление товара",
            dependencies=[Depends(require_admin)])
def delete_product(product_id: int):
    return change_product(
        "DELETE FROM products WHERE id = %s RETURNING id, name, price",
        (product_id,), key="deleted",
    )


# ЛР8. Структурированное логирование
from json_logger import setup_http_logs

setup_http_logs(app, "catalog")

from tracing import setup_tracing
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

tracer = setup_tracing("catalog")
FastAPIInstrumentor.instrument_app(app)

from metrics import setup_metrics

setup_metrics(app, "catalog")
