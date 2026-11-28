#!/usr/bin/env bash
# RC-329 music reparse backups (*_pre_rc329): MySQL dump and the three Qdrant collections the 7 documents live in.
# No ingestion task is active (checked first); the ingestor stays up.
set -uo pipefail
B=/home/jo/rf/ragflow-go-lab/backups; TAG=20261128_pre_rc329
TEN=18ae692a25c011f0b40b0242ac140007; MUSIC=fb3d6b9e7c4811f1b87fb7e4956d8186
LOG=${1:?log file}
ts() { date -u +%FT%TZ; }
MY() { timeout 60 docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go -N'; }
QD() { timeout 1800 docker exec -i ragflow-go-app-api-1 curl -sS -m 1700 "$@"; }
active=$(MY <<<"select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')")
echo "$(ts) active=$active" >> "$LOG"; [ "$active" = 0 ] || { echo "$(ts) ABORT not quiescent" >> "$LOG"; exit 1; }
timeout 1800 docker exec ragflow-go-stack-mysql-go-1 sh -c \
  'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysqldump -ugolab --single-transaction --no-tablespaces --routines ragflow_go' \
  | gzip > "$B/ragflow_go_$TAG.sql.gz"
echo "$(ts) mysql dump rc=${PIPESTATUS[0]} tail: $(zcat "$B/ragflow_go_$TAG.sql.gz" | tail -1)" >> "$LOG"
mkdir -p "$B/qdrant_$TAG"
for c in "ragflow_doc_meta_$TEN" "ragflow_$TEN" "ragflow_${TEN}_${MUSIC}_vision"; do
  name=$(QD -X POST "http://qdrant-go:6333/collections/$c/snapshots?wait=true" | jq -r '.result.name')
  echo "$c snapshot $name" >> "$LOG"
  [ -n "$name" ] && [ "$name" != null ] || { echo "$(ts) ABORT snapshot $c" >> "$LOG"; exit 1; }
  QD "http://qdrant-go:6333/collections/$c/snapshots/$name" > "$B/qdrant_$TAG/$name"
  meta=$(QD "http://qdrant-go:6333/collections/$c/snapshots" | jq -r --arg n "$name" '.result[]|select(.name==$n)|"\(.size) \(.checksum)"')
  echo "  server $meta local $(stat -c %s "$B/qdrant_$TAG/$name") $(sha256sum "$B/qdrant_$TAG/$name" | cut -d' ' -f1)" >> "$LOG"
done
echo "$(ts) backups done" >> "$LOG"
