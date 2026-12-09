"""
FastAPI app with nth-level nested API calls, fully traced to Jaeger.

Every "service" call is a real HTTP request back to this app (via httpx), so each hop
creates a client span + server span and the trace context is propagated automatically.

Run:
    python -m uvicorn trace:app --port 8000
Jaeger UI: http://localhost:16686  (service name: Fastapi-users)
"""
import asyncio
import os
import random

import httpx
from fastapi import FastAPI, HTTPException, Query
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Status, StatusCode

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8000")
OTLP_ENDPOINT = os.getenv("OTLP_ENDPOINT", "http://localhost:4317")
SERVICE = os.getenv("SERVICE_NAME", "Fastapi-users")

# ---- 1. Tracing setup ------------------------------------------------------------------
tracer_provider = TracerProvider(resource=Resource.create({SERVICE_NAME: SERVICE}))
trace.set_tracer_provider(tracer_provider)
tracer_provider.add_span_processor(
    BatchSpanProcessor(OTLPSpanExporter(endpoint=OTLP_ENDPOINT, insecure=True))
)
tracer = trace.get_tracer("trace_app")

# ---- 2. App + instrumentation ----------------------------------------------------------
app = FastAPI(title="FastAPI")
FastAPIInstrumentor.instrument_app(app)
HTTPXClientInstrumentor().instrument()  # injects traceparent header on every outgoing call


# ---- Helpers ---------------------------------------------------------------------------
async def call(path: str, **params) -> dict:
    """Nested HTTP call to this same app; trace context propagates via traceparent."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30) as client:
        resp = await client.get(path, params=params)
        if resp.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"downstream {path} failed: {resp.status_code}")
        return resp.json()


async def work(name: str, min_ms: int = 10, max_ms: int = 60, **attrs):
    """Simulate work (DB query, cache lookup, ...) inside its own span."""
    with tracer.start_as_current_span(name) as span:
        for k, v in attrs.items():
            span.set_attribute(k, v)
        await asyncio.sleep(random.randint(min_ms, max_ms) / 1000)


@app.get("/")
async def read_root():
    return {"Hello": "World"}


# ---- 3. Nth-level linear chain: /chain/5 -> /chain/4 -> ... -> /chain/0 ----------------
@app.get("/chain/{depth}")
async def chain(depth: int):
    if depth < 0 or depth > 20:
        raise HTTPException(400, "depth must be 0..20")
    await work(f"chain.work.level-{depth}", level=depth)
    if depth == 0:
        return {"level": 0, "path": [0]}
    child = await call(f"/chain/{depth - 1}")
    return {"level": depth, "path": [depth] + child["path"]}


# ---- 4. Fan-out tree: each level calls `width` children in parallel --------------------
@app.get("/fanout/{depth}")
async def fanout(depth: int, width: int = Query(2, ge=1, le=3)):
    if depth < 0 or depth > 5:
        raise HTTPException(400, "depth must be 0..5")
    await work(f"fanout.work.level-{depth}", level=depth, width=width)
    if depth == 0:
        return {"level": 0, "nodes": 1}
    children = await asyncio.gather(*[call(f"/fanout/{depth - 1}", width=width) for _ in range(width)])
    return {"level": depth, "nodes": 1 + sum(c["nodes"] for c in children)}


# ---- 5. Realistic order flow with nested service calls ---------------------------------
@app.get("/order/{order_id}")
async def order(order_id: int, fail_payment: bool = False):
    with tracer.start_as_current_span("order.process") as span:
        span.set_attribute("order.id", order_id)
        user = await call(f"/users/{order_id % 100}")
        stock, _ = await asyncio.gather(
            call("/inventory/check", item=f"sku-{order_id}"),
            work("order.load-pricing", 20, 80),
        )
        payment = await call("/payment/charge", amount=49.99, fail=fail_payment)
        notification = await call("/notify", user_id=user["id"], order_id=order_id)
        return {"order_id": order_id, "user": user, "stock": stock, "payment": payment, "notification": notification}


@app.get("/users/{user_id}")
async def get_user(user_id: int):
    await work("db.users.select", table="users", user_id=user_id)
    profile = await call(f"/users/{user_id}/profile")
    return {"id": user_id, "profile": profile}


@app.get("/users/{user_id}/profile")
async def get_profile(user_id: int):
    await work("cache.profile.lookup", 5, 20)
    await work("db.profiles.select", table="profiles")
    return {"tier": "gold" if user_id % 2 == 0 else "silver"}


@app.get("/inventory/check")
async def inventory_check(item: str):
    await work("db.inventory.select", item=item)
    warehouses = await asyncio.gather(*[call(f"/inventory/warehouse/{w}", item=item) for w in ("eu", "us", "apac")])
    return {"item": item, "available": sum(w["qty"] for w in warehouses), "warehouses": warehouses}


@app.get("/inventory/warehouse/{warehouse}")
async def warehouse(warehouse: str, item: str):
    await work("warehouse.query", 20, 90, warehouse=warehouse)
    return {"warehouse": warehouse, "qty": random.randint(0, 20)}


@app.get("/payment/charge")
async def payment_charge(amount: float, fail: bool = False):
    with tracer.start_as_current_span("payment.charge") as span:
        span.set_attribute("payment.amount", amount)
        risk = await call("/payment/fraud-check", amount=amount)
        if fail:
            err = HTTPException(402, "card declined")
            span.record_exception(err)
            span.set_status(Status(StatusCode.ERROR, "card declined"))
            raise err
        await work("payment.gateway.authorize", 50, 150)
        return {"status": "charged", "amount": amount, "risk": risk}


@app.get("/payment/fraud-check")
async def fraud_check(amount: float):
    await work("fraud.rules.evaluate", 10, 40)
    await work("fraud.ml-model.score", 30, 100)
    return {"score": round(random.random(), 2)}


@app.get("/notify")
async def notify(user_id: int, order_id: int):
    await asyncio.gather(work("notify.email.send", 20, 70), work("notify.sms.send", 20, 70))
    return {"channels": ["email", "sms"]}


# ---- 6. Error propagation: fails at the bottom, bubbles up through every level ---------
@app.get("/fail/{depth}")
async def fail(depth: int):
    if depth < 0 or depth > 20:
        raise HTTPException(400, "depth must be 0..20")
    await work(f"fail.work.level-{depth}", level=depth)
    if depth == 0:
        raise HTTPException(500, "boom at the bottom level")
    return await call(f"/fail/{depth - 1}")
