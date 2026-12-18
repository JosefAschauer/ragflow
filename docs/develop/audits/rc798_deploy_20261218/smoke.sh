#!/usr/bin/env bash
# RC-798 post-deploy smoke (copy of rc736_smoke.sh, own scratchpad): one retrieval per test dataset, the three RC-736 routes on a fork document, log scan.
# Token read from the file, never printed. Adapted from the U15 smoke.
set -uo pipefail
S=${S:-/tmp/claude-1000/s/581991911202/scratchpad}; mkdir -p "$S"
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
# call METHOD PATH [BODY] -> writes $S/smoke_out.bin, prints "http time ctype"
call() {
  { _tok; printf '%s\n' "${3:-}"; } | timeout 90 docker exec -i ragflow-go-app-api-1 sh -c '
    read -r T; read -r B
    if [ -n "$B" ]; then printf "%s" "$B" | curl -sS -m 80 -o /tmp/rc736_r.bin -w "%{http_code} %{time_total} %{content_type}" -X '"$1"' -H "Authorization: $T" -H "Content-Type: application/json" --data-binary @- "http://127.0.0.1:9380'"$2"'"
    else curl -sS -m 80 -o /tmp/rc736_r.bin -w "%{http_code} %{time_total} %{content_type}" -X '"$1"' -H "Authorization: $T" "http://127.0.0.1:9380'"$2"'"; fi'
  echo
  timeout 30 docker exec ragflow-go-app-api-1 cat /tmp/rc736_r.bin > "$S/smoke_out.bin"
}
smoke() { # name kb question
  local body; body=$(python3 -I -c 'import json,sys; print(json.dumps({"dataset_ids":[sys.argv[1]],"question":sys.argv[2]}))' "$2" "$3")
  local head; head=$(call POST /api/v1/retrieval "$body")
  python3 -I -c '
import json,sys
d=json.load(open(sys.argv[5])); x=d.get("data") or {}
ch=x.get("chunks") or []; docs={c.get("document_id") for c in ch}
print(sys.argv[1], "("+sys.argv[2]+", "+json.dumps(sys.argv[3])+"): http", sys.argv[4], "; code", d.get("code"), "chunks", len(ch), "docs", len(docs))' "$1" "$2" "$3" "$head" "$S/smoke_out.bin"
}
echo "Retrieval smoke after the RC-798 recreate, $(date -u +%FT%TZ):"
smoke music fb3d6b9e7c4811f1b87fb7e4956d8186 "Welche Wirkung hat Akupunktur?"
smoke Psychology 119fa2d4b2a511f181271de208d4ec14 "What is cognitive dissonance?"
smoke TCM 415b04a62bad11f1b4cf95d41b044d0b "Welche Wirkung hat Akupunktur?"

KB=415b04a62bad11f1b4cf95d41b044d0b; DOC=69f1d25c7e0911f1acc2755379fdd7ca
echo "RC-736 routes on TCM document $DOC:"
head=$(call GET "/api/v1/datasets/$KB/documents/$DOC/chunks?page=1&page_size=30")
IMG=$(python3 -I -c '
import json,sys
d=json.load(open(sys.argv[2])); x=d.get("data") or {}
ch=x.get("chunks") or []
imgs=[c.get("image_id") or c.get("img_id") for c in ch if (c.get("image_id") or c.get("img_id"))]
print("chunk list: http", sys.argv[1], "; code", d.get("code"), "total", x.get("total"), "rows", len(ch), "with image", len(imgs), "first ids", [c.get("id") for c in ch[:3]], file=sys.stderr)
if d.get("code") != 0: print("message:", d.get("message"), file=sys.stderr)
print(imgs[0] if imgs else "")' "$head" "$S/smoke_out.bin")
if [ -n "$IMG" ]; then
  head=$(call GET "/api/v1/documents/$DOC/images/$IMG")
  echo "image (doc route) $IMG: http/time/type $head bytes $(wc -c < "$S/smoke_out.bin") magic $(head -c 4 "$S/smoke_out.bin" | od -An -tx1 | tr -d ' ')"
  head=$(call GET "/api/v1/documents/images/$IMG")
  echo "image (legacy route): http/time/type $head bytes $(wc -c < "$S/smoke_out.bin") magic $(head -c 4 "$S/smoke_out.bin" | od -An -tx1 | tr -d ' ')"
else
  echo "image: no image id on the first page"
fi
head=$(call GET "/api/v1/datasets/$KB/graph")
python3 -I -c '
import json,sys
d=json.load(open(sys.argv[2])); x=d.get("data") or {}
g=(x.get("graph") or {}) if isinstance(x,dict) else {}
print("graph: http", sys.argv[1], "; code", d.get("code"), "nodes", len(g.get("nodes") or []), "edges", len(g.get("edges") or []), "message", d.get("message"))' "$head" "$S/smoke_out.bin"

echo "Log scan (byte drift|traceback|panic) since the recreate, $(date -u +%FT%TZ):"
for s in api ingestor admin; do
  c=ragflow-go-app-$s-1
  L=$(timeout 30 docker logs "$c" 2>&1)
  echo "$s: lines=$(printf '%s\n' "$L" | wc -l) hits=$(printf '%s\n' "$L" | grep -ciE 'byte drift|traceback|panic') restarts=$(timeout 10 docker inspect -f '{{.RestartCount}}' "$c")"
  printf '%s\n' "$L" | grep -iE '\b(warn|error)\b' | awk -F'\t' '{print $2"\t"$4}' | sort | uniq -c | sort -rn | head -12 | sed 's/^/    /'
done
