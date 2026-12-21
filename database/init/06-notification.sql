\set ON_ERROR_STOP on
\connect notification_db

CREATE TABLE IF NOT EXISTS notifications (
    order_id INTEGER NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('PaymentCompleted', 'OrderCancelled')),
    message TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (order_id, event_type)
);
