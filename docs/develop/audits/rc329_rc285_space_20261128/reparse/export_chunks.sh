#!/usr/bin/env bash
# Export the chunk text of the RC-329 reparse documents (same 7 as RC-128) from the lab tenant collection: export_chunks.sh <out.jsonl>
set -euo pipefail
TEN=18ae692a25c011f0b40b0242ac140007
DOCS="2da6d50f6f558afdc8d579ed4f43da8e 73315c2e0193c15c970ac9397160e55f 945666b1cb86259cf1aa2f980f9914ae 989757ea015828b20789a6569a848ff5 a609de79673ac8d3af2478a27b6ba12b ab7cd5ee29cf04ab502b10aff8ffb28c ffd71d1b4004a2587d1f663eaa056081"
: > "$1"
for d in $DOCS; do
  timeout 120 docker exec -i ragflow-go-app-api-1 curl -sS -m 100 -X POST -H 'Content-Type: application/json' \
    "http://qdrant-go:6333/collections/ragflow_$TEN/points/scroll" \
    -d "{\"limit\":5000,\"with_payload\":[\"doc_id\",\"content_with_weight\",\"page_num_int\",\"top_int\"],\"filter\":{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$d\"}}]}}" \
    | jq -c '.result.points[] | .payload' >> "$1"
done
wc -l "$1"
