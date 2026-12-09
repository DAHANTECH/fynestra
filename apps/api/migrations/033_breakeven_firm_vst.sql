ALTER TABLE breakeven_firm_cost ADD COLUMN vst INTEGER NOT NULL DEFAULT 0 CHECK (vst IN (0, 1));

-- Inhalt entfernt: installationsspezifische Daten
SELECT 1;
