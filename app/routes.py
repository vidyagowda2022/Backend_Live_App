"""All routes. Unbuilt ones return 501."""
import hashlib
import hmac
import json
import os
import random
import time
from decimal import Decimal
from typing import Literal

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app import support
from app.auth import check_password, hash_password, make_token, require
from app.tracking import events

router = APIRouter()


def todo():
    raise HTTPException(501, "Not built yet")


def own_rider(rider_id: int, user=Depends(require("rider"))):
    # a rider may only act as themselves
    if user["id"] != rider_id:
        raise HTTPException(403, "Not your account")
    return user


class Signup(BaseModel):
    name: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=6, max_length=100)
    role: Literal["customer", "restaurant", "rider"]  # nobody can sign up as admin


class Login(BaseModel):
    name: str
    password: str


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    order_id: int | None = None


class NewOrder(BaseModel):
    restaurant_id: int
    total: float = Field(gt=0)


class StatusChange(BaseModel):
    status: Literal["ACCEPTED", "READY", "PICKED_UP", "DELIVERED", "CANCELLED"]


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class Actors(BaseModel):
    riders: int = Field(ge=0, le=500)
    restaurants: int = Field(ge=0, le=500)
    customers: int = Field(ge=0, le=500)
    near: Location
    rider_capacity: int = Field(2, ge=1)


# who may move an order: (from, to) -> roles allowed
MOVES = {
    ("PLACED", "CANCELLED"): {"customer", "restaurant", "admin"},
    ("ACCEPTED", "CANCELLED"): {"customer", "restaurant", "admin"},
    ("ACCEPTED", "READY"): {"restaurant"},
    ("READY", "PICKED_UP"): {"rider"},
    ("PICKED_UP", "DELIVERED"): {"rider"},
}
# ACCEPTED is missing on purpose: only the payment webhook can set it


def order_json(order):
    return {"id": order["id"], "status": order["status"], "total": float(order["total"]),
            "restaurant_id": order["restaurant_id"], "rider_id": order["rider_id"]}


def check_owner(order, user):
    column = {"customer": "customer_id", "restaurant": "restaurant_id",
              "rider": "rider_id"}.get(user["role"])
    if column and order[column] != user["id"]:
        raise HTTPException(403, "Not your order")


@router.post("/orders", status_code=201)
async def create_order(body: NewOrder, request: Request, response: Response,
                       idempotency_key: str = Header(min_length=1),
                       user=Depends(require("customer"))):
    db = request.app.state.db
    role = await db.fetchval("SELECT role FROM users WHERE id = $1", body.restaurant_id)
    if role != "restaurant":
        raise HTTPException(404, "Restaurant not found")
    total = Decimal(str(body.total))
    # the UNIQUE rule in the database makes a repeated key insert nothing
    order = await db.fetchrow(
        "INSERT INTO orders (customer_id, restaurant_id, total, idempotency_key) "
        "VALUES ($1, $2, $3, $4) ON CONFLICT (customer_id, idempotency_key) "
        "DO NOTHING RETURNING *",
        user["id"], body.restaurant_id, total, idempotency_key)
    if not order:
        order = await db.fetchrow(
            "SELECT * FROM orders WHERE customer_id = $1 AND idempotency_key = $2",
            user["id"], idempotency_key)
        if order["restaurant_id"] != body.restaurant_id or order["total"] != round(total, 2):
            raise HTTPException(409, "Key already used for a different order")
        response.status_code = 200
    return order_json(order)


@router.post("/orders/{order_id}/status")
async def change_status(order_id: int, body: StatusChange, request: Request,
                        user=Depends(require("restaurant", "rider", "customer", "admin"))):
    async with request.app.state.db.acquire() as db, db.transaction():
        # FOR UPDATE locks the row, so two changes cannot happen at once
        order = await db.fetchrow("SELECT * FROM orders WHERE id = $1 FOR UPDATE", order_id)
        if not order:
            raise HTTPException(404, "Order not found")
        check_owner(order, user)
        allowed = MOVES.get((order["status"], body.status))
        if allowed is None:
            raise HTTPException(409, f"Cannot move from {order['status']} to {body.status}")
        if user["role"] not in allowed:
            raise HTTPException(403, "Your role cannot make this change")
        order = await db.fetchrow(
            "UPDATE orders SET status = $1 WHERE id = $2 RETURNING *", body.status, order_id)
        if body.status == "DELIVERED":
            await db.execute(
                "UPDATE users SET active_orders = active_orders - 1 "
                "WHERE id = $1 AND active_orders > 0", order["rider_id"])
    if body.status == "READY":
        # the dispatch worker (next step) will take it from this queue
        await request.app.state.redis.rpush("dispatch", order_id)
    return order_json(order)


@router.get("/orders/{order_id}")
async def get_order(order_id: int, request: Request,
                    user=Depends(require("customer", "restaurant", "rider", "admin"))):
    order = await request.app.state.db.fetchrow("SELECT * FROM orders WHERE id = $1", order_id)
    if not order:
        raise HTTPException(404, "Order not found")
    check_owner(order, user)
    return order_json(order)


@router.get("/orders/{order_id}/track")
async def track_order(order_id: int, request: Request,
                      user=Depends(require("customer", "restaurant", "rider", "admin"))):
    db, redis = request.app.state.db, request.app.state.redis
    order = await db.fetchrow("SELECT * FROM orders WHERE id = $1", order_id)
    if not order:
        raise HTTPException(404, "Order not found")
    check_owner(order, user)
    # SSE: the connection stays open and we keep writing "data: ..." messages into it
    return StreamingResponse(events(db, redis, order_id, request),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/riders/{rider_id}/location")
async def rider_location(rider_id: int, body: Location, request: Request,
                         user=Depends(own_rider)):
    redis = request.app.state.redis
    # overwrite the old position, and remember when we last heard from the rider
    async with redis.pipeline() as pipe:
        pipe.geoadd("riders", (body.lng, body.lat, rider_id))
        pipe.zadd("seen", {str(rider_id): time.time()})
        await pipe.execute()
    return {"ok": True}


@router.get("/riders/{rider_id}/offers")
async def list_offers(rider_id: int, request: Request, user=Depends(own_rider)):
    rows = await request.app.state.db.fetch(
        "SELECT id, order_id FROM offers WHERE rider_id = $1 "
        "AND status = 'PENDING' AND expires_at > now()", rider_id)
    return {"offers": [{"offer_id": r["id"], "order_id": r["order_id"]} for r in rows]}


@router.post("/riders/{rider_id}/offers/{offer_id}/accept")
async def accept_offer(rider_id: int, offer_id: int, request: Request, user=Depends(own_rider)):
    # one transaction: all three updates succeed, or none of them do
    async with request.app.state.db.acquire() as db, db.transaction():
        order_id = await db.fetchval(
            "UPDATE offers SET status = 'ACCEPTED' WHERE id = $1 AND rider_id = $2 "
            "AND status = 'PENDING' AND expires_at > now() RETURNING order_id",
            offer_id, rider_id)
        if not order_id:
            raise HTTPException(409, "Offer expired or not available")
        if not await db.fetchval(
                "UPDATE users SET active_orders = active_orders + 1 "
                "WHERE id = $1 AND active_orders < capacity RETURNING id", rider_id):
            raise HTTPException(409, "You are full")
        order = await db.fetchrow(
            "UPDATE orders SET rider_id = $1 WHERE id = $2 AND rider_id IS NULL "
            "AND status = 'READY' RETURNING *", rider_id, order_id)
        if not order:
            raise HTTPException(409, "Order already taken")
    return order_json(order)


def check_signature(header: str, raw: bytes):
    try:
        parts = dict(item.split("=", 1) for item in header.split(","))
        sent_at, signature = int(parts["t"]), parts["v1"]
    except (ValueError, KeyError):
        raise HTTPException(401, "Bad signature header")
    expected = hmac.new(os.environ["WEBHOOK_SECRET"].encode(),
                        f"{parts['t']}.".encode() + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), signature.encode()):
        raise HTTPException(401, "Invalid signature")
    if abs(time.time() - sent_at) > 300:
        raise HTTPException(401, "Signature too old")


@router.post("/payments/webhook")
async def payment_webhook(request: Request, x_signature: str = Header("")):
    raw = await request.body()  # sign-check the exact bytes received
    check_signature(x_signature, raw)
    try:
        event = json.loads(raw)
        event_id, kind = str(event["id"]), event["type"]
        order_id = int(event["data"]["order_id"])
        amount = Decimal(str(event["data"]["amount"]))
    except (ValueError, KeyError, TypeError, ArithmeticError):
        raise HTTPException(400, "Bad event")
    if kind != "payment.succeeded":
        return {"ignored": True}
    # one transaction: if anything fails, the event is not remembered
    async with request.app.state.db.acquire() as db, db.transaction():
        order = await db.fetchrow("SELECT * FROM orders WHERE id = $1 FOR UPDATE", order_id)
        if not order:
            raise HTTPException(404, "Order not found")
        new = await db.fetchval(
            "INSERT INTO payment_events (id, order_id) VALUES ($1, $2) "
            "ON CONFLICT DO NOTHING RETURNING id", event_id, order_id)
        if not new:
            raise HTTPException(409, "Event already processed")
        if amount != order["total"]:
            raise HTTPException(400, "Amount does not match")
        if order["status"] != "PLACED":
            raise HTTPException(409, "Order is not waiting for payment")
        await db.execute("UPDATE orders SET status = 'ACCEPTED' WHERE id = $1", order_id)
    return {"ok": True}


@router.post("/eval/actors")
async def eval_actors(body: Actors, request: Request):
    if os.environ.get("ENABLE_EVAL") != "true":
        raise HTTPException(404, "Not Found")
    result = {"riders": [], "restaurants": [], "customers": []}
    counts = {"rider": body.riders, "restaurant": body.restaurants,
              "customer": body.customers}
    async with request.app.state.db.acquire() as db, db.transaction():
        for role, count in counts.items():
            for _ in range(count):
                # place each actor within about 1 km of "near"
                lat = body.near.lat + random.uniform(-0.01, 0.01)
                lng = body.near.lng + random.uniform(-0.01, 0.01)
                user_id = await db.fetchval(
                    "INSERT INTO users (role, name, lat, lng, capacity) "
                    "VALUES ($1, $2, $3, $4, $5) RETURNING id",
                    role, f"eval-{role}", lat, lng, body.rider_capacity)
                actor = {"id": user_id, "token": make_token(user_id, role)}
                if role == "rider":
                    actor["capacity"] = body.rider_capacity
                result[role + "s"].append(actor)
    return result


@router.post("/auth/signup", status_code=201)
async def signup(body: Signup, request: Request):
    try:
        user_id = await request.app.state.db.fetchval(
            "INSERT INTO users (role, name, password_hash) VALUES ($1, $2, $3) RETURNING id",
            body.role, body.name, hash_password(body.password))
    except asyncpg.UniqueViolationError:
        raise HTTPException(409, "Name already taken")
    return {"id": user_id, "token": make_token(user_id, body.role)}


@router.post("/auth/login")
async def login(body: Login, request: Request):
    user = await request.app.state.db.fetchrow(
        "SELECT id, role, password_hash FROM users "
        "WHERE name = $1 AND password_hash IS NOT NULL", body.name)
    if not user or not check_password(body.password, user["password_hash"]):
        raise HTTPException(401, "Wrong name or password")
    return {"id": user["id"], "token": make_token(user["id"], user["role"])}


@router.post("/support/ask")
async def support_ask(body: Question, request: Request,
                      user=Depends(require("customer", "admin"))):
    db = request.app.state.db
    # which order? the one named, or the customer's latest; never someone else's
    if body.order_id:
        order = await db.fetchrow("SELECT * FROM orders WHERE id = $1", body.order_id)
    else:
        order = await db.fetchrow(
            "SELECT * FROM orders WHERE customer_id = $1 ORDER BY id DESC LIMIT 1", user["id"])
    if not order:
        raise HTTPException(404, "Order not found")
    check_owner(order, user)
    return await support.answer(db, order["id"], body.question)


@router.get("/support/delays")
async def delayed_orders(request: Request, user=Depends(require("admin"))):
    """For ops: every unfinished order with its delay reason."""
    db = request.app.state.db
    rows = await db.fetch("SELECT id FROM orders WHERE status NOT IN ('DELIVERED','CANCELLED') "
                          "ORDER BY id LIMIT 100")
    return {"orders": [await support.order_facts(db, r["id"]) for r in rows]}
