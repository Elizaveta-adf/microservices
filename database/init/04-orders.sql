\set ON_ERROR_STOP on
\connect orders_db

CREATE SEQUENCE IF NOT EXISTS order_id_seq AS integer;
CREATE TABLE IF NOT EXISTS order_events (
    order_id INTEGER NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    event_id UUID NOT NULL UNIQUE,
    event_type TEXT NOT NULL CHECK (event_type IN ('OrderCreated', 'OrderPaid', 'OrderCancelled')),
    payload JSONB NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    trace_headers JSONB NOT NULL DEFAULT '{}',
    imported BOOLEAN NOT NULL DEFAULT false,
    published_at TIMESTAMPTZ,
    PRIMARY KEY (order_id, version)
);
CREATE INDEX IF NOT EXISTS order_events_pending ON order_events (occurred_at)
    WHERE published_at IS NULL;

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL,
    items JSONB NOT NULL,
    amount NUMERIC(18, 2) NOT NULL CHECK (amount > 0),
    status TEXT NOT NULL CHECK (status IN ('CREATED', 'CONFIRMED', 'CANCELLED')),
    version INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS orders_user_idx ON orders (user_id, id);
