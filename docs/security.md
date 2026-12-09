# Security

## Grundsätze

- Keine Live-Daten in Git (`.gitignore` schützt `data/live/`, `data/backups/`)
- Keine Secrets in Code, Markdown oder `.env.example`
- Echte Werte nur in `.env` (lokal, nie committet)
- Demo- und Dev-Umgebung ausschliesslich mit synthetischen Dummy-Daten

## Umgebungstrennung

| Umgebung | Daten | Git-Status |
|----------|-------|-----------|
| live | Echte Finanzdaten | gitignored |
| demo | Dummy-Daten | versionierbar (kein PII) |
| dev | Seed-Daten | versionierbar (kein PII) |

## Noch offen

- Lokaler Passwortschutz für Demo-Modus?
- Backup-Strategie für `data/live/`?
- Audit-Log für Änderungen an Live-Daten?

Offene Punkte auch in `docs/open-questions.md`.
