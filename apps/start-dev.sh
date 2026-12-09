#!/usr/bin/env bash
# Lokaler Starter. Datenort und Laufzeitumgebung werden über Umgebungsvariablen gewählt.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
export FRONTEND_PORT="${FRONTEND_PORT-5200}"
export BACKEND_PORT="${BACKEND_PORT-8001}"
export APP_ENV="${APP_ENV-dev}"
export FYNESTRA_DATA_DIR="${FYNESTRA_DATA_DIR-"$ROOT/data"}"
PYTHON="$ROOT/apps/api/.venv/bin/python"
NODE="${FYNESTRA_NODE_BIN-$(command -v node || true)}"
VITE="$ROOT/apps/web/node_modules/vite/bin/vite.js"

fail() { echo "FEHLER: $*" >&2; exit 1; }

case "$APP_ENV" in
  live|demo|dev) ;;
  *) fail "Ungültige Umgebung: $APP_ENV (live, demo oder dev erforderlich)." ;;
esac
# Relative Pfade beziehen sich für beide Dienste auf dasselbe Repository.
FYNESTRA_DATA_DIR="${FYNESTRA_DATA_DIR/#\~/$HOME}"
[[ "$FYNESTRA_DATA_DIR" == /* ]] || FYNESTRA_DATA_DIR="$ROOT/$FYNESTRA_DATA_DIR"

for port in "$BACKEND_PORT" "$FRONTEND_PORT"; do
  [[ "$port" =~ ^[1-9][0-9]{3,4}$ ]] || fail "Ungültiger Port: $port"
  (( port >= 1024 && port <= 65535 )) || fail "Ungültiger Port: $port"
done
[[ "$BACKEND_PORT" != "$FRONTEND_PORT" ]] || fail "API und Web benötigen verschiedene Ports."
[[ "$NODE" == /* && -x "$NODE" ]] || fail "Ausführbarer absoluter Node-Pfad fehlt: $NODE"
[[ -x "$PYTHON" ]] || fail "Interpreter fehlt: $PYTHON; keine automatische Installation."
[[ -f "$VITE" ]] || fail "Vite fehlt: $VITE; keine automatische Installation."
command -v lsof >/dev/null 2>&1 || fail "lsof fehlt; Portbelegung nicht prüfbar."
for port in "$BACKEND_PORT" "$FRONTEND_PORT"; do
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN -t >/dev/null 2>&1; then
    fail "Port $port ist belegt. Vorhandenen Dienst zuerst kontrolliert übernehmen."
  else
    status=$?
    [[ "$status" == 1 ]] || fail "Portbelegung konnte nicht geprüft werden: $port"
  fi
done

# Im Echtbetrieb nur einen vorhandenen Datenbestand starten.
if [[ "$APP_ENV" == live ]]; then
  [[ -d "$FYNESTRA_DATA_DIR" ]] || fail "Vorhandener Datenordner erforderlich."
  FYNESTRA_DATA_DIR="$(cd "$FYNESTRA_DATA_DIR" && pwd -P)"
  [[ ! -L "$FYNESTRA_DATA_DIR/live" ]] || fail "Live-Verzeichnis darf kein Symlink sein."
  for file in fynestra_v2.db secret.key; do
    [[ -s "$FYNESTRA_DATA_DIR/live/$file" && ! -L "$FYNESTRA_DATA_DIR/live/$file" ]] || fail "Live-Zustand fehlt oder ist verlinkt: $file"
  done
fi

BACKEND_PID=""
FRONTEND_PID=""
cleanup() {
  trap - EXIT INT TERM
  [[ -z "$BACKEND_PID" ]] || kill "$BACKEND_PID" 2>/dev/null || true
  [[ -z "$FRONTEND_PID" ]] || kill "$FRONTEND_PID" 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "=== FYNESTRA ($APP_ENV) ==="
echo "Backend:  http://127.0.0.1:$BACKEND_PORT"
echo "Frontend: http://127.0.0.1:$FRONTEND_PORT"
echo "Daten:    $FYNESTRA_DATA_DIR/$APP_ENV/fynestra_v2.db"

cd "$ROOT/apps/api"
"$PYTHON" -m uvicorn app.main:app \
  --host 127.0.0.1 --port "$BACKEND_PORT" --reload &
BACKEND_PID=$!

cd "$ROOT/apps/web"
"$NODE" "$VITE" --host 127.0.0.1 --port "$FRONTEND_PORT" --strictPort &
FRONTEND_PID=$!

echo "Stoppen: Ctrl+C"
while kill -0 "$BACKEND_PID" 2>/dev/null && kill -0 "$FRONTEND_PID" 2>/dev/null; do
  sleep 1
done
fail "Ein Teilprozess wurde beendet; beide Dienste werden gestoppt."
