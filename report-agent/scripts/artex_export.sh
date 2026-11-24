#!/usr/bin/env bash
# Pull one ARTEX task as raw JSON over SSH — read-only, nothing installed or
# changed on the ARTEX host (SELECT inside a default_transaction_read_only session).
#
#   scripts/artex_export.sh <task_id> [out.json]
#
# env: ARTEX_SSH (required, user@host), ARTEX_PEM (ssh key path),
#      ARTEX_PG_CONTAINER (default artex-global-postgres-1), ARTEX_PG_USER/DB (artex)
set -euo pipefail
TASK_ID="${1:?usage: artex_export.sh <task_id> [out.json]}"
OUT="${2:-data/artex/task${TASK_ID}_raw.json}"
HOST="${ARTEX_SSH:?set ARTEX_SSH=user@artex-host}"
CONTAINER="${ARTEX_PG_CONTAINER:-artex-global-postgres-1}"
PGU="${ARTEX_PG_USER:-artex}"; PGD="${ARTEX_PG_DB:-artex}"
SSH_OPTS=(-o ConnectTimeout=15)
[ -n "${ARTEX_PEM:-}" ] && SSH_OPTS+=(-i "$ARTEX_PEM")
HERE="$(cd "$(dirname "$0")" && pwd)"

mkdir -p "$(dirname "$OUT")"
ssh "${SSH_OPTS[@]}" "$HOST" \
  "sudo docker exec -i -e PGOPTIONS='-c default_transaction_read_only=on' $CONTAINER \
   psql -U $PGU -d $PGD -At -v ON_ERROR_STOP=1 -v task_id=$TASK_ID" \
  < "$HERE/artex_export.sql" > "$OUT"
echo "exported task $TASK_ID -> $OUT ($(wc -c < "$OUT") bytes)"
