#!/usr/bin/env bash
# The §4.2 test run of a per-file vendor update (vendor_per_file_commit_design.md): the vendored fork's
# pytest modules, named files only, in the lab image, on a writable scratch copy of the vendor tree.
#
#   forktest.sh [--lab-services] <sidecar dir> <vendor-relative test file>...
#     <sidecar dir>  a vision_sidecar checkout (mounted read-only at /sidecar; its vendor/ is copied to /tmp/v)
#     test files     the `tests_required` list of the update's output, e.g. test/unit_test/rag/utils/test_x.py
#
# Environment: LAB_RUNTIME (default <repo of the sidecar>/.runtime/vision; a worktree has none, set it to the
# main checkout's), LAB_IMAGE (default ragflow-go-lab-app:local). Prints per file `collected N` and then pytest's
# run; exits non-zero when a file collects nothing or does not exist, on a collection error, or when any test
# fails.
#
# Default: no network, no lab service: the fork's config points at an unreachable MySQL.
#
# --lab-services (opt-in) attaches the run container to the internal lab network
# ragflow-go-lab_qdrant-go-private and nothing else (never rf_ragflow-network, never a production container).
# What it touches:
#   - lab MySQL (ragflow-go-stack-mysql-go-1): as root via `docker exec` (root password read inside the container
#     from $MYSQL_ROOT_PASSWORD_FILE), creates the database forktest_<runid> and a user of the same name whose only
#     grant is ALL on that database; the run creates the fork schema there (api.db.db_models.init_database_tables,
#     as api/ragflow_server.py does at start). An EXIT trap drops the database and the user, also on failure.
#     Nothing is granted on, read from or written to the lab database ragflow_go.
#   - lab Qdrant (qdrant-go:6333): DOC_ENGINE=qdrant, the lab's doc engine, so that `settings.init_settings()`
#     (run by importing api.apps) builds a Qdrant connection instead of the Elasticsearch default; its start-up
#     health check lists the collections (read-only). No collection is created by the harness.
#   - lab MinIO: named in the config with denied credentials only; init_settings constructs the client, which
#     does not connect. No bucket is created or read.
#   - kvrocks: not configured (`redis: {}`); RAGFLOW_SECRET_KEY is set to a per-run dummy so that the app secret
#     never comes from Redis.
set -euo pipefail
lab=0
if [ "${1:-}" = --lab-services ]; then lab=1; shift; fi
sidecar=$(readlink -f "${1:?sidecar dir}")
shift
[ "$#" -gt 0 ] || { echo "usage: forktest.sh [--lab-services] <sidecar dir> <vendor-relative test file>..." >&2; exit 2; }
for name in "$@"; do
  [ -f "$sidecar/vendor/$name" ] || { echo "refused: $name is not a vendored file (named files only, never a directory)" >&2; exit 2; }
done
runtime=${LAB_RUNTIME:-$(dirname "$sidecar")/.runtime/vision}
[ -d "$runtime/python" ] || { echo "refused: no lab runtime at $runtime (set LAB_RUNTIME)" >&2; exit 2; }

network=(--network none)
if [ "$lab" = 1 ]; then
  lab_net=ragflow-go-lab_qdrant-go-private
  mysql_ctr=ragflow-go-stack-mysql-go-1
  [ "$(docker network inspect -f '{{.Internal}}' "$lab_net")" = true ] || { echo "refused: $lab_net is not an internal network" >&2; exit 2; }
  # MySQL user names are at most 32 characters: forktest_ + 14 + _ + pid
  FT_DB="forktest_$(date -u +%Y%m%d%H%M%S)_$$"
  [[ "$FT_DB" =~ ^forktest_[0-9_]+$ && ${#FT_DB} -le 32 ]] || { echo "refused: run id $FT_DB" >&2; exit 2; }
  FT_DB_PASSWORD=$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')
  RAGFLOW_SECRET_KEY=$(od -An -tx1 -N32 /dev/urandom | tr -d ' \n')
  export FT_DB FT_DB_PASSWORD RAGFLOW_SECRET_KEY
  lab_sql() {  # SQL on stdin, as root inside the MySQL container; no password on any command line
    docker exec -i "$mysql_ctr" sh -c 'MYSQL_PWD=$(cat "$MYSQL_ROOT_PASSWORD_FILE") exec mysql -uroot --batch'
  }
  cleanup() {
    local rc=$?
    set +e
    printf "DROP DATABASE IF EXISTS \`%s\`;\nDROP USER IF EXISTS '%s'@'%%';\n" "$FT_DB" "$FT_DB" | lab_sql
    echo "lab services: dropped database and user $FT_DB (cleanup exit $?)"
    exit "$rc"
  }
  trap cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  printf "CREATE DATABASE \`%s\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;\nCREATE USER '%s'@'%%' IDENTIFIED BY '%s';\nGRANT ALL PRIVILEGES ON \`%s\`.* TO '%s'@'%%';\nSHOW GRANTS FOR '%s'@'%%';\n" \
    "$FT_DB" "$FT_DB" "$FT_DB_PASSWORD" "$FT_DB" "$FT_DB" "$FT_DB" | lab_sql | awk '{gsub(ENVIRON["FT_DB_PASSWORD"], "<redacted>"); print}'
  echo "lab services: network $lab_net, database $FT_DB"
  network=(--network "$lab_net" -e FT_LAB=1 -e FT_DB -e FT_DB_PASSWORD -e RAGFLOW_SECRET_KEY -e DOC_ENGINE=qdrant)
fi

docker run --rm "${network[@]}" --user 0:1000 \
  -v "$sidecar:/sidecar:ro" \
  -v "$runtime/python:/lab-python:ro" \
  -v "$runtime/site-packages:/lab-python/lib/python3.13/site-packages:ro" \
  -v "$runtime/assets:/lab-assets:ro" \
  -v "$runtime/nltk-data:/lab-assets/ragflow_deps/nltk_data:ro" \
  -v "$runtime/rag-res:/lab-assets/rag/res:ro" \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp:exec -w /tmp -e PYTHONDONTWRITEBYTECODE=1 \
  -e HOME=/tmp -e RAG_PROJECT_BASE=/lab-assets -e NLTK_DATA=/lab-assets/ragflow_deps/nltk_data \
  --entrypoint /bin/sh "${LAB_IMAGE:-ragflow-go-lab-app:local}" -c '
set -e
cp -r /sidecar/vendor /tmp/v
if [ "${FT_LAB:-0}" = 1 ]; then
  printf "mysql:\n  name: %s\n  host: ragflow-go-stack-mysql-go-1\n  port: 3306\n  user: %s\n  password: \"%s\"\nredis: {}\nqdrant:\n  host: qdrant-go\n  http_port: 6333\nminio:\n  host: ragflow-go-stack-minio-go-1:9000\n  user: denied\n  password: denied\n" \
    "$FT_DB" "$FT_DB" "$FT_DB_PASSWORD" > /tmp/sc.yaml
else
  printf "mysql:\n  name: isolated\n  host: 127.0.0.1\n  port: 1\n  user: denied\n  password: \"\"\nredis: {}\n" > /tmp/sc.yaml
fi
cd /tmp/v
export RAGFLOW_CONFIG=/tmp/sc.yaml
if [ "${FT_LAB:-0}" = 1 ]; then
  /lab-python/bin/python -B -c "from api.db.db_models import init_database_tables as i; i()" > /tmp/schema.log 2>&1 \
    || { tail -n 40 /tmp/schema.log; echo "schema creation failed"; exit 4; }
  echo "lab services: fork schema created in $FT_DB"
fi
pytest="/lab-python/bin/python -B -m pytest -p no:cacheprovider --color=no"
# node ids, one per line: the fork'"'"'s addopts carry -v, which would turn -q into the tree listing
$pytest --collect-only -o addopts= -q "$@" > /tmp/collected.txt || { cat /tmp/collected.txt; echo "collection failed"; exit 4; }
empty=0
for name in "$@"; do
  n=$(grep -c "^$name::" /tmp/collected.txt || true)
  echo "collected $n $name"
  [ "$n" -gt 0 ] || empty=1
done
[ "$empty" = 0 ] || { echo "a named file collected nothing"; exit 4; }
$pytest -q -rfE "$@"
' sh "$@"
