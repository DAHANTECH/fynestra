ALTER TABLE customer ADD COLUMN merged_into_customer_id TEXT REFERENCES customer(id);

CREATE INDEX IF NOT EXISTS idx_customer_merged_into ON customer(merged_into_customer_id);

CREATE TABLE IF NOT EXISTS customer_duplicate_review (
    id                   TEXT PRIMARY KEY,
    left_customer_id     TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    right_customer_id    TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    decision             TEXT NOT NULL
                         CHECK (decision IN ('keep_separate', 'merged')),
    winner_customer_id   TEXT REFERENCES customer(id),
    reason               TEXT,
    created_at           TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at           TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(left_customer_id, right_customer_id)
);

CREATE INDEX IF NOT EXISTS idx_customer_duplicate_review_left
    ON customer_duplicate_review(left_customer_id, decision);

CREATE INDEX IF NOT EXISTS idx_customer_duplicate_review_right
    ON customer_duplicate_review(right_customer_id, decision);
