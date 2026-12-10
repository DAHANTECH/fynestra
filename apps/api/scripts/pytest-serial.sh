#!/usr/bin/env bash
# Serialisiert pytest-Läufe über einen gemeinsamen Lock.
# Nutzung: bash scripts/pytest-serial.sh [pytest-args...]
# FYNESTRA_PYTEST_LOCK überschreibt den Lockpfad im temporären Verzeichnis.
# FYNESTRA_PYTEST_TIMEOUT begrenzt die Laufzeit; Werte <= 0 deaktivieren das Limit.
set -euo pipefail

API_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # apps/api dieses Worktrees
cd "$API_DIR"

LOCK_PATH="${FYNESTRA_PYTEST_LOCK:-${TMPDIR:-/tmp}/fynestra-pytest.lock}"

exec .venv/bin/python - "$LOCK_PATH" "$@" <<'PY'
import fcntl, math, os, subprocess, sys, time

lock_path = sys.argv[1]
pytest_args = sys.argv[2:]

# Maximale Laufzeit in Sekunden.
try:
    timeout_s = float(os.environ.get("FYNESTRA_PYTEST_TIMEOUT", "1800"))
    if not math.isfinite(timeout_s):  # nan/inf würden den Timeout still aushebeln
        raise ValueError
except ValueError:
    timeout_s = 1800.0
run_timeout = timeout_s if timeout_s > 0 else None

# Lockdatei offen halten: der fcntl-Lock gilt, solange DIESER Prozess das File-Objekt offen hält;
# stirbt der Prozess, gibt das OS den Lock automatisch frei (kein verwaister Stale-Lock).
lock_fd = open(lock_path, "w")
waited = False
while True:
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        break
    except BlockingIOError:
        if not waited:
            sys.stderr.write(
                f"[pytest-serial] warte auf maschinenweiten Test-Lock ({lock_path}) - "
                "ein anderer Worktree testet gerade ...\n"
            )
            sys.stderr.flush()
            waited = True
        time.sleep(2)

# pytest als Kindprozess: der Parent hält den Lock-fd offen, bis pytest endet (kein os.execv -
# das würde den fd via O_CLOEXEC schließen und den Lock vorzeitig freigeben). Exit-Code durchreichen.
# subprocess.run(timeout=) killt bei Überschreitung den pytest-Prozess (SIGKILL) und wartet auf ihn,
# sodass DIESER Wrapper garantiert zurückkehrt und den maschinenweiten Lock freigibt.
try:
    sys.exit(subprocess.run([sys.executable, "-m", "pytest", *pytest_args], timeout=run_timeout).returncode)
except subprocess.TimeoutExpired:
    sys.stderr.write(
        f"[pytest-serial] pytest nach {timeout_s:.0f}s hart abgebrochen (Timeout, vermutlich "
        "Interpreter-Shutdown-Hang) - Lock wird freigegeben.\n"
    )
    sys.stderr.flush()
    sys.exit(124)  # Konvention wie GNU 'timeout': 124 = wegen Zeitlimit beendet
PY
