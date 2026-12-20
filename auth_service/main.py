import os
import time
from uuid import UUID
from typing import Literal

import jwt
import psycopg
from psycopg.rows import dict_row
import requests
from fastapi import FastAPI, HTTPException, Header
from pydantic import BaseModel, EmailStr
from passlib.context import CryptContext
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    with psycopg.connect() as conn:
        conn.execute("SELECT id, email, password_hash, role FROM users LIMIT 0")
    register_in_consul()
    yield
    deregister_from_consul()

app = FastAPI(
    title="Auth Service",
    description="REST API для регистрации и аутентификации пользователей",
    version="1.0.0",
    docs_url="/docs",
    root_path="/auth",
    lifespan=lifespan
)

# Настройки JWT
SECRET_KEY = os.environ["JWT_SECRET"]
ALGORITHM = "HS256"

# Настройки сервиса
SERVICE_NAME = "auth"
SERVICE_ID = os.getenv("INSTANCE_NAME", "auth")
SERVICE_PORT = int(os.getenv("PORT", "8000"))
CONSUL_URL = os.getenv("CONSUL_URL", "http://consul:8500")

# Хеширование паролей
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


class UserData(BaseModel):
    email: EmailStr
    password: str


class RegisterData(UserData):
    # A public registration cannot grant administrative privileges.
    role: Literal["user"] = "user"


def register_in_consul():
    payload = {
        "Name": SERVICE_NAME,
        "ID": SERVICE_ID,
        "Address": SERVICE_ID,
        "Port": SERVICE_PORT
    }

    for attempt in range(10):
        try:
            response = requests.put(
                f"{CONSUL_URL}/v1/agent/service/register",
                json=payload,
                timeout=3
            )
            response.raise_for_status()
            print(f"Registered {SERVICE_ID} in Consul")
            return
        except requests.RequestException as error:
            print(f"Consul is not ready: {error}")
            time.sleep(2)

    print("Could not register in Consul")


def deregister_from_consul():
    try:
        requests.put(
            f"{CONSUL_URL}/v1/agent/service/deregister/{SERVICE_ID}",
            timeout=3
        )
        print(f"Deregistered {SERVICE_ID} from Consul")
    except requests.RequestException as error:
        print(f"Could not deregister from Consul: {error}")


# Регистрация пользователя
@app.post(
    "/api/auth/register",
    tags=["Auth"],
    summary="Регистрация пользователя"
)
@app.post("/register", include_in_schema=False)
def register(user: RegisterData):
    password_hash = pwd_context.hash(user.password)
    with psycopg.connect(row_factory=dict_row) as conn:
        saved = conn.execute(
            """
            INSERT INTO users (email, password_hash, role)
            VALUES (%s, %s, 'user')
            ON CONFLICT (email) DO NOTHING
            RETURNING email, role
            """,
            (user.email, password_hash),
        ).fetchone()
    if saved is None:
        raise HTTPException(status_code=400, detail="User already exists")
    return {"message": "User registered successfully", **saved}


# Аутентификация и получение JWT
@app.post(
    "/api/auth/login",
    tags=["Auth"],
    summary="Аутентификация пользователя"
)
@app.post("/login", include_in_schema=False)
def login(user: UserData):
    with psycopg.connect(row_factory=dict_row) as conn:
        saved_user = conn.execute(
            "SELECT id, role, password_hash FROM users WHERE email = %s",
            (user.email,),
        ).fetchone()

    if not saved_user or not pwd_context.verify(user.password, saved_user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = jwt.encode(
        {
            "sub": str(saved_user["id"]),
            "role": saved_user["role"],
            "exp": int(time.time()) + 3600
        },
        SECRET_KEY,
        algorithm=ALGORITHM
    )

    return {
        "access_token": token,
        "token_type": "bearer"
    }


# Получение данных текущего пользователя
@app.get(
    "/me",
    tags=["Auth"],
    summary="Получение данных текущего пользователя"
)
def me(authorization: str = Header(None)):
    if authorization is None:
        raise HTTPException(
            status_code=401,
            detail="Authorization header is required"
        )

    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Invalid authorization header"
        )

    token = authorization.split(" ", 1)[1]

    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )

        user_id = UUID(str(payload.get("sub")))
    except (jwt.InvalidTokenError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token")

    with psycopg.connect(row_factory=dict_row) as conn:
        saved_user = conn.execute(
            "SELECT email, role FROM users WHERE id = %s", (user_id,)
        ).fetchone()
    if saved_user is None:
        raise HTTPException(status_code=401, detail="Invalid token")
    return saved_user


# ЛР8. Структурированное логирование
from json_logger import setup_http_logs

setup_http_logs(app, "auth")

from tracing import setup_tracing
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

tracer = setup_tracing("auth")
FastAPIInstrumentor.instrument_app(app)

from metrics import setup_metrics

setup_metrics(app, "auth")
