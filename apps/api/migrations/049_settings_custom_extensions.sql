CREATE TABLE IF NOT EXISTS settings_custom_field (
    id TEXT PRIMARY KEY,
    scope TEXT NOT NULL CHECK (scope IN ('customer_profile')),
    label TEXT NOT NULL,
    value TEXT,
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_settings_custom_field_scope_position
    ON settings_custom_field(scope, position);

CREATE TABLE IF NOT EXISTS settings_custom_connection (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL CHECK (category IN ('data', 'ai')),
    label TEXT NOT NULL,
    endpoint_url TEXT,
    encrypted_fields TEXT,
    status TEXT NOT NULL DEFAULT 'untested' CHECK (status IN ('untested', 'ok', 'error')),
    last_message TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_settings_custom_connection_category
    ON settings_custom_connection(category);
