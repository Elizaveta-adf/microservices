\set ON_ERROR_STOP on
\connect analytics_db

-- A terminal event may arrive before the creation event on replay.
CREATE TABLE IF NOT EXISTS order_stats (
    order_id INTEGER PRIMARY KEY,
    amount NUMERIC(18, 2) CHECK (amount > 0),
    status TEXT NOT NULL CHECK (status IN ('CREATED', 'CONFIRMED', 'CANCELLED')),
    version INTEGER NOT NULL CHECK (version > 0)
);
