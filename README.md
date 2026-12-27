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

## Test logins (demo accounts on the live server)
| Role | name | password |
|---|---|---|
| customer | demo_customer | demo1234 |
| restaurant | demo_restaurant | demo1234 |
| rider | demo_rider | demo1234 |

Log in at `POST /api/auth/login`, then use Authorize in /docs. The admin login is not
published; admins are created in SQL as shown above.

## Feature status
| Feature | Status |
|---|---|
| M1 auth, roles, validation, one error format | Done |
| M2 state machine, idempotent order creation | Done |
| M3 rider locations (Redis GEO), 60s offline | Done |
| M4 dispatch with 30s offers, safe in parallel | Done |
| M5 live tracking with ETA (SSE) | Done (straight-line ETA) |
| M6 signed, idempotent payment webhook | Done |
| M7 AI support with a tool call, delay reasons | Done |
| G1 integration tests for dispatch races | Done |
| G2 simulator (200 orders, 100 riders) | Done |
| Bonus: batching, surge, rate limiting | Not done |

## AI usage log
| Date | Tool | Used for |
|---|---|---|
| 26-27 Dec 2026 | Claude (Anthropic) | Wrote the application code, tests, simulator and these documents; gave setup and deployment steps |
| 26-27 Dec 2026 | Us | Ran it locally, ran the tests and simulator, pushed to GitHub, deployed on Render and Neon |
| Runtime | Gemini | Words the answers of /api/support/ask from tool results |

The organisers told us AI tools are allowed.
