CREATE TABLE IF NOT EXISTS users (
  id            SERIAL PRIMARY KEY,
  role          TEXT NOT NULL CHECK (role IN ('customer','restaurant','rider','admin')),
  name          TEXT,
  password_hash TEXT,
  lat           DOUBLE PRECISION,
  lng           DOUBLE PRECISION,
  capacity      INT NOT NULL DEFAULT 2,
  active_orders INT NOT NULL DEFAULT 0,
  CHECK (active_orders >= 0 AND active_orders <= capacity)  -- never overload a rider
);
CREATE TABLE IF NOT EXISTS orders (
  id              SERIAL PRIMARY KEY,
  customer_id     INT NOT NULL REFERENCES users(id),
  restaurant_id   INT NOT NULL REFERENCES users(id),
  rider_id        INT REFERENCES users(id),
  status          TEXT NOT NULL DEFAULT 'PLACED' CHECK (status IN
                  ('PLACED','ACCEPTED','READY','PICKED_UP','DELIVERED','CANCELLED')),
  total           NUMERIC(10,2) NOT NULL,
  idempotency_key TEXT NOT NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (customer_id, idempotency_key)                     -- no duplicate orders
);
CREATE TABLE IF NOT EXISTS offers (
  id         SERIAL PRIMARY KEY,
  order_id   INT NOT NULL REFERENCES orders(id),
  rider_id   INT NOT NULL REFERENCES users(id),
  status     TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','ACCEPTED','EXPIRED')),
  expires_at TIMESTAMPTZ NOT NULL
);
-- only one live offer per order
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_offer ON offers(order_id) WHERE status = 'PENDING';
CREATE TABLE IF NOT EXISTS payment_events (
  id          TEXT PRIMARY KEY,                             -- blocks replayed webhooks
  order_id    INT NOT NULL REFERENCES orders(id),
  received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- login names are unique (test actors have no password, so they are skipped)
CREATE UNIQUE INDEX IF NOT EXISTS unique_login_name ON users(name) WHERE password_hash IS NOT NULL;
