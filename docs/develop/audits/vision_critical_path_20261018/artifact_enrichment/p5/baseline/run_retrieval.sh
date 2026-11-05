#!/usr/bin/env bash
# P5 retrieval baseline / comparison run (lab only, read-only). Usage: run_retrieval.sh <out-dir>
# One reranked TCM retrieval per question in questions.jsonl (the 3 TCM gold-set questions plus the w2a TCM cases),
# full response saved per question; summary.tsv lists the top 10 (doc, page, scope, similarity).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); OUT=${1:?out dir}; mkdir -p "$OUT"
T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) ;; *) T="Bearer $T";; esac
: > "$OUT/summary.tsv"
while IFS= read -r line; do
  id=$(jq -r .id <<<"$line")
  body=$(jq -c '{question: .q, dataset_ids: ["415b04a62bad11f1b4cf95d41b044d0b"], rerank_id: "jinaai/jina-reranker-m0@default@VLLM"}' <<<"$line")
  { printf '%s\n' "$T"; printf '%s\n' "$body"; } | timeout 320 docker exec -i ragflow-go-app-api-1 sh -c \
    'read -r T; read -r B; printf "%s" "$B" | curl -s -m 300 -H "Authorization: $T" -H "Content-Type: application/json" --data-binary @- http://127.0.0.1:9380/api/v1/retrieval' \
    > "$OUT/$id.json"
  jq -r --arg id "$id" '"\($id)\tcode \(.code)\tchunks \((.data.chunks // []) | length)",
    ((.data.chunks // [])[:10][] | "  \(.document_keyword)\tp\(.page_num)\t\(.vision_scope // .doc_type_kwd // "-")\t\(.similarity)")' \
    "$OUT/$id.json" >> "$OUT/summary.tsv"
done < "$HERE/questions.jsonl"
unset T
grep -c 'code 0' "$OUT/summary.tsv"
