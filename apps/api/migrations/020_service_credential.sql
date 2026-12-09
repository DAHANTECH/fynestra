-- 020_service_credential.sql  (Integrationen-Phase B - verschluesselte API-Keys)
-- Speichert API-Zugangsschluessel externer Dienste (LexOffice, Stripe, PayPal,
-- Google Drive, Gmail ...) VERSCHLUESSELT (Fernet, app/core/crypto.py). Der
-- Klartext-Schluessel verlaesst die App nie ueber die API (GET liefert nur Status,
-- nie den Key). Der Master-Schluessel liegt lokal (data/<env>/secret.key, *.key
-- gitignored), nicht in der DB - so ist weder der Key im Klartext in der DB noch
-- kann etwas davon ins Repo gelangen.

CREATE TABLE service_credential (
    service        TEXT PRIMARY KEY,             -- 'lexoffice', 'stripe', 'paypal', 'google_drive', 'gmail'
    encrypted_key  TEXT NOT NULL,                -- Fernet-Token (verschluesselt)
    status         TEXT NOT NULL DEFAULT 'untested'
                   CHECK (status IN ('untested', 'ok', 'error')),
    last_tested_at TEXT,
    last_message   TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
