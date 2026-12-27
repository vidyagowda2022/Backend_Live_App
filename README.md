# Tomato Live: order dispatch and live tracking backend

- Live API: https://tomato-live-thfy.onrender.com/api
- API docs: https://tomato-live-thfy.onrender.com/docs
- Free hosting sleeps when idle, so the first request can take about a minute.

Stack: FastAPI, PostgreSQL (Neon), Redis (Render Key Value), Gemini.

## Run locally
    docker compose up -d
    python -m venv .venv
    .venv\Scripts\activate          # Mac/Linux: source .venv/bin/activate
    pip install -r requirements-dev.txt
    copy .env.example .env          # Mac/Linux: cp
    uvicorn app.main:app --env-file .env

## Try it
    python demo.py        # one full delivery (live link by default, set BASE to change)
    pytest -v             # integration tests against the local app
    python simulator.py   # 200 orders, 100 moving riders (local app)

## Endpoints
| Method and path | Who | Purpose |
|---|---|---|
| POST /api/auth/signup, /login | anyone | get a JWT |
| POST /api/orders (Idempotency-Key) | customer | body: restaurant_id, total |
| POST /api/orders/{id}/status | by role | move the order |
| GET /api/orders/{id} | owner | order details |
| GET /api/orders/{id}/track | owner | live SSE stream |
| POST /api/riders/{id}/location | rider | body: lat, lng |
| GET /api/riders/{id}/offers | rider | pending offers |
| POST /api/riders/{id}/offers/{offerId}/accept | rider | take an order |
| POST /api/payments/webhook | provider | signed payment event |
| POST /api/support/ask | customer, admin | body: question, order_id (optional) |
| GET /api/support/delays | admin | delay reasons for ops |
| POST /api/eval/actors | test hook | only if ENABLE_EVAL=true |

Errors always look like `{"error": {"code": 409, "message": "..."}}`.

Admins cannot sign up. Promote a user in SQL:
`UPDATE users SET role='admin' WHERE name='...';`

## Tracking stream
`GET /api/orders/{id}/track` with `Authorization: Bearer <token>`. Each message:

    data: {"order_id": 1, "status": "READY", "rider": {"lat": 12.9, "lng": 77.5}, "eta_minutes": 7}

A message is sent when something changes. The stream ends on DELIVERED or CANCELLED.

## AI use
AI tools were used to write code and documents. The organisers told us this is allowed.
