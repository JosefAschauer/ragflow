#!/usr/bin/env bash
# P7d probe on lab MySQL scratch tables: does session B's first append on dataset B wait for an open session A on dataset A?
set -u
C=ragflow-go-stack-mysql-go-1
q() { timeout -k 2 30 docker exec -i $C sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go -N' ; }
setup() {
q <<SQL
DROP TABLE IF EXISTS u7a_probe_kc; DROP TABLE IF EXISTS u7a_probe_bl;
CREATE TABLE u7a_probe_kc (dataset_id varchar(64) PRIMARY KEY, last_queue_position bigint NOT NULL DEFAULT 0) ENGINE=InnoDB;
CREATE TABLE u7a_probe_bl (dataset_id varchar(64) NOT NULL, doc_id varchar(64) NOT NULL, queue_position bigint NOT NULL, KEY idx_ds_pos (dataset_id, queue_position)) ENGINE=InnoDB;
INSERT INTO u7a_probe_kc VALUES ('A',0),('B',0);
SQL
}
run() { # $1 = mode (counter|lockmax), $2 = first dataset, $3 = second
  local mode=$1 a=$2 b=$3 alloc
  setup
  if [ "$mode" = lockmax ]; then alloc_a="SELECT COALESCE(MAX(queue_position),0) FROM u7a_probe_bl WHERE dataset_id='$a' FOR UPDATE;"; alloc_b="SELECT COALESCE(MAX(queue_position),0) FROM u7a_probe_bl WHERE dataset_id='$b' FOR UPDATE;"
  else alloc_a=""; alloc_b=""; fi
  ( q <<SQL
BEGIN; SELECT * FROM u7a_probe_kc WHERE dataset_id='$a' FOR UPDATE; $alloc_a
INSERT INTO u7a_probe_bl VALUES ('$a','d1',1); UPDATE u7a_probe_kc SET last_queue_position=1 WHERE dataset_id='$a';
DO SLEEP(6); COMMIT; SELECT 'A-committed';
SQL
  ) > $SP/p7d_A.out 2>&1 &
  sleep 1.5
  local t0=$(date +%s.%N)
  out=$(q 2>&1 <<SQL
SET SESSION innodb_lock_wait_timeout=3; BEGIN; SELECT * FROM u7a_probe_kc WHERE dataset_id='$b' FOR UPDATE; $alloc_b
INSERT INTO u7a_probe_bl VALUES ('$b','d1',1); UPDATE u7a_probe_kc SET last_queue_position=1 WHERE dataset_id='$b'; COMMIT; SELECT 'B-committed';
SQL
)
  local t1=$(date +%s.%N)
  wait
  echo "mode=$mode first=$a second=$b  B: $(echo "$out" | tr '\n' ' ' | cut -c1-160) (B took $(awk -v a="$t0" -v b="$t1" 'BEGIN{printf "%.2f", b-a}')s); A: $(tr '\n' ' ' < $SP/p7d_A.out | cut -c1-80)"
}
# F1 (Astra r1 on U7a, added for the U7b brief): session A runs EnqueueTx(OnlyIfScheduled)'s locking read on a
# MISSING row 'B' (rows 'A' and 'C' exist) and holds its tx open; session B then inserts a first row, the shape of
# EnsureScheduled (INSERT ... ON DUPLICATE KEY UPDATE pk=pk). $1 = the id B inserts. Expect: an id inside the gap
# (A, C) waits until A commits (here 1205 after B's 3 s lock wait); an id above 'C' commits at once.
gap() {
  local ins=$1
  setup
  q <<<"DELETE FROM u7a_probe_kc WHERE dataset_id='B'; INSERT INTO u7a_probe_kc VALUES ('C',0);"
  ( q <<SQL
BEGIN; SELECT * FROM u7a_probe_kc WHERE dataset_id='B' FOR UPDATE; DO SLEEP(6); COMMIT; SELECT 'A-committed';
SQL
  ) > "$SP/p7d_gapA.out" 2>&1 &
  sleep 1.5
  local t0=$(date +%s.%N)
  out=$(q 2>&1 <<SQL
SET SESSION innodb_lock_wait_timeout=3; INSERT INTO u7a_probe_kc VALUES ('$ins',0) ON DUPLICATE KEY UPDATE dataset_id=dataset_id; SELECT 'B-inserted';
SQL
)
  local t1=$(date +%s.%N)
  wait
  echo "mode=gap missing=B insert=$ins  B: $(echo "$out" | tr '\n' ' ' | cut -c1-160) (B took $(awk -v a="$t0" -v b="$t1" 'BEGIN{printf "%.2f", b-a}')s); A: $(tr '\n' ' ' < "$SP/p7d_gapA.out" | cut -c1-80)"
}
SP=${SP:-/tmp/claude-1000/s/401308500078/scratchpad}; mkdir -p "$SP"
case "${1:-all}" in
gap) gap Bb; gap D ;;
*) run counter A B; run counter B A; run lockmax A B; run lockmax B A; gap Bb; gap D ;;
esac
q <<<"DROP TABLE IF EXISTS u7a_probe_kc; DROP TABLE IF EXISTS u7a_probe_bl;"; echo dropped
