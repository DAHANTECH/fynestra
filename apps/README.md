# Fynestra v2 — apps/

Neues System parallel zum alten HTML-Monolithen.
Altes System: `frontend/` + `backend/` (Port 8000 / 5173) — unverändert.
Neues System:  `apps/web/` + `apps/api/` (Main-/Live-Ports 8001 / 5200)

## Schnellstart

```bash
# Einmalig (Backend)
cd apps/api
/usr/bin/python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]" greenlet "sqlalchemy[asyncio]"
cp .env.example .env

# Einmalig (Frontend)
cd apps/web
npm install

# Starten
bash apps/start-dev.sh
```

## Ports

| System | Backend | Frontend |
|--------|---------|----------|
| Alt (stabil) | :8000 | :5173 |
| Neu (v2)     | :8001 | :5200 |

## Struktur

```
apps/
├─ web/           React + TypeScript + Vite + Tailwind + TanStack
│  └─ src/
│     ├─ app/     Shell (Layout, Router, Providers)
│     ├─ pages/   13 Seiten (3 echt, 10 Placeholder)
│     ├─ styles/  Design-Tokens, Theme, Globals
│     └─ components/ (in Aufbau)
├─ api/           FastAPI + SQLModel + SQLite (fynestra_v2.db)
│  └─ app/
│     ├─ core/    Config, Database
│     ├─ api/     Routes
│     └─ main.py
└─ start-dev.sh
```
