#!/usr/bin/env bash
# RC-767 hold sampler (plan V7). Read-only: one root MySQL session in the lab mysql container reads
# performance_schema.data_locks joined to information_schema.innodb_trx every PERIOD seconds and prints every granted
# X record lock on knowledge_compile_docs with its transaction's start time, plus one tick line per sample.
# Usage: v7_sampler.sh <out.tsv> <seconds> [period]   then: v7_holds.py <out.tsv>
set -uo pipefail
OUT=$1; DUR=$2; PERIOD=${3:-0.1}
N=$(python3 -c "import sys;print(int(float(sys.argv[1])/float(sys.argv[2])))" "$DUR" "$PERIOD")
Q="SELECT 'tick', NOW(3); SELECT 'lock', NOW(3), t.trx_id, t.trx_mysql_thread_id, t.trx_started, l.LOCK_DATA, l.LOCK_MODE, t.trx_rows_modified, IFNULL(REPLACE(LEFT(t.trx_query,80),'\\t',' '),'-') FROM performance_schema.data_locks l JOIN information_schema.innodb_trx t ON t.trx_id = l.ENGINE_TRANSACTION_ID WHERE l.OBJECT_SCHEMA='ragflow_go' AND l.OBJECT_NAME='knowledge_compile_docs' AND l.LOCK_TYPE='RECORD' AND l.LOCK_STATUS='GRANTED' AND l.LOCK_MODE LIKE 'X%'; DO SLEEP($PERIOD);"
{ for _ in $(seq 1 "$N"); do echo "$Q"; done; } \
  | timeout -k 5 $((${DUR%.*} + 60)) docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'mysql -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" -N -B 2>/dev/null' > "$OUT"
echo "sampler exit=$? ticks=$(grep -c '^tick' "$OUT") lock_rows=$(grep -c '^lock' "$OUT")"
