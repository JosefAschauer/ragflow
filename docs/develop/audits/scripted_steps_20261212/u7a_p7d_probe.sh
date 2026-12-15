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
  ) > /tmp/claude-1000/s/961340109779/scratchpad/p7d_A.out 2>&1 &
  sleep 1.5
  local t0=$(date +%s.%N)
  out=$(q 2>&1 <<SQL
SET SESSION innodb_lock_wait_timeout=3; BEGIN; SELECT * FROM u7a_probe_kc WHERE dataset_id='$b' FOR UPDATE; $alloc_b
INSERT INTO u7a_probe_bl VALUES ('$b','d1',1); UPDATE u7a_probe_kc SET last_queue_position=1 WHERE dataset_id='$b'; COMMIT; SELECT 'B-committed';
SQL
)
  local t1=$(date +%s.%N)
  wait
  echo "mode=$mode first=$a second=$b  B: $(echo "$out" | tr '\n' ' ' | cut -c1-160) (B took $(echo "$t1 - $t0" | bc | cut -c1-4)s); A: $(tr '\n' ' ' < /tmp/claude-1000/s/961340109779/scratchpad/p7d_A.out | cut -c1-80)"
}
run counter A B; run counter B A; run lockmax A B; run lockmax B A
q <<<"DROP TABLE IF EXISTS u7a_probe_kc; DROP TABLE IF EXISTS u7a_probe_bl;"; echo dropped
