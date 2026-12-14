-- Ticket log for the n8n version (Postgres). Same columns as the Python version's SQLite table.
-- Power BI connects to this table directly (Get data > PostgreSQL database).

CREATE TABLE IF NOT EXISTS tickets (
    id              SERIAL PRIMARY KEY,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    source          TEXT,
    requester       TEXT,
    subject         TEXT,
    body            TEXT,          -- already redacted
    title           TEXT,
    summary         TEXT,
    ticket_type     TEXT,
    category        TEXT,
    impact          TEXT,
    urgency         TEXT,
    priority        TEXT,
    team            TEXT,
    language        TEXT,
    affected_system TEXT,
    confidence      TEXT,
    needs_human     BOOLEAN,
    classifier      TEXT,
    external_system TEXT,
    external_key    TEXT,
    external_url    TEXT,
    notified        BOOLEAN,
    errors          TEXT
);

CREATE INDEX IF NOT EXISTS tickets_created_at_idx ON tickets (created_at);
