#!/usr/bin/env bash
# Run Go integration tests (tag `integration`) through go-lab-test.sh against a
# throwaway database in the lab MySQL (ragflow-go-stack-mysql-go-1), following
# vision_sidecar/harness/forktest.sh --lab-services:
#   - as root via `docker exec`, the root password read inside the container
#     from $MYSQL_ROOT_PASSWORD_FILE and never printed, it creates the database
#     <prefix>_<runid> and a user of the same name with ALL on that database
#     only, plus the global PROCESS privilege and SELECT on the
#     performance_schema views data_lock_waits, data_locks and metadata_locks
#     (all read-only: the lock pins see a waiting statement there and in the
#     process list);
#   - the test container joins the internal lab network only and reaches MySQL
#     at its address there; FORKQUERY_TEST_MYSQL_DSN is a server DSN of that
#     user, FORKQUERY_TEST_MYSQL_DB the database (internal/dao/mysqltest);
#   - an EXIT trap removes the test container (by its name), the user and the
#     database. The application database ragflow_go is never named.
# Usage: go-lab-mysql-it.sh [go test flags] <packages>   (env as go-lab-test.sh)
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
mysql_ctr=ragflow-go-stack-mysql-go-1
lab_net=ragflow-go-lab_qdrant-go-private
[ "$(docker network inspect -f '{{.Internal}}' "$lab_net")" = true ] || { echo "refused: $lab_net is not an internal network" >&2; exit 2; }
prefix=${IT_DB_PREFIX:-goit}
IT_DB="${prefix}_$(date -u +%Y%m%d%H%M%S)_$$"
[[ "$IT_DB" =~ ^[a-z0-9]+_[0-9_]+$ && ${#IT_DB} -le 32 && "$IT_DB" != ragflow_go ]] || { echo "refused: run id $IT_DB" >&2; exit 2; }
IT_PW=$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')
mysql_ip=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$lab_net\").IPAddress}}" "$mysql_ctr")
[ -n "$mysql_ip" ] || { echo "refused: $mysql_ctr has no address on $lab_net" >&2; exit 2; }
lab_sql() {  # SQL on stdin, as root inside the MySQL container; no password on any command line
  docker exec -i "$mysql_ctr" sh -c 'MYSQL_PWD=$(cat "$MYSQL_ROOT_PASSWORD_FILE") exec mysql -uroot --batch'
}
created_db=0 created_user=0
cleanup() {
  local rc=$? failed=""
  set +e
  docker rm -f "${IT_DB}_run" > /dev/null 2>&1
  if [ "$created_user" = 1 ]; then
    printf "DROP USER IF EXISTS '%s'@'%%';\n" "$IT_DB" | lab_sql || failed="$failed user $IT_DB;"
  fi
  if [ "$created_db" = 1 ]; then
    printf "DROP DATABASE IF EXISTS \`%s\`;\n" "$IT_DB" | lab_sql || failed="$failed database $IT_DB;"
  fi
  if [ -n "$failed" ]; then
    echo "lab mysql: cleanup FAILED, NOT removed:$failed" >&2
    [ "$rc" = 0 ] && rc=3
  else
    echo "lab mysql: removed what the run created (database $created_db, user $created_user)"
  fi
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
printf "CREATE DATABASE \`%s\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;\n" "$IT_DB" | lab_sql
created_db=1
printf "CREATE USER '%s'@'%%' IDENTIFIED BY '%s';\n" "$IT_DB" "$IT_PW" | lab_sql
created_user=1
printf "GRANT ALL PRIVILEGES ON \`%s\`.* TO '%s'@'%%';\nGRANT PROCESS ON *.* TO '%s'@'%%';\n" \
  "${IT_DB//_/\\_}" "$IT_DB" "$IT_DB" | lab_sql
# Read-only lock views: the lock pins see a waiting statement in
# performance_schema (innodb_trx does not show it to this user).
for view in data_lock_waits data_locks metadata_locks; do
  printf "GRANT SELECT ON performance_schema.%s TO '%s'@'%%';\n" "$view" "$IT_DB" | lab_sql
done
printf "SHOW GRANTS FOR '%s'@'%%';\n" "$IT_DB" | lab_sql | awk -v pw="$IT_PW" '{gsub(pw, "<redacted>"); print}'
echo "lab mysql: database $IT_DB at $mysql_ip on $lab_net"
export FORKQUERY_TEST_MYSQL_DSN="$IT_DB:$IT_PW@tcp($mysql_ip:3306)/"
export FORKQUERY_TEST_MYSQL_DB="$IT_DB"
export GO_LAB_TEST_NETWORK="$lab_net"
export BUILDER_EXTRA="--name ${IT_DB}_run -e FORKQUERY_TEST_MYSQL_DSN -e FORKQUERY_TEST_MYSQL_DB -e RAGFLOW_GO_TAGS=integration ${BUILDER_EXTRA:-}"
# Not exec: the trap must run after the tests. -p 1: the packages share the
# one database, and every test drops all its tables (internal/dao/mysqltest).
bash "$REPO/docker/go-lab-test.sh" -p 1 "$@"
