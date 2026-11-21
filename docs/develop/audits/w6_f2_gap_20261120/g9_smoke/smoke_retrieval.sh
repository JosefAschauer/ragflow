#!/usr/bin/env bash
# Post-deploy retrieval smoke (lab only, read-only): one /api/v1/retrieval per test dataset, inside the api
# container with the lab account's API token (never printed). Usage: smoke_retrieval.sh <out file>
set -uo pipefail
OUT=${1:?out file}; : > "$OUT"
T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) ;; *) T="Bearer $T";; esac
fails=0
while IFS='|' read -r name ds q; do
  body=$(jq -nc --arg q "$q" --arg ds "$ds" '{question: $q, dataset_ids: [$ds]}')
  s=$(date +%s.%N)
  resp=$({ printf '%s\n' "$T"; printf '%s\n' "$body"; } | timeout 320 docker exec -i ragflow-go-app-api-1 sh -c \
    'read -r T; read -r B; printf "%s" "$B" | curl -s -m 300 -w "\n%{http_code}" -H "Authorization: $T" -H "Content-Type: application/json" --data-binary @- http://127.0.0.1:9380/api/v1/retrieval')
  e=$(date +%s.%N)
  http=$(tail -n1 <<<"$resp"); json=$(sed '$d' <<<"$resp")
  line=$(jq -c --arg n "$name" --argjson h "${http:-0}" --arg s "$(awk -v a="$s" -v b="$e" 'BEGIN{print b-a}')" \
    '{name: $n, http: $h, code: .code, chunks: ((.data.chunks // []) | length), s: ($s | tonumber | . * 10 | round / 10)}' <<<"$json" 2>/dev/null \
    || echo "{\"name\":\"$name\",\"http\":${http:-0},\"parse\":\"failed\"}")
  echo "$line" | tee -a "$OUT"
  jq -e '.http == 200 and .code == 0 and .chunks > 0' <<<"$line" >/dev/null || fails=$((fails + 1))
done <<'EOF'
Psychology|119fa2d4b2a511f181271de208d4ec14|What is the main subject of these texts?
music|fb3d6b9e7c4811f1b87fb7e4956d8186|How should a beginner practise the piano?
TCM|415b04a62bad11f1b4cf95d41b044d0b|Which points are used for headache?
EOF
echo "FAILS=$fails"
exit $((fails > 0))
