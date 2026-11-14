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
# --lab-services (opt-in) gives the run a throwaway MySQL database in the lab MySQL and a throwaway Qdrant.
# The test container joins two internal networks and nothing else (never rf_ragflow-network, never a
# production container): a per-run network forktest_<runid> (created and removed by the run) and the lab
# network ragflow-go-lab_qdrant-go-private, which it needs for MySQL only.
# What it touches:
#   - lab MySQL (ragflow-go-stack-mysql-go-1): as root via `docker exec` (root password read inside the container
#     from $MYSQL_ROOT_PASSWORD_FILE), creates the database forktest_<runid> and a user of the same name whose only
#     grant is ALL on that database (`_` escaped in the grant, so no other name matches); the run creates the fork
#     schema there (api.db.db_models.init_database_tables, as api/ragflow_server.py does at start). Nothing is
#     granted on, read from or written to the lab database ragflow_go.
#   - Qdrant: DOC_ENGINE=qdrant, so that `settings.init_settings()` (run by importing api.apps) builds a Qdrant
#     connection instead of the Elasticsearch default. It points at a per-run container forktest_<runid>_qdrant
#     (the image qdrant-go uses, pulled never, no published port, storage on tmpfs, on the per-run network only,
#     alias forktest-qdrant). The live lab Qdrant qdrant-go stays reachable by name on the lab network, but the
#     config names the throwaway one explicitly, so nothing points at qdrant-go.
#   - MinIO: the config names an unresolvable host (forktest-no-minio) with denied credentials; init_settings only
#     constructs the client. kvrocks: not configured (`redis: {}`); RAGFLOW_SECRET_KEY is a per-run dummy so that
#     the app secret never comes from Redis.
#   - Still reachable on the lab network, and named by nothing in the config: kvrocks, MinIO, NATS, qdrant-go and
#     the lab app containers (api, ingestor). A test that connects to one of them by its container name would
#     reach it.
# An EXIT trap (INT and TERM lead to it) drops only what the run created: the database and user, the Qdrant
# container and the per-run network. A failed cleanup after a green run exits 3 and says what was not removed.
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
  qdrant_image=qdrant/qdrant@sha256:057ee3a8da769fe7310dd3537b4dc7583bf87a95ce8ac43c0af5a46bc580d1fc
  [ "$(docker network inspect -f '{{.Internal}}' "$lab_net")" = true ] || { echo "refused: $lab_net is not an internal network" >&2; exit 2; }
  # MySQL user names are at most 32 characters: forktest_ + 14 + _ + pid
  FT_DB="forktest_$(date -u +%Y%m%d%H%M%S)_$$"
  [[ "$FT_DB" =~ ^forktest_[0-9_]+$ && ${#FT_DB} -le 32 ]] || { echo "refused: run id $FT_DB" >&2; exit 2; }
  run_net=$FT_DB
  qdrant_ctr=${FT_DB}_qdrant
  FT_DB_PASSWORD=$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')
  RAGFLOW_SECRET_KEY=$(od -An -tx1 -N32 /dev/urandom | tr -d ' \n')
  export FT_DB FT_DB_PASSWORD RAGFLOW_SECRET_KEY
  lab_sql() {  # SQL on stdin, as root inside the MySQL container; no password on any command line
    docker exec -i "$mysql_ctr" sh -c 'MYSQL_PWD=$(cat "$MYSQL_ROOT_PASSWORD_FILE") exec mysql -uroot --batch'
  }
  created_db=0 created_user=0 created_net=0 created_qdrant=0
  cleanup() {
    local rc=$? failed=""
    set +e
    # A killed docker client leaves the test container running against the run's resources; stop it first.
    docker rm -f "${FT_DB}_run" > /dev/null 2>&1
    if [ "$created_qdrant" = 1 ]; then
      docker rm -f "$qdrant_ctr" > /dev/null || failed="$failed container $qdrant_ctr;"
    fi
    if [ "$created_net" = 1 ]; then
      docker network rm "$run_net" > /dev/null || failed="$failed network $run_net;"
    fi
    if [ "$created_user" = 1 ]; then
      printf "DROP USER IF EXISTS '%s'@'%%';\n" "$FT_DB" | lab_sql || failed="$failed user $FT_DB;"
    fi
    if [ "$created_db" = 1 ]; then
      printf "DROP DATABASE IF EXISTS \`%s\`;\n" "$FT_DB" | lab_sql || failed="$failed database $FT_DB;"
    fi
    if [ -n "$failed" ]; then
      echo "lab services: cleanup FAILED, NOT removed:$failed" >&2
      [ "$rc" = 0 ] && rc=3
    else
      echo "lab services: removed what the run created (database $created_db, user $created_user, network $created_net, qdrant $created_qdrant)"
    fi
    exit "$rc"
  }
  trap cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  printf "CREATE DATABASE \`%s\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;\n" "$FT_DB" | lab_sql
  created_db=1  # ours only once CREATE succeeded; an existing name fails it and stays untouched (same for the user)
  printf "CREATE USER '%s'@'%%' IDENTIFIED BY '%s';\n" "$FT_DB" "$FT_DB_PASSWORD" | lab_sql
  created_user=1
  printf "GRANT ALL PRIVILEGES ON \`%s\`.* TO '%s'@'%%';\nSHOW GRANTS FOR '%s'@'%%';\n" \
    "${FT_DB//_/\\_}" "$FT_DB" "$FT_DB" | lab_sql | awk '{gsub(ENVIRON["FT_DB_PASSWORD"], "<redacted>"); print}'
  docker network create --internal "$run_net" > /dev/null
  created_net=1
  docker create --name "$qdrant_ctr" --pull never --network "$run_net" --network-alias forktest-qdrant \
    --tmpfs /qdrant/storage --tmpfs /qdrant/snapshots --memory 1g "$qdrant_image" > /dev/null
  created_qdrant=1
  docker start "$qdrant_ctr" > /dev/null
  echo "lab services: database $FT_DB, qdrant $qdrant_ctr on $run_net, lab network $lab_net (MySQL)"
  network=(--name "${FT_DB}_run" --network "$run_net" --network "$lab_net" -e FT_LAB=1 -e FT_DB -e FT_DB_PASSWORD -e RAGFLOW_SECRET_KEY
           -e DOC_ENGINE=qdrant)
fi

docker run --rm --init "${network[@]}" --user 0:1000 \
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
  printf "mysql:\n  name: %s\n  host: ragflow-go-stack-mysql-go-1\n  port: 3306\n  user: %s\n  password: \"%s\"\nredis: {}\nqdrant:\n  host: forktest-qdrant\n  http_port: 6333\nminio:\n  host: forktest-no-minio:9000\n  user: denied\n  password: denied\n" \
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
