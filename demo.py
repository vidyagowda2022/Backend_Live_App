"""Runs one full delivery against your local app: python demo.py"""
import hashlib
import hmac
import json
import os
import random
import time
import urllib.error
import urllib.request

BASE = os.environ.get("BASE", "https://tomato-live-thfy.onrender.com/api")


def call(path, body=None, token=None, headers=None):
    headers = {"Content-Type": "application/json", **(headers or {})}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    method = "GET" if data is None else "POST"
    try:
        with urllib.request.urlopen(
                urllib.request.Request(BASE + path, data, headers, method=method)) as res:
            return res.status, json.load(res)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def track(order_id, token):
    """Read the first live update from the tracking stream."""
    req = urllib.request.Request(f"{BASE}/orders/{order_id}/track",
                                 headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=90) as stream:
        for line in stream:
            if line.startswith(b"data:"):
                return json.loads(line[5:])


# a random spot, so riders from earlier runs are not nearby
spot = {"lat": random.uniform(10, 20), "lng": random.uniform(74, 80)}
_, actors = call("/eval/actors", {"riders": 2, "restaurants": 1, "customers": 1,
                                  "near": spot, "rider_capacity": 2})
customer, hotel = actors["customers"][0], actors["restaurants"][0]
riders = {r["id"]: r for r in actors["riders"]}
for r in riders.values():
    call(f"/riders/{r['id']}/location", spot, r["token"])
print("1. two riders are online")

_, order = call("/orders", {"restaurant_id": hotel["id"], "total": 250},
                customer["token"], {"Idempotency-Key": str(time.time())})
print("2. order", order["id"], order["status"])

event = json.dumps({"id": f"evt_{time.time_ns()}", "type": "payment.succeeded",
                    "data": {"order_id": order["id"], "amount": 250}}).encode()
t = str(int(time.time()))
sig = hmac.new(b"whsec_aiopen_r2_test", f"{t}.".encode() + event, hashlib.sha256).hexdigest()
print("3. payment", call("/payments/webhook", event, headers={"X-Signature": f"t={t},v1={sig}"})[0])

_, order = call(f"/orders/{order['id']}/status", {"status": "READY"}, hotel["token"])
print("4. restaurant says", order["status"])

offer = None
for _ in range(20):
    time.sleep(0.5)
    for r in riders.values():
        _, found = call(f"/riders/{r['id']}/offers", token=r["token"])
        if found["offers"]:
            offer, rider = found["offers"][0], r
    if offer:
        break
if not offer:
    raise SystemExit("No offer arrived. Check the app terminal for errors.")
print("5. offered to rider", rider["id"])

path = f"/riders/{rider['id']}/offers/{offer['offer_id']}/accept"
print("6. accept:", call(path, {}, rider["token"])[0], "| accept again:",
      call(path, {}, rider["token"])[0], "(409 is correct)")
# start the rider about 2 km away, then move closer: the ETA should drop
for label, offset in (("far", 0.02), ("near", 0.002)):
    call(f"/riders/{rider['id']}/location",
         {"lat": spot["lat"] + offset, "lng": spot["lng"]}, rider["token"])
    update = track(order["id"], customer["token"])
    print(f"   tracking ({label}): {update['status']}, ETA {update['eta_minutes']} min")
_, help_ = call("/support/ask", {"question": "Where is my order?"}, customer["token"])
print(f"   support ({help_['source']}): {help_['answer']}")
for status in ("PICKED_UP", "DELIVERED"):
    _, order = call(f"/orders/{order['id']}/status", {"status": status}, rider["token"])
    print("7.", order.get("status", order))
