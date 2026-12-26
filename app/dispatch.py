"""Dispatch worker: takes READY orders from a Redis queue and offers them to riders."""
import asyncio
import logging
import time

OFFER_SECONDS = 30
RADIUS_KM = 5
OFFLINE_AFTER = 60          # seconds without a ping
DEFAULT_SPOT = (12.97, 77.59)  # used if a restaurant has no location


async def offer_order(db, redis, order_id: int):
    async with db.acquire() as conn, conn.transaction():
        order = await conn.fetchrow(
            "SELECT o.status, o.rider_id, u.lat, u.lng FROM orders o "
            "JOIN users u ON u.id = o.restaurant_id WHERE o.id = $1 FOR UPDATE OF o", order_id)
        if not order or order["status"] != "READY" or order["rider_id"]:
            return  # nothing to do
        if await conn.fetchval(
                "SELECT 1 FROM offers WHERE order_id = $1 AND status = 'PENDING'", order_id):
            return  # someone is already being asked
        lat = order["lat"] if order["lat"] is not None else DEFAULT_SPOT[0]
        lng = order["lng"] if order["lng"] is not None else DEFAULT_SPOT[1]
        # nearest first
        nearby = await redis.geosearch("riders", longitude=lng, latitude=lat,
                                       radius=RADIUS_KM, unit="km", sort="ASC")
        online = set(await redis.zrangebyscore("seen", time.time() - OFFLINE_AFTER, "+inf"))
        # riders with a free slot (pending offers count too), not asked about this order lately
        rows = await conn.fetch(
            "SELECT id FROM users u WHERE id = ANY($1::int[]) AND active_orders + "
            "(SELECT count(*) FROM offers WHERE rider_id = u.id AND status = 'PENDING') < capacity "
            "AND NOT EXISTS (SELECT 1 FROM offers WHERE rider_id = u.id AND order_id = $2 "
            "AND expires_at > now() - interval '2 minutes')",
            [int(r) for r in nearby if r in online], order_id)
        free = {row["id"] for row in rows}
        rider = next((int(r) for r in nearby if int(r) in free), None)
        if rider is None:
            await redis.zadd("retry", {str(order_id): time.time() + 3})  # try again soon
            return
        await conn.execute(
            "INSERT INTO offers (order_id, rider_id, expires_at) "
            "VALUES ($1, $2, now() + make_interval(secs => $3)) ON CONFLICT DO NOTHING",
            order_id, rider, OFFER_SECONDS)


async def requeue(db, redis):
    # offers that timed out go back to the queue for the next rider
    rows = await db.fetch("UPDATE offers SET status = 'EXPIRED' WHERE status = 'PENDING' "
                          "AND expires_at <= now() RETURNING order_id")
    for row in rows:
        await redis.rpush("dispatch", row["order_id"])
    # orders that found no rider earlier
    for order_id in await redis.zrangebyscore("retry", 0, time.time()):
        await redis.zrem("retry", order_id)
        await redis.rpush("dispatch", order_id)


async def worker(db, redis):
    # after a restart, pick up orders that were still waiting
    for row in await db.fetch("SELECT id FROM orders WHERE status = 'READY' AND rider_id IS NULL"):
        await redis.rpush("dispatch", row["id"])
    last_check = 0
    while True:
        try:
            if time.time() - last_check >= 1:
                await requeue(db, redis)
                last_check = time.time()
            item = await redis.blpop("dispatch", timeout=1)
            if item:
                await offer_order(db, redis, int(item[1]))
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("dispatch error")
            await asyncio.sleep(1)
