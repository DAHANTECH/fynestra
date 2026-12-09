-- 088: Break-Even Fixkosten-Import-Log (G3 Slice 1).
-- Leichte Audit-/"Zuletzt aktualisiert"-Spur je Commit eines Quellen-Imports in die Fixkostenlisten.
-- BEWUSST KEINE Draft-Persistenz: die Import-Vorschau ist stateless (Parse -> Vorschau -> Commit der
-- vom Nutzer bestaetigten Zeilen). Die Tabellen breakeven_firm_cost/breakeven_priv_cost bleiben die
-- EINZIGE Verarbeitungswahrheit; dieses Log haelt nur, WANN/WORAUS zuletzt importiert wurde (Feature
-- "zuletzt aktualisiert" + Status-Historie). Additiv, idempotent.
CREATE TABLE IF NOT EXISTS breakeven_import_log (
  id TEXT PRIMARY KEY,
  list_kind TEXT NOT NULL CHECK (list_kind IN ('firm', 'priv')),
  source_format TEXT NOT NULL CHECK (source_format IN ('csv', 'xlsx', 'pdf', 'md')),
  source_kind TEXT NOT NULL DEFAULT 'upload' CHECK (source_kind IN ('upload', 'drive', 'local')),
  filename TEXT NOT NULL DEFAULT '',
  target_year TEXT NOT NULL CHECK (target_year IN ('24', '25', '26')),
  inserted_count INTEGER NOT NULL DEFAULT 0,
  updated_count INTEGER NOT NULL DEFAULT 0,
  committed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_breakeven_import_log_kind_time
  ON breakeven_import_log (list_kind, committed_at DESC);
