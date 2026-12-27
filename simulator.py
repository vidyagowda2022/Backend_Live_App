"""200 orders and 100 moving riders. Start the app, then: python simulator.py"""
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, "tests")
from test_api import call, new_order, status, webhook  # noqa: E402

RIDERS, ORDERS = 100, 200
spot = {"lat": random.uniform(10, 20), "lng": random.uniform(74, 80)}
_, actors = call("/eval/actors", {"riders": RIDERS, "restaurants": 10, "customers": 20,
                                  "near": spot, "rider_capacity": 2})
accepted = {}  # order_id -> riders who won it (must always be exactly one)
lock, stop = threading.Lock(), threading.Event()


def ride(rider):
    while not stop.is_set():
        move = {k: v + random.uniform(-0.002, 0.002) for k, v in spot.items()}
        call(f"/riders/{rider['id']}/location", move, rider["token"])
        _, found = call(f"/riders/{rider['id']}/offers", token=rider["token"])
        for offer in found["offers"]:
            path = f"/riders/{rider['id']}/offers/{offer['offer_id']}/accept"
            if call(path, {}, rider["token"])[0] == 200:
                with lock:
                    accepted.setdefault(offer["order_id"], []).append(rider["id"])
                status(offer["order_id"], "PICKED_UP", rider)
                status(offer["order_id"], "DELIVERED", rider)
        stop.wait(5)  # riders ping every 5 seconds


def place(_):
    hotel = random.choice(actors["restaurants"])
    order = new_order(hotel, random.choice(actors["customers"]))[1]
    webhook(order["id"])
    status(order["id"], "READY", hotel)


threads = [threading.Thread(target=ride, args=(r,)) for r in actors["riders"]]
for t in threads:
    t.start()
started = time.time()
with ThreadPoolExecutor(10) as pool:
    list(pool.map(place, range(ORDERS)))
while len(accepted) < ORDERS and time.time() - started < 300:
    time.sleep(2)
stop.set()
for t in threads:
    t.join()
print(f"assigned {len(accepted)}/{ORDERS} in {time.time() - started:.0f}s, "
      f"double assignments: {sum(len(v) > 1 for v in accepted.values())}")
