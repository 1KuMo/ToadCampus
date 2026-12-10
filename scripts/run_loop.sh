#!/usr/bin/env bash
# Refresh campus-sync with two cadences:
#   - SoWeSign windows every SOWEBOT_INTERVAL_SECONDS (default 300s / 5m)
#   - schedule, Boostcamp, mail and Discord every SYNC_INTERVAL_SECONDS
#     (default 1800s / 30m)
#
# The script is intentionally dependency-light: it reads only the interval keys
# from .env (never sources the file, so secrets are not exported), serializes
# jobs with flock, and logs to the console and data/logs/run_loop.log.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd)"
ROOT="${CAMPUS_SYNC_ROOT:-$(cd -- "$SCRIPT_DIR/.." && pwd)}"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
ENV_FILE="$ROOT/.env"
LOG_FILE="${RUN_LOOP_LOG_FILE:-$ROOT/data/logs/run_loop.log}"

mkdir -p "$ROOT/data/status" "$ROOT/data/logs"
touch "$LOG_FILE"

log() {
    local line
    line="$(date '+%Y-%m-%d %H:%M:%S%z') [run_loop] $*"
    printf '%s\n' "$line" | tee -a "$LOG_FILE" >&2
}

env_value() {
    local key="$1" default="${2:-}" line value
    if [[ ! -f "$ENV_FILE" ]]; then
        printf '%s' "$default"
        return 0
    fi
    line="$(grep -E "^[[:space:]]*(export[[:space:]]+)?${key}=" "$ENV_FILE" | tail -n 1 || true)"
    if [[ -z "$line" ]]; then
        printf '%s' "$default"
        return 0
    fi
    value="${line#*=}"
    value="${value%$'\r'}"
    if [[ "$value" =~ ^\"(.*)\"$ ]]; then
        value="${BASH_REMATCH[1]}"
    elif [[ "$value" =~ ^\'(.*)\'$ ]]; then
        value="${BASH_REMATCH[1]}"
    fi
    printf '%s' "$value"
}

is_uint() {
    [[ "$1" =~ ^[0-9]+$ ]]
}

SOWEBOT_INTERVAL_SECONDS="$(env_value SOWEBOT_INTERVAL_SECONDS 300)"
SYNC_INTERVAL_SECONDS="$(env_value SYNC_INTERVAL_SECONDS 1800)"
RUN_LOOP_TICK_SECONDS="$(env_value RUN_LOOP_TICK_SECONDS 15)"

for spec in \
    "SOWEBOT_INTERVAL_SECONDS:$SOWEBOT_INTERVAL_SECONDS:60:86400" \
    "SYNC_INTERVAL_SECONDS:$SYNC_INTERVAL_SECONDS:60:86400" \
    "RUN_LOOP_TICK_SECONDS:$RUN_LOOP_TICK_SECONDS:5:300"; do
    name="${spec%%:*}"
    rest="${spec#*:}"
    value="${rest%%:*}"
    rest="${rest#*:}"
    minimum="${rest%%:*}"
    maximum="${rest##*:}"
    if ! is_uint "$value" || (( value < minimum || value > maximum )); then
        log "valeur invalide pour $name : '$value' (attendu ${minimum}..${maximum})"
        exit 2
    fi
done

if [[ ! -x "$PYTHON" ]]; then
    log "interpréteur introuvable : $PYTHON (créez le venv avec ./setup.sh)"
    exit 2
fi
if ! command -v flock >/dev/null 2>&1; then
    log "flock introuvable (paquet util-linux requis)"
    exit 2
fi

# One runner instance at a time. The lock is released automatically on exit.
exec 9>"$ROOT/data/status/run_loop.instance.lock"
if ! flock -n 9; then
    log "une autre instance de run_loop.sh est déjà active — arrêt"
    exit 0
fi

run_locked() {
    local name="$1"
    shift
    local lock="$ROOT/data/status/run_loop_${name}.lock"
    local fd rc started finished
    exec {fd}>"$lock"
    if ! flock -n "$fd"; then
        log "skip $name : exécution précédente encore active"
        exec {fd}>&-
        return 0
    fi

    started="$(date +%s)"
    log "start $name : $*"
    if "$@"; then
        rc=0
    else
        rc=$?
    fi
    finished="$(date +%s)"
    if (( rc == 0 )); then
        log "done $name ($((finished - started))s)"
    else
        log "error $name (exit $rc, $((finished - started))s)"
    fi
    flock -u "$fd"
    exec {fd}>&-
    return "$rc"
}

run_sowebot() {
    run_locked sowebot "$PYTHON" "$ROOT/sync.py" sowebot --notify
}

run_sync() {
    run_locked sync "$PYTHON" "$ROOT/sync.py" all --skip-sowebot
}

usage() {
    cat <<EOF
Usage: $(basename "$0") [--once]

  --once   Run the SoWeSign job and the full sync once, then exit.
  --help   Show this help.

Cadence is configured in .env:
  SOWEBOT_INTERVAL_SECONDS  (default 300)
  SYNC_INTERVAL_SECONDS     (default 1800; use 3600 for hourly)
  RUN_LOOP_TICK_SECONDS     (default 15)
EOF
}

case "${1:-}" in
    --once)
        log "mode --once : sowebot puis synchronisation complète"
        status=0
        run_sowebot || status=1
        run_sync || status=1
        if (( status == 0 )); then
            log "mode --once terminé"
        else
            log "mode --once terminé avec erreur(s)"
        fi
        exit "$status"
        ;;
    -h|--help|help)
        usage
        exit 0
        ;;
    "")
        ;;
    *)
        log "option inconnue : $1"
        usage >&2
        exit 2
        ;;
esac

trap 'log "arrêt demandé"; exit 0' INT TERM

log "démarrage : sowebot toutes les ${SOWEBOT_INTERVAL_SECONDS}s, autres modules toutes les ${SYNC_INTERVAL_SECONDS}s"
last_sowebot=0
last_sync=0

while true; do
    now="$(date +%s)"
    if (( now - last_sowebot >= SOWEBOT_INTERVAL_SECONDS )); then
        run_sowebot || true
        last_sowebot="$(date +%s)"
    fi
    if (( now - last_sync >= SYNC_INTERVAL_SECONDS )); then
        run_sync || true
        last_sync="$(date +%s)"
    fi
    sleep "$RUN_LOOP_TICK_SECONDS"
done
