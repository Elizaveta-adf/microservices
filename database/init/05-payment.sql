\set ON_ERROR_STOP on
\connect payment_db

CREATE TABLE IF NOT EXISTS payments (
    order_id INTEGER PRIMARY KEY,
    amount NUMERIC(18, 2) NOT NULL CHECK (amount > 0),
    status TEXT NOT NULL CHECK (status IN ('SUCCESS', 'FAILED')),
    transaction_id UUID UNIQUE,
    reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((status = 'SUCCESS' AND transaction_id IS NOT NULL AND reason IS NULL)
        OR (status = 'FAILED' AND transaction_id IS NULL AND reason IS NOT NULL))
);
