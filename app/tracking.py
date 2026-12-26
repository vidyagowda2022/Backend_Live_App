"""Live tracking: rider location, order status and ETA, sent as Server-Sent Events."""
import asyncio
import json
import math

SPEED_KMH = 20               # typical city rider
DEFAULT_SPOT = (12.97, 77.59)  # used if a user has no saved location


def distance_km(a, b):
    """Straight-line distance between two (lat, lng) points (haversine formula)."""
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(h))


def spot(lat, lng):
    return DEFAULT_SPOT if lat is None or lng is None else (lat, lng)


async def snapshot(db, redis, order_id):
    order = await db.fetchrow(
        "SELECT o.status, o.rider_id, r.lat rlat, r.lng rlng, c.lat clat, c.lng clng "
        "FROM orders o JOIN users r ON r.id = o.restaurant_id "
        "JOIN users c ON c.id = o.customer_id WHERE o.id = $1", order_id)
    restaurant = spot(order["rlat"], order["rlng"])
    customer = spot(order["clat"], order["clng"])
    rider = None
    if order["rider_id"]:
        position = (await redis.geopos("riders", order["rider_id"]))[0]
        if position:
            rider = (position[1], position[0])  # Redis gives (lng, lat)

    status = order["status"]
    if status in ("DELIVERED", "CANCELLED"):
        km = 0
    elif status == "PICKED_UP" and rider:
        km = distance_km(rider, customer)
    elif rider:  # rider still has to collect the food
        km = distance_km(rider, restaurant) + distance_km(restaurant, customer)
    else:
        km = distance_km(restaurant, customer)
    minutes = km / SPEED_KMH * 60
    if status in ("PLACED", "ACCEPTED"):
        minutes += 10  # still cooking
    return {"order_id": order_id, "status": status,
            "rider": {"lat": round(rider[0], 5), "lng": round(rider[1], 5)} if rider else None,
            "eta_minutes": 0 if km == 0 else max(1, math.ceil(minutes))}


async def events(db, redis, order_id, request):
    last, quiet = None, 0
    while not await request.is_disconnected():
        data = await snapshot(db, redis, order_id)
        if data != last:  # send only when something changed
            yield f"data: {json.dumps(data)}\n\n"
            last, quiet = data, 0
        elif quiet >= 15:
            yield ": keep-alive\n\n"
            quiet = 0
        if data["status"] in ("DELIVERED", "CANCELLED"):
            return
        await asyncio.sleep(2)
        quiet += 2
