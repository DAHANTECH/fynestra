-- 087_tax_package_import_draft_storage.sql
--
-- Slice C1: Ablage der hochgeladenen FYRST-Kontoauszug-CSV im Google-Drive-Ordner
-- (oder lokalen Archiv-Ordner) ZUSAETZLICH zur DB. Additive Referenz-Spalten am
-- Import-Entwurf - die DB (bank_transaction) bleibt die Cash-Verarbeitungswahrheit,
-- die abgelegte Datei ist nur das Roh-Archiv. Keine Buchungen, keine Steuer-KZ.
--
-- storage_target : wohin die CSV abgelegt wurde ('drive' | 'local' | NULL=noch nicht versucht)
-- storage_status : Ergebnis der Ablage ('archived' | 'reused' | 'skipped' | 'failed')
-- drive_file_id  : Google-Drive Datei-ID (nur storage_target='drive')
-- drive_file_url : Anzeige-Link auf die Drive-Datei (nur storage_target='drive')
-- local_path     : absoluter Pfad der lokal abgelegten Datei (nur storage_target='local')
-- storage_message: ehrlicher Hinweis-/Fehlertext (z.B. 'kein Drive-Ordner konfiguriert')

ALTER TABLE tax_package_import_draft ADD COLUMN storage_target TEXT;
ALTER TABLE tax_package_import_draft ADD COLUMN storage_status TEXT;
ALTER TABLE tax_package_import_draft ADD COLUMN drive_file_id TEXT;
ALTER TABLE tax_package_import_draft ADD COLUMN drive_file_url TEXT;
ALTER TABLE tax_package_import_draft ADD COLUMN local_path TEXT;
ALTER TABLE tax_package_import_draft ADD COLUMN storage_message TEXT;
