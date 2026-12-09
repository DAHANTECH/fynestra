CREATE TABLE IF NOT EXISTS customer_testimonial_snapshot (
    id                   TEXT PRIMARY KEY,
    customer_id          TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    source               TEXT NOT NULL DEFAULT 'typeform',
    external_response_id TEXT NOT NULL,
    form_id              TEXT NOT NULL,
    form_title           TEXT,
    submitted_at         TEXT,
    email                TEXT,
    respondent_name      TEXT,
    rating               REAL,
    summary_text         TEXT,
    answers_json         TEXT NOT NULL DEFAULT '[]',
    created_at           TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at           TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(source, external_response_id, customer_id)
);

CREATE INDEX IF NOT EXISTS idx_cts_customer_date ON customer_testimonial_snapshot(customer_id, submitted_at);
CREATE INDEX IF NOT EXISTS idx_cts_email         ON customer_testimonial_snapshot(email);
