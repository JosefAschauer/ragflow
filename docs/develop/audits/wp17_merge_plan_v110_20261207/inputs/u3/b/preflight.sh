#!/usr/bin/env bash
# B4 preflight: read-only counts of active lab work; BUILDER_EXTRA env guard.
echo "preflight $(date -Is)"
timeout 30 docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat "$MYSQL_ROOT_PASSWORD_FILE") exec mysql -uroot --batch ragflow_go' <<'SQL'
SELECT 'ingestion_task active' AS what, status, COUNT(*) FROM ingestion_task WHERE status IN ('CREATED','SCHEDULED','RUNNING','STOPPING') GROUP BY status;
SELECT 'task active' AS what, task_type, COUNT(*) FROM task WHERE task_type <> '' AND progress >= 0 AND progress < 1 GROUP BY task_type;
SQL
echo "query rc=$?"
case "${BUILDER_EXTRA:-}" in *QDRANT_CONFORMANCE_*|*RAGFLOW_TEST_KVROCKS_ADDR*|*FORK_VALIDATE_*) echo "env guard FAIL: BUILDER_EXTRA=$BUILDER_EXTRA"; exit 1;; esac
env | grep -E '^(QDRANT_CONFORMANCE_|RAGFLOW_TEST_KVROCKS_ADDR|FORK_VALIDATE_)' && { echo "env guard FAIL (shell env)"; exit 1; }
echo "env guard OK (BUILDER_EXTRA='${BUILDER_EXTRA:-}')"
