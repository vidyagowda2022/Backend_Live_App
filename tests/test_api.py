"""Integration tests. Start the app first (ENABLE_EVAL=true), then run: pytest -v
Set BASE to test another address."""
import hashlib
import hmac
import json
import os
import random
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = os.environ.get("BASE", "http://127.0.0.1:8000/api")
SECRET = b"whsec_aiopen_r2_test"


def call(path, body=None, token=None, headers=None, method=None):
    headers = {"Content-Type": "application/json", **(headers or {})}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data, headers,
                                 method=method or ("GET" if data is None else "POST"))
    try:
        with urllib.request.urlopen(req, timeout=90) as res:
            return res.status, json.load(res)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def world(riders=1):
    spot = {"lat": random.uniform(10, 20), "lng": random.uniform(74, 80)}
    _, a = call("/eval/actors", {"riders": riders, "restaurants": 1, "customers": 1,
                                 "near": spot, "rider_capacity": 2})
    for r in a["riders"]:
        call(f"/riders/{r['id']}/location", spot, r["token"])
    return a["riders"], a["restaurants"][0], a["customers"][0]


def new_order(hotel, customer, key=None):
    return call("/orders", {"restaurant_id": hotel["id"], "total": 100}, customer["token"],
                {"Idempotency-Key": key or str(random.random())})


def webhook(order_id, event_id=None, secret=SECRET):
    body = json.dumps({"id": event_id or f"evt_{time.time_ns()}", "type": "payment.succeeded",
                       "data": {"order_id": order_id, "amount": 100}}).encode()
    t = str(int(time.time()))
    sig = hmac.new(secret, f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return call("/payments/webhook", body, headers={"X-Signature": f"t={t},v1={sig}"})[0]


def status(order_id, new, actor):
    return call(f"/orders/{order_id}/status", {"status": new}, actor["token"])[0]


def wait_offer(rider):
    for _ in range(40):
        _, found = call(f"/riders/{rider['id']}/offers", token=rider["token"])
        if found["offers"]:
            return found["offers"][0]
        time.sleep(0.5)
    raise AssertionError("no offer arrived")


def ready_order(hotel, customer):
    order = new_order(hotel, customer)[1]
    assert webhook(order["id"]) == 200
    assert status(order["id"], "READY", hotel) == 200
    return order["id"]


def test_duplicate_key_gives_same_order():
    _, hotel, customer = world()
    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(lambda _: new_order(hotel, customer, "same"), range(5)))
    assert len({body["id"] for _, body in results}) == 1
    assert sorted(code for code, _ in results) == [200, 200, 200, 200, 201]


def test_illegal_transitions_are_rejected():
    _, hotel, customer = world()
    order_id = new_order(hotel, customer)[1]["id"]
    assert status(order_id, "ACCEPTED", hotel) == 409
    assert status(order_id, "READY", hotel) == 409


def test_forged_and_replayed_webhooks_are_rejected():
    _, hotel, customer = world()
    order_id = new_order(hotel, customer)[1]["id"]
    assert webhook(order_id, secret=b"wrong") == 401
    assert webhook(order_id, event_id=f"once-{order_id}") == 200
    assert webhook(order_id, event_id=f"once-{order_id}") == 409


def test_parallel_accepts_have_one_winner():
    (rider,), hotel, customer = world()
    ready_order(hotel, customer)
    offer = wait_offer(rider)
    path = f"/riders/{rider['id']}/offers/{offer['offer_id']}/accept"
    with ThreadPoolExecutor(10) as pool:
        codes = list(pool.map(lambda _: call(path, {}, rider["token"])[0], range(10)))
    assert codes.count(200) == 1 and codes.count(409) == 9


def test_rider_never_goes_over_capacity():
    (rider,), hotel, customer = world()
    for _ in range(3):
        ready_order(hotel, customer)
    time.sleep(3)
    offers = call(f"/riders/{rider['id']}/offers", token=rider["token"])[1]["offers"]
    assert len(offers) == 2  # capacity is 2, so the third order must wait


def test_accept_after_timeout_fails():
    (rider,), hotel, customer = world()
    ready_order(hotel, customer)
    offer = wait_offer(rider)
    time.sleep(31)
    path = f"/riders/{rider['id']}/offers/{offer['offer_id']}/accept"
    assert call(path, {}, rider["token"])[0] == 409
