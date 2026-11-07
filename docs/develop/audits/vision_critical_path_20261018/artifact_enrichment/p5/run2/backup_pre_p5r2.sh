#!/usr/bin/env bash
# P5 run 2 A0 backups (*_pre_p5r2) at one quiescent point: ingestor stopped, no active task.
# Same set as run 1 (timeline.txt): MySQL dump, live config, the three Qdrant collection snapshots
# (downloaded, size + sha256 checked against Qdrant's), and a copy of TCM's MinIO prefix.
set -uo pipefail
B=/home/jo/rf/ragflow-go-lab/backups; TAG=20261107_pre_p5r2
TCM=415b04a62bad11f1b4cf95d41b044d0b; TEN=18ae692a25c011f0b40b0242ac140007
LOG=${1:?timeline file}
ts() { date -u +%FT%TZ; }
MY() { timeout 60 docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go -N'; }
QD() { timeout 1800 docker exec -i ragflow-go-app-api-1 curl -sS -m 1700 "$@"; }

echo "$(ts) stop ingestor" >> "$LOG"
timeout 240 docker stop -t 180 ragflow-go-app-ingestor-1 >> "$LOG" 2>&1 || { echo "$(ts) ABORT ingestor stop failed" >> "$LOG"; exit 1; }
active=$(MY <<<"select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')")
enrich=$(MY <<<"select count(*) from task where task_type='artifact_enrichment' and progress>=0 and progress<1")
echo "active=$active enrich_rows=$enrich" >> "$LOG"
[ "$active" = 0 ] && [ "$enrich" = 0 ] || { echo "$(ts) ABORT not quiescent" >> "$LOG"; exit 1; }

cp -a /home/jo/rf/config_go/service_conf.go-lab.yaml "$B/service_conf.go-lab.yaml.$TAG" 2>>"$LOG" \
  && echo "config md5 $(md5sum < "$B/service_conf.go-lab.yaml.$TAG" | cut -c1-32)" >> "$LOG"

timeout 1800 docker exec ragflow-go-stack-mysql-go-1 sh -c \
  'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysqldump -ugolab --single-transaction --no-tablespaces --routines ragflow_go' \
  | gzip > "$B/ragflow_go_$TAG.sql.gz"
echo "$(ts) mysql dump rc=${PIPESTATUS[0]} tail: $(zcat "$B/ragflow_go_$TAG.sql.gz" | tail -1)" >> "$LOG"

mkdir -p "$B/qdrant_$TAG"
for c in "ragflow_doc_meta_$TEN" "ragflow_$TEN" "ragflow_${TEN}_${TCM}_vision"; do
  name=$(QD -X POST "http://qdrant-go:6333/collections/$c/snapshots?wait=true" | jq -r '.result.name')
  echo "$c snapshot $name" >> "$LOG"
  [ -n "$name" ] && [ "$name" != null ] || { echo "$(ts) ABORT snapshot $c" >> "$LOG"; exit 1; }
  QD "http://qdrant-go:6333/collections/$c/snapshots/$name" > "$B/qdrant_$TAG/$name"
  meta=$(QD "http://qdrant-go:6333/collections/$c/snapshots" | jq -r --arg n "$name" '.result[]|select(.name==$n)|"\(.size) \(.checksum)"')
  echo "  server $meta local $(stat -c %s "$B/qdrant_$TAG/$name") $(sha256sum "$B/qdrant_$TAG/$name" | cut -d' ' -f1)" >> "$LOG"
done

src=/home/jo/rf/ragflow-go-lab/minio/ragflow-go/$TCM; dst=$B/minio_$TAG/ragflow-go
mkdir -p "$dst" && cp -a "$src" "$dst/"
echo "src $(find "$src" -type f | wc -l) files $(du -sb "$src" | cut -f1) B; dst $(find "$dst/$TCM" -type f | wc -l) files $(du -sb "$dst/$TCM" | cut -f1) B" >> "$LOG"
echo "$(ts) backups done; ingestor left stopped" >> "$LOG"
