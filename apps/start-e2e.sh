#!/usr/bin/env bash
# Startet einen E2E-/Test-Stack gegen die demo-DB; keine vollständige OS-Isolation.
#
#   Backend:  http://127.0.0.1:<API_PORT>   (APP_ENV=demo, data/demo/fynestra_v2.db)
#   Frontend: http://localhost:<WEB_PORT>   (vite.config.e2e.ts, proxy -> API_PORT)
#
# Datenbank/Ports sind vom Main-/Live-Stack (8001/5200) getrennt. Externe Datei-,
# Drive- und Netzwerkquellen benötigen für Schreibtests zusätzliche OS-Abschirmung.
# Laeuft parallel zu start-dev.sh - kein Port-Konflikt.
#
# Ports und Demo-Datenordner sind ueber E2E-Umgebungsvariablen ueberschreibbar
# (Default: 8011 Backend, 5180 Frontend, ROOT/data), damit parallele E2E-Staende
# verschiedener Projekte nicht kollidieren:
#   E2E_API_PORT=8021 E2E_WEB_PORT=5181 E2E_DATA_DIR=/tmp/fynestra-e2e bash apps/start-e2e.sh --fresh
# Die Werte werden an die Vite-E2E-Config durchgereicht (gleiche Variablennamen).
#
# Optionen:
#   --fresh   demo-DB vorher reproduzierbar neu seeden (scripts/seed-demo.py).
#             Empfohlen vor jedem E2E-Lauf fuer deterministischen Startzustand.
#
# Stoppen: Ctrl+C (beendet beide Prozesse).

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

API_PORT="${E2E_API_PORT:-8011}"
WEB_PORT="${E2E_WEB_PORT:-5180}"
export FYNESTRA_DATA_DIR="${E2E_DATA_DIR:-"$ROOT/data"}"

FRESH=0
for arg in "$@"; do
  case "$arg" in
    --fresh) FRESH=1 ;;
    *) echo "Unbekannte Option: $arg (erlaubt: --fresh)"; exit 2 ;;
  esac
done

cd "$ROOT/apps/api"
if [ ! -d ".venv" ]; then
  echo "Kein .venv — bitte erst: cd apps/api && /usr/bin/python3 -m venv .venv && source .venv/bin/activate && pip install -e '.[dev]' greenlet 'sqlalchemy[asyncio]'"
  exit 1
fi
source .venv/bin/activate

# Pre-Flight: API- und Frontend-Port muessen frei sein. Liegt auf dem API-Port bereits
# ein Dienst, koennen wir NICHT garantieren, dass es die demo-Instanz ist - dann lieber
# abbrechen, als das Frontend ggf. auf eine Nicht-demo-API zu proxen. (best-effort: nur
# wenn lsof vorhanden; das Health-Gate unten ist die eigentliche Garantie.)
# WICHTIG: vor dem --fresh-Seed, sonst wuerde --fresh die demo-DB eines bereits
# laufenden E2E-Stacks zerstoeren und erst danach am Port-Check abbrechen.
if command -v lsof >/dev/null 2>&1; then
  if lsof -nP -iTCP:"$API_PORT" -sTCP:LISTEN -t >/dev/null 2>&1; then
    echo "FEHLER: API-Port $API_PORT ist bereits belegt. Bitte den Prozess dort beenden -"
    echo "        nur so ist garantiert, dass das Frontend gegen die demo-DB laeuft."
    echo "        (oder mit E2E_API_PORT=<frei> auf einen anderen Port ausweichen)"
    exit 1
  fi
  if lsof -nP -iTCP:"$WEB_PORT" -sTCP:LISTEN -t >/dev/null 2>&1; then
    echo "FEHLER: Frontend-Port $WEB_PORT ist bereits belegt."
    echo "        (oder mit E2E_WEB_PORT=<frei> auf einen anderen Port ausweichen)"
    exit 1
  fi
fi

if [ "$FRESH" = "1" ]; then
  echo "=== demo-DB neu seeden (reproduzierbarer Startzustand) ==="
  APP_ENV=demo python "$ROOT/scripts/seed-demo.py"
  echo ""
fi

echo "=== Fynestra E2E-Stack (demo-DB) ==="
echo "Backend:  http://127.0.0.1:$API_PORT"
echo "Frontend: http://localhost:$WEB_PORT"
echo "Daten:    $FYNESTRA_DATA_DIR/demo/fynestra_v2.db"
echo "(eigene Demo-DB; externe Quellen benötigen zusätzliche OS-Abschirmung)"
echo ""

# Backend (demo) auf API_PORT
APP_ENV=demo uvicorn app.main:app \
  --host 127.0.0.1 --port "$API_PORT" --reload &
BACKEND_PID=$!

# Health-Gate (autoritativ): Frontend ERST starten, wenn auf API_PORT nachweislich
# die demo-Instanz laeuft. /health gibt env zurueck. Das deckt alle Faelle ab:
# fremder Dienst -> 404 (kein "demo"); fremde Nicht-demo-API -> env != demo;
# uvicorn beim Bind abgestuerzt -> Prozess tot. In jedem Fall: kein Frontend.
echo "Warte auf demo-Backend ($API_PORT)..."
READY=0
for _ in $(seq 1 40); do
  if curl -s "http://127.0.0.1:$API_PORT/health" 2>/dev/null | grep -q '"env":"demo"'; then
    READY=1; break
  fi
  if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
    echo "FEHLER: demo-Backend ($API_PORT) ist beim Start abgestuerzt (Port belegt?)."
    exit 1
  fi
  sleep 0.5
done
if [ "$READY" != "1" ]; then
  echo "FEHLER: $API_PORT nicht erreichbar oder env!=demo. Abbruch - Frontend NICHT gestartet."
  kill "$BACKEND_PID" 2>/dev/null || true
  exit 1
fi
echo "demo-Backend bereit (env=demo)."

# Frontend (e2e-Config) auf WEB_PORT. Ports an Vite durchreichen (vite.config.e2e.ts
# liest E2E_WEB_PORT / E2E_API_PORT), damit Frontend-Port und Proxy-Ziel zusammenpassen.
cd "$ROOT/apps/web"
if [ ! -d "node_modules" ]; then
  echo "node_modules fehlt — bitte erst: cd apps/web && npm install"
  kill "$BACKEND_PID" 2>/dev/null
  exit 1
fi
export E2E_API_PORT="$API_PORT" E2E_WEB_PORT="$WEB_PORT"
npm run dev:e2e &
FRONTEND_PID=$!

echo "Stoppen: Ctrl+C"
trap "kill $BACKEND_PID $FRONTEND_PID 2>/dev/null; echo 'Gestoppt.'" EXIT
wait
