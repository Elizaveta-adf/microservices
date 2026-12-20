\set ON_ERROR_STOP on
-- CREATE DATABASE must run outside a transaction. Keep existing databases.
SELECT format('CREATE DATABASE %I', name)
FROM (VALUES ('auth_db'), ('catalog_db'), ('orders_db'),
             ('payment_db'), ('notification_db'), ('analytics_db')) AS db(name)
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = db.name)
\gexec
