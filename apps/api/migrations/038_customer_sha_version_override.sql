-- Manuelle Korrektur für Produktversionen im Kundenstamm.
-- Die automatische Ableitung aus WooCommerce-Bestellungen bleibt Fallback.

ALTER TABLE customer ADD COLUMN sha_version_override TEXT
    CHECK (sha_version_override IS NULL OR sha_version_override IN ('V1', 'V2', 'V3', 'V4', 'V5'));
