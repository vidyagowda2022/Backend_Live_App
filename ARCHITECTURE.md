# Architecture

```mermaid
flowchart TD
  C[Customer, restaurant, rider, payment provider] --> API[FastAPI]
  API --> PG[(PostgreSQL)]
  API --> R[(Redis)]
  R --> W[Dispatch worker]
  W --> PG
  API --> G[Gemini]
```

One deployable. The dispatch worker is a background task, fed by a Redis list,
so dispatch never runs inside an HTTP request.

| Module | Job |
|---|---|
| app/main.py | startup, error format |
| app/routes.py | endpoints, state machine, accept, webhook |
| app/auth.py | scrypt password hashes, JWT, roles |
| app/dispatch.py | offers, timeouts, retries |
| app/tracking.py | SSE and ETA |
| app/support.py | LLM tool call and delay reasons |

## Data model
```mermaid
erDiagram
  users ||--o{ orders : "customer, restaurant, rider"
  orders ||--o{ offers : has
  users ||--o{ offers : receives
  orders ||--o{ payment_events : has
  users { int id PK
    text role
    text name
    float lat
    float lng
    int capacity
    int active_orders }
  orders { int id PK
    int customer_id FK
    int restaurant_id FK
    int rider_id FK
    text status
    numeric total
    text idempotency_key }
  offers { int id PK
    int order_id FK
    int rider_id FK
    text status
    timestamptz expires_at }
  payment_events { text id PK
    int order_id FK }
```
Rider positions live in Redis (`riders` geo set, `seen` last-ping times), not in PostgreSQL.

## Trade-offs
| Choice | Gain | Cost |
|---|---|---|
| Database transaction for accept, not a Redis lock | One source of truth, easy to reason about | Every accept writes to PostgreSQL |
| Redis list as the queue | Simple, no extra service | A job taken just before a crash is only recovered at restart |
| SSE, not WebSocket | Simple one-way push | Client cannot send on the same connection |
| Worker inside the web process | One deployable | Pauses when the free service sleeps |
| Fixed rules for delay reasons | Same answer every time | Less nuance than a model |

## Order states
PLACED -> ACCEPTED -> READY -> PICKED_UP -> DELIVERED. Cancel only from PLACED or ACCEPTED.
Only the payment webhook sets ACCEPTED. The order row is locked (FOR UPDATE) during a change.
A unique (customer_id, idempotency_key) makes order creation idempotent.

## No double assignment
Accepting is one transaction of three conditional updates:
1. the offer is PENDING and not expired,
2. the rider's active_orders is below capacity,
3. the order is READY and has no rider.

If any matches no row, everything rolls back with 409. A partial unique index also allows
only one pending offer per order. Pending offers count against a rider's capacity.

## Late accept
`expires_at` is checked inside the accept, so a late one fails even before the worker has
marked the offer expired. The worker then re-queues the order and skips that rider for 2 minutes.

## Locations
Redis GEO keeps only the latest position per rider, and a sorted set keeps the last ping time.
Riders silent for 60s get no offers. 100 riders pinging every 5s is 20 updates a second.
To grow: one geo key per city or zone, and batched pings.

## Payments
HMAC-SHA256 over "<t>.<raw body>", constant-time compare, 5-minute time window,
and the event id stored as a primary key to reject replays.

## AI support
The model must call get_order. Our code reads the order after checking ownership.
If the reply claims a wrong delivered, cancelled or picked-up status, or the model fails,
a fixed sentence built from the data is returned. This check does not catch every wrong claim.
Delay reasons come from fixed rules.

## Known limits
- ETA is straight-line distance at 20 km/h, not road distance.
- Each tracking connection reads the database every 2s. Redis pub/sub would scale better.
- Free Redis is not persistent. READY orders are re-queued at startup and riders re-ping.
- One worker per process offers orders one at a time.
- The free web service sleeps when idle, which pauses the worker until the next request.
- No rate limiting, batching or surge pricing yet.
