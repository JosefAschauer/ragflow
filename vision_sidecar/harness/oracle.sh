#!/usr/bin/env bash
# Gate V acceptance-3 oracle driver: one recording of the vendored fork's TaskHandler for one range
# against a throwaway store set (docker/compose.gate-v-oracle.yml), then teardown.
#
#   oracle.sh <in dir> <out dir>
#     <in dir>   seed.json, source.pdf, models.json (see oracle_run.py; models.json from prod_models_export.py)
#     <out dir>  evidence and export (created, writable by the runner)
#
# Refuses to start while any lab ingestion task is RUNNING (the Jina runtime is shared with production:
# at most one vision range in flight lab-wide). Reads the lab MySQL read-only; never writes the lab
# stack or production.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
in=$(readlink -f "${1:?in dir}")
out=$(mkdir -p "${2:?out dir}" && readlink -f "$2")
compose=(docker compose -p ragflow-go-oracle -f "$repo/docker/compose.gate-v-oracle.yml" --profile run)

running=$(docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go -N -e "$0"' "SELECT COUNT(*) FROM ingestion_task WHERE status = 'RUNNING'")
if [ "$running" != "0" ]; then
  echo "refused: $running lab ingestion task(s) RUNNING; the shared Jina runtime takes one vision range at a time" >&2
  exit 3
fi
echo "lab ingestion tasks RUNNING: 0 ($(date -u +%FT%TZ))" | tee "$out/preflight.txt"

if python3 -c "import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get('chat_stub') else 1)" "$in/seed.json"; then
  # Gate T: the recording brackets one run of the local chat stub (docker/compose.chat-stub.yml, started separately).
  docker inspect -f '{{.State.Running}}' ragflow-go-chat-stub-chat-stub-1 2>/dev/null | grep -qx true \
    || { echo "refused: the chat stub is not running (docker compose -f docker/compose.chat-stub.yml up -d)" >&2; exit 3; }
  echo "chat stub running ($(date -u +%FT%TZ))" | tee -a "$out/preflight.txt"
fi

secrets=$(mktemp -d "${TMPDIR:-/tmp}/oracle-secrets.XXXXXX")
chmod 750 "$secrets"
for name in oracle-mysql oracle-redis oracle-minio-password; do
  (umask 027; openssl rand -hex 24 > "$secrets/$name")
done
(umask 027; echo "oracle$(openssl rand -hex 6)" > "$secrets/oracle-minio-user")
export ORACLE_SECRETS_DIR=$secrets ORACLE_IN=$in ORACLE_OUT=$out
chmod 777 "$out"
cleanup() {
  "${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
  rm -rf "$secrets"
}
trap cleanup EXIT

"${compose[@]}" up -d oracle-mysql oracle-redis oracle-qdrant oracle-minio
{
  echo "== network"; docker network inspect ragflow-go-oracle_net --format 'internal={{.Internal}} driver={{.Driver}}'
  echo "== containers (published ports must be empty)"
  docker ps --filter label=com.docker.compose.project=ragflow-go-oracle --format '{{.Names}} {{.Image}} ports=[{{.Ports}}]'
  echo "== qdrant version"; docker exec ragflow-go-oracle-oracle-qdrant-1 /qdrant/qdrant --version
} | tee "$out/stack_evidence.txt"

status=0
"${compose[@]}" run --rm runner /sidecar/harness/oracle_run.py /oracle-in/seed.json /oracle-out || status=$?
echo "oracle_run exit status: $status" | tee -a "$out/stack_evidence.txt"
if [ "$status" = 0 ] && [ "${ORACLE_SELFTEST:-0}" = 1 ]; then
  # Self-test of the lab-side dump and the comparison: dump the (still running) throwaway stores through
  # lab_export.py into a second export and compare it with the oracle's own export. Must pass, exactly.
  scope=$(python3 -c "import json,sys; s=json.load(open(sys.argv[1])); print(s['tenant_id'],s['kb_id'],s['doc_id'],s['location'])" "$in/seed.json")
  set -- $scope
  "${compose[@]}" run --rm runner /sidecar/harness/lab_export.py --recording /oracle-out/export --out /oracle-out/selftest-lab \
    --tenant-id "$1" --kb-id "$2" --doc-id "$3" --location "$4" --qdrant-url http://oracle-qdrant:6333 --minio-host oracle-minio:9000 \
    --minio-user-file /run/oracle-secrets/oracle-minio-user --minio-password-file /run/oracle-secrets/oracle-minio-password --bucket ragflow-go
  "${compose[@]}" run --rm runner /sidecar/harness/oracle_compare.py /oracle-out/export /oracle-out/selftest-lab/export \
    --report /oracle-out/selftest-compare.json || status=$?
  echo "self-test compare exit status: $status" | tee -a "$out/stack_evidence.txt"
fi
exit $status
