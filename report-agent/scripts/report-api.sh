#!/usr/bin/env bash
# Start the report API container on the ARTEX EC2 host (run WITHOUT sudo; docker is called via sudo).
#
#   ./scripts/report-api.sh           # start (or replace) report-agent-api
#   ./scripts/report-api.sh status    # health + last log lines
#
# - Joins ARTEX's docker network only; NO host port is published. ARTEX reaches it at
#   http://report-agent-api:8790 (container name = DNS name on that network).
# - Reads ARTEX's Postgres read-only (same credentials lookup as artex-report.sh). Nothing in
#   ~/artex-global is changed.
# - Nothing is deleted: a running old container is stopped and RENAMED to
#   report-agent-api.prev-<stamp> (rollback = stop the new one, start the old one).
#
# Files under ~/report-agent:
#   secrets/api_token        shared token for ARTEX's HTTP tools (created on first run, mode 600)
#   secrets/accounts/*.json  test accounts for screenshots (name = the chat "account" option)
#   api.env                  optional: REPORT_S3_BUCKET, AWS_REGION, REPORT_S3_GROUP, REPORT_S3_LINK_SECONDS
#   out/jobs/<job>/          docx, findings.json, shots/, log.txt per request (kept)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ARTEX_DIR="${ARTEX_DIR:-$HOME/artex-global}"
NETWORK="${ARTEX_NETWORK:-artex-global_default}"
IMAGE="${REPORT_API_IMAGE:-report-agent:artex-api}"
NAME="${REPORT_API_NAME:-report-agent-api}"
DOCKER="${DOCKER:-sudo docker}"

if [ "${1:-}" = "status" ]; then
  $DOCKER ps -a --filter "name=^${NAME}" --format '{{.Names}}  {{.Status}}'
  $DOCKER run --rm --network "$NETWORK" --entrypoint python "$IMAGE" -c \
    "import urllib.request;print(urllib.request.urlopen('http://$NAME:8790/health',timeout=5).read().decode())" || true
  $DOCKER logs --tail 20 "$NAME" 2>&1 || true
  exit 0
fi

mkdir -p "$ROOT/out/jobs" "$ROOT/secrets/accounts"
chmod 700 "$ROOT/secrets"
if [ ! -s "$ROOT/secrets/api_token" ]; then
  ( umask 077; head -c 32 /dev/urandom | base64 | tr -d '/+=\n' > "$ROOT/secrets/api_token" )
  echo "created $ROOT/secrets/api_token (put this value in the ARTEX tools' X-Report-Token header)"
fi

envval() { sed -n "s/^$1=//p" "$ARTEX_DIR/.env" 2>/dev/null | tail -1 | tr -d '"'"'"; }
PGU="$(envval POSTGRES_USER)"; PGU="${PGU:-artex}"
PGD="$(envval POSTGRES_DB)";   PGD="${PGD:-artex}"
PGP="$(envval POSTGRES_PASSWORD)"; PGP="${PGP:-artex}"

if $DOCKER ps -a --format '{{.Names}}' | grep -qx "$NAME"; then
  OLD="$NAME.prev-$(date +%Y%m%d_%H%M%S)"
  $DOCKER stop "$NAME" >/dev/null || true
  $DOCKER rename "$NAME" "$OLD"
  echo "previous container kept as $OLD (stopped)"
fi

ENVFILE=(); [ -f "$ROOT/api.env" ] && ENVFILE=(--env-file "$ROOT/api.env")
TPL=(); [ -d "$ROOT/templates" ] && TPL=(-v "$ROOT/templates:/app/templates:ro")

$DOCKER run -d --name "$NAME" --network "$NETWORK" --restart unless-stopped \
  --memory 2g --shm-size 256m --user "$(id -u):$(id -g)" \
  -e ARTEX_PGHOST=postgres -e ARTEX_PGPORT=5432 \
  -e ARTEX_PGUSER="$PGU" -e ARTEX_PGPASSWORD="$PGP" -e ARTEX_PGDATABASE="$PGD" \
  -e ARTEX_LLM_PROFILE="${ARTEX_LLM_PROFILE:-2}" \
  -e REPORT_API_TOKEN_FILE=/run/secrets/api_token \
  -e REPORT_JOBS_DIR=/out/jobs -e REPORT_SECRETS_DIR=/secrets \
  -e REPORT_HOST_OUT_DIR="$ROOT/out" \
  "${ENVFILE[@]}" \
  -v "$ROOT/out:/out" \
  -v "$ROOT/secrets/api_token:/run/secrets/api_token:ro" \
  -v "$ROOT/secrets/accounts:/secrets:ro" \
  "${TPL[@]}" \
  "$IMAGE" >/dev/null
echo "started $NAME on $NETWORK (no published port) — check: $0 status"
