# FYNESTRA

Neu hier? Die [Anleitung für die ersten Schritte](docs/ERSTE-SCHRITTE.md) führt dich durch die Einrichtung und deine ersten Importe.

Lokales Finanz- und Steuer-Cockpit für Einzelunternehmen und kleine Firmen in Deutschland und Österreich:
Belege, Bankumsätze, Rechnungen, Umsatzsteuer-Voranmeldung, OSS, Steuerpaket für die Buchhaltung,
Break-even, Jahresendrechner und ein Fahrten- und Tankbeleg-Abgleich. Die Daten bleiben auf deinem Rechner (SQLite).

- **Demo:** https://dahantech.github.io/fynestra/ (erfundene Daten, Änderungen werden nicht gespeichert)
- **Lizenz:** [AGPL-3.0](LICENSE). Wer FYNESTRA verändert und anderen, auch über ein Netzwerk,
  zur Verfügung stellt, muss den Quellcode seiner Fassung offenlegen.
- **Beiträge:** willkommen, siehe [CONTRIBUTING.md](CONTRIBUTING.md) (mit Contributor License Agreement).

> **Keine Steuerberatung.** FYNESTRA ist ein Werkzeug. Berechnungen, Klassifikationen und Exporte
> können fehlerhaft oder für deinen Fall unpassend sein. Prüfe jede Abgabe selbst; für deine
> Steuererklärungen bist du verantwortlich.

## Selbst betreiben mit Docker

```bash
git clone https://github.com/DAHANTECH/fynestra.git
cd fynestra
docker compose up -d
```

Danach läuft FYNESTRA unter http://127.0.0.1:8080. Daten liegen im Docker-Volume `fynestra-daten`.
Einstellungen, Sicherung und Update: [docs/SELBSTBETRIEB.md](docs/SELBSTBETRIEB.md),
alle Umgebungsvariablen: [docs/SELBSTBETRIEB-EINSTELLUNGEN.md](docs/SELBSTBETRIEB-EINSTELLUNGEN.md).

Eigene Daten kommen über die Seite **Daten importieren** (`/import`) in der App oder per REST-API
hinein, etwa durch ein Skript oder einen KI-Agenten: [docs/API.md](docs/API.md), interaktive
Beschreibung unter http://127.0.0.1:8080/api/docs.

## Entwickeln

Voraussetzungen: Python 3.11 oder 3.12, Node 20 oder neuer.

```bash
# Backend
cd apps/api
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
APP_ENV=dev .venv/bin/python -m uvicorn app.main:app --port 8000

# Frontend (zweites Terminal)
cd apps/web
npm install
npm run dev
```

Beispieldaten einspielen: `APP_ENV=demo apps/api/.venv/bin/python scripts/seed-demo.py`.

Tests:

```bash
cd apps/api && .venv/bin/python -m pytest -q tests
cd apps/web && npm run build && npx vitest run
```

## Umgebungen

| `APP_ENV` | Zweck | Daten |
|-----------|-------|-------|
| `dev` | Entwicklung und CI (Standard) | leere Datenbank |
| `demo` | Ausprobieren | erfundene Beispieldaten |
| `live` | Eigener Echtbetrieb | deine Daten, nie im Repo |

Datenbanken liegen unter `FYNESTRA_DATA_DIR/<APP_ENV>/` (Standard `./data`), nie in Git.

## Keine echten Daten im Repo

Ein Leak-Prüfer (`scripts/leak_check.py`) sucht vor jedem Commit und in der CI nach IBANs,
Steuernummern, USt-IdNr, E-Mail-Adressen, lokalen Pfaden und Binärdateien. Aktivieren:

```bash
git config core.hooksPath .githooks
```

## Projektstruktur

```
apps/api     FastAPI-Backend, SQLite-Migrationen, Tests
apps/web     React/TypeScript/Vite-Frontend
data/demo    erfundener Demo-Seed
scripts      Demo-Seed, Demo-Aufnahme, Leak-Prüfer
docs         Selbstbetrieb, Module, Architektur
```
