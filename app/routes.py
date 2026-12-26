"""All routes. Each returns 501 until we build it."""
import os
import random
from typing import Literal

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import check_password, hash_password, make_token, require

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


@router.post("/orders")
async def create_order(body: NewOrder, idempotency_key: str = Header(),
                       user=Depends(require("customer"))):
    todo()


@router.post("/orders/{order_id}/status")
async def change_status(order_id: int, body: StatusChange,
                        user=Depends(require("restaurant", "rider", "customer", "admin"))):
    todo()


@router.get("/orders/{order_id}")
async def get_order(order_id: int,
        user=Depends(require("customer", "restaurant", "rider", "admin"))):
    todo()


@router.get("/orders/{order_id}/track")
async def track_order(order_id: int,
        user=Depends(require("customer", "restaurant", "rider", "admin"))):
    todo()


@router.post("/riders/{rider_id}/location")
async def rider_location(rider_id: int, body: Location, user=Depends(own_rider)):
    todo()


@router.get("/riders/{rider_id}/offers")
async def list_offers(rider_id: int, user=Depends(own_rider)):
    todo()


@router.post("/riders/{rider_id}/offers/{offer_id}/accept")
async def accept_offer(rider_id: int, offer_id: int, user=Depends(own_rider)):
    todo()


@router.post("/payments/webhook")
async def payment_webhook(request: Request, x_signature: str = Header()):
    todo()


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
async def support_ask(user=Depends(require("customer", "admin"))):
    todo()
