#!/usr/bin/env bash
# Generate a report for an ARTEX task, on the ARTEX EC2 host.
# Runs report-agent as a throwaway container on ARTEX's docker network and reads
# ARTEX's Postgres in a READ-ONLY session. Nothing in ~/artex-global is changed.
#
#   ./artex-report.sh <task_id> [extra cli args...]
#   ./artex-report.sh 9                       # LLM-refined, Korean
#   ./artex-report.sh 9 --artex-direct        # no LLM, 1:1 mapping
#   ./artex-report.sh 9 --lang en
#   REPORT_CLIENT="ACME" ./artex-report.sh 9
#   CAPTURE_AUTH=~/secrets/lab.json ./artex-report.sh 16 --capture   # + evidence screenshots
#
# --capture uses the Playwright image (REPORT_CAPTURE_IMAGE, report-agent:artex-capture),
# caps the container at 1.5 GB RAM, and mounts CAPTURE_AUTH (test-account JSON) read-only.
# Screenshots are kept next to the report in out/<name>_shots/ (evidence; never deleted by the agent).
#
# env: ARTEX_DIR (~/artex-global), ARTEX_NETWORK (artex-global_default),
#      ARTEX_LLM_PROFILE (2 = ARTEX's OpenAI profile), REPORT_IMAGE (report-agent:artex)
set -euo pipefail
TASK_ID="${1:?usage: artex-report.sh <task_id> [cli args...]}"; shift
ROOT="$(cd "$(dirname "$0")/.." && pwd)"          # ~/report-agent
ARTEX_DIR="${ARTEX_DIR:-$HOME/artex-global}"
NETWORK="${ARTEX_NETWORK:-artex-global_default}"
IMAGE="${REPORT_IMAGE:-report-agent:artex}"
DOCKER="${DOCKER:-sudo docker}"                    # run this script WITHOUT sudo
OUT_DIR="$ROOT/out"; mkdir -p "$OUT_DIR"

# DB credentials: read (never written) from ARTEX's .env, falling back to compose defaults
envval() { sed -n "s/^$1=//p" "$ARTEX_DIR/.env" 2>/dev/null | tail -1 | tr -d '"'"'"; }
PGU="$(envval POSTGRES_USER)"; PGU="${PGU:-artex}"
PGD="$(envval POSTGRES_DB)";   PGD="${PGD:-artex}"
PGP="$(envval POSTGRES_PASSWORD)"; PGP="${PGP:-artex}"

STAMP="$(date +%Y%m%d_%H%M%S)"
MODE=llm; CAP=0
for a in "$@"; do
  [ "$a" = "--artex-direct" ] && MODE=direct
  [ "$a" = "--capture" ] && CAP=1
done
EXTRA=()
if [ "$CAP" = 1 ]; then
  IMAGE="${REPORT_CAPTURE_IMAGE:-report-agent:artex-capture}"
  EXTRA+=(--memory 1.5g --shm-size 256m)
  if [ -n "${CAPTURE_AUTH:-}" ]; then
    [ -r "$CAPTURE_AUTH" ] || { echo "CAPTURE_AUTH not readable: $CAPTURE_AUTH" >&2; exit 1; }
    EXTRA+=(-v "$(readlink -f "$CAPTURE_AUTH"):/run/capture-auth.json:ro")
    set -- "$@" --capture-auth /run/capture-auth.json
  fi
fi
NAME="artex_task${TASK_ID}_${STAMP}_${MODE}"
TPL=(); [ -d "$ROOT/templates" ] && TPL=(-v "$ROOT/templates:/app/templates:ro")

$DOCKER run --rm --network "$NETWORK" --user "$(id -u):$(id -g)" \
  -e ARTEX_PGHOST=postgres -e ARTEX_PGPORT=5432 \
  -e ARTEX_PGUSER="$PGU" -e ARTEX_PGPASSWORD="$PGP" -e ARTEX_PGDATABASE="$PGD" \
  -e ARTEX_LLM_PROFILE="${ARTEX_LLM_PROFILE:-2}" \
  -e REPORT_CLIENT="${REPORT_CLIENT:-}" -e REPORT_PROJECT_CODE="${REPORT_PROJECT_CODE:-}" \
  -v "$OUT_DIR:/out" "${TPL[@]}" "${EXTRA[@]}" \
  "$IMAGE" --artex-task "$TASK_ID" \
  --output "/out/$NAME.docx" --findings-out "/out/$NAME.json" "$@"
echo "report: $OUT_DIR/$NAME.docx"
