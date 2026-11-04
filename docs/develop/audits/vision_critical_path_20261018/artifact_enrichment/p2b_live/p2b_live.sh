#!/usr/bin/env bash
# P2/P2b post-merge live parse (handover R60 step 3). Lab only, throwaway dataset, no LLM stage.
# Accupressure's Potent Points (TCM, 419 images) on a dataset with the TCM chunking and vision_adaptive_scope on.
# Phases (state in $S/state.env):  bash p2b_live.sh setup|parse|check|smoke|cleanup
set -uo pipefail
S=${S:?set S to a scratch dir}; OUT=$S/run; mkdir -p $OUT
HERE=$(cd "$(dirname "$0")" && pwd); FETCH=$HERE/../acceptance/fetch.py
SRC_OBJ="415b04a62bad11f1b4cf95d41b044d0b/Accupressure's Potent Points_ A - Phd, Michael Reed Gach.epub"
EPUB=$S/potent.epub
TEN=b6d5c4fe0e4445399d07b8102c27d857         # ingest-check
MODEL_REF="jinaai/jina-embeddings-v4@jina-runtime@HuggingFace"
SPLADE="naver/splade-v3-distilbert"
MY() { docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'mysql -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" ragflow_go -N' 2>/dev/null; }
touch $S/state.env; . $S/state.env
save() { echo "$1=$2" >> $S/state.env; eval "$1=$2"; }
API() { docker exec -i ragflow-go-app-api-1 curl -sS -m 700 -H "Authorization: Bearer $TOK" "$@"; }
J() { API -H 'Content-Type: application/json' "$@"; }
Q() { docker exec -i ragflow-go-app-api-1 curl -sS -m 120 -H 'Content-Type: application/json' "$@"; }
QCOUNT() { Q -X POST -d "{\"exact\":true,\"filter\":$2}" "http://qdrant-go:6333/collections/$1/points/count" | jq -r '.result.count // ("ERR:"+(.status|tostring))'; }
QSCROLL() { Q -X POST -d "{\"limit\":5000,\"with_payload\":$3,\"with_vector\":false,\"filter\":$2}" "http://qdrant-go:6333/collections/$1/points/scroll"; }
PASS=0; FAIL=0
check() { if [ "$2" = true ]; then echo "  PASS $1"; PASS=$((PASS+1)); else echo "  FAIL $1 ($3)"; FAIL=$((FAIL+1)); fi; }
NOLLM='"toc_extraction":false,"auto_keywords":0,"auto_questions":0,"raptor":{"use_raptor":false},"graphrag":{"use_graphrag":false}'
VIS="\"enable_vision_rag\":true,\"vision_adaptive_scope\":true,\"vision_quantization\":\"int8\",\"vision_sparse_mode\":\"sentence_transformers\",\"vision_sparse_model_id\":\"$SPLADE\",\"vision_retrieval_id\":\"$MODEL_REF\""
TEXT="ragflow_$TEN"; vcol() { echo "ragflow_${TEN}_$1_vision"; }
DOCF() { echo "{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$1\"}}]}"; }

case "${1:-}" in
setup)
  if [ -z "${TOK:-}" ]; then TOK="ragflow-p2b0live$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  echo "insert into api_token (tenant_id, token, source, create_time, create_date, update_time, update_date) values ('$TEN', '$TOK', 'p2b0live', 1793600000000, now(3), 1793600000000, now(3));" | MY
  save TOK "$TOK"; fi
  # rc3 resolves an API token through its user_id (resolveAPITokenIdentity): bind it to the tenant owner
  echo "update api_token set user_id=(select user_id from user_tenant where tenant_id='$TEN' and role='owner' limit 1) where source='p2b0live';" | MY
  echo "  token user_id: $(echo "select ifnull(user_id,'NULL') from api_token where source='p2b0live';" | MY)"
  docker exec -i ragflow-go-app-api-1 /lab-python/bin/python - get "$SRC_OBJ" < $FETCH > $EPUB
  check "EPUB fetched (41034946 bytes)" "$([ "$(stat -c %s $EPUB)" = 41034946 ] && echo true)" "$(stat -c %s $EPUB)"
  J -X POST -d "{\"name\":\"p2b0live-potent-$(date +%s)\",\"chunk_method\":\"naive\",\"language\":\"English\",\"embedding_model\":\"$MODEL_REF\",\"parser_config\":{\"chunk_token_num\":512,\"delimiter\":\"\\n\",\"children_delimiter\":\"\",\"layout_recognize\":\"Docling\",\"image_context_size\":0,$NOLLM,$VIS,\"artifact_enrichment_enabled\":false}}" \
    http://127.0.0.1:9380/api/v1/datasets > $OUT/create.json
  KB=$(jq -r '.data.id // empty' $OUT/create.json)
  check "dataset created" "$([ -n "$KB" ] && echo true)" "$(jq -c '{code,message}' $OUT/create.json)"; [ -n "$KB" ] || exit 1; save KB $KB
  J http://127.0.0.1:9380/api/v1/datasets/$KB > $OUT/get.json
  echo "  stored: $(jq -c '.data.fork_parser_config | {enable_vision_rag, vision_adaptive_scope, chunk_token_num, delimiter, children_delimiter, image_context_size, artifact_enrichment_enabled}' $OUT/get.json)"
  check "stored vision_adaptive_scope true" "$(jq '.data.fork_parser_config.vision_adaptive_scope == true and .data.fork_parser_config.enable_vision_rag == true' $OUT/get.json)" "see get.json";;
parse)
  API -F "file=@-;filename=potent.epub;type=application/epub+zip" http://127.0.0.1:9380/api/v1/datasets/$KB/documents < $EPUB > $OUT/upload.json
  D=$(jq -r '.data[0].id // empty' $OUT/upload.json); check "upload" "$([ -n "$D" ] && echo true)" "$(jq -c . $OUT/upload.json)"; save D $D
  J -X POST -d "{\"doc_ids\":[\"$D\"],\"run\":1}" http://127.0.0.1:9380/api/v1/documents/ingest > $OUT/ingest.json
  check "ingest code 0" "$(jq '.code == 0' $OUT/ingest.json)" "$(jq -c . $OUT/ingest.json)"
  echo "$(date -u +%FT%TZ) parse start" >> $OUT/timeline.txt
  last=""; deadline=$(( $(date +%s) + 5400 ))
  while :; do
    st=$(echo "select status from ingestion_task where document_id='$D';" | MY)
    [ "$st" != "$last" ] && echo "  $(date +%T) ingestion $st" && last=$st
    case "$st" in COMPLETED|FAILED|STOPPED) break;; esac
    [ "$(date +%s)" -gt "$deadline" ] && echo "  timeout" && break
    sleep 15
  done
  echo "$(date -u +%FT%TZ) parse end $st" >> $OUT/timeline.txt
  check "ingestion COMPLETED" "$([ "$st" = COMPLETED ] && echo true)" "$st";;
check)
  # Go runs never write progress_msg; the index Step text (incl. regionSkipReport) lands in the task log
  echo "select l.phase, l.event_type, l.component, left(replace(l.message,'\n',' | '),400) from ingestion_task_log l join ingestion_task t on t.id=l.task_id where t.document_id='$D' order by l.create_time;" | MY > $OUT/task_log.txt
  grep -i "vision\|index\|skip\|image" $OUT/task_log.txt | cut -c1-500
  echo "select chunk_num, progress, left(progress_msg,400) from document where id='$D';" | MY | tee $OUT/document.txt
  QSCROLL $TEXT "$(DOCF $D)" '["doc_type_kwd","img_id","content_with_weight","page_num_int"]' > $OUT/text_points.json
  QSCROLL $(vcol $KB) "$(DOCF $D)" '["vision_scope_kwd","img_id","doc_type_kwd"]' > $OUT/vision_points.json
  nt=$(jq '.result.points|length' $OUT/text_points.json); nv=$(jq '.result.points|length' $OUT/vision_points.json)
  img=$(jq '[.result.points[].payload | select((.img_id // "") != "")] | length' $OUT/text_points.json)
  empty_img=$(jq '[.result.points[].payload | select((.img_id // "") != "" and ((.content_with_weight // "") | gsub("\\s";"")) == "")] | length' $OUT/text_points.json)
  echo "  text points=$nt (with image $img, image with empty text $empty_img); vision points=$nv"
  jq -r '.result.points[].payload.vision_scope_kwd // "none"' $OUT/vision_points.json | sort | uniq -c
  check "text points > 0" "$([ "$nt" -gt 0 ] && echo true)" "$nt"
  check "vision points > 0" "$([ "$nv" -gt 0 ] && echo true)" "$nv"
  check "captionless images carry empty text (shape A)" "$([ "$empty_img" -gt 0 ] && echo true)" "$empty_img"
  # duplicate text bodies among text points = the old crowding (fallback text twin of the preceding paragraph)
  dups=$(jq -r '.result.points[].payload.content_with_weight // "" | gsub("\\s+";" ") | select(length > 40)' $OUT/text_points.json | sort | uniq -d | wc -l)
  echo "  duplicate text bodies (> 40 chars): $dups"
  docker exec -i ragflow-go-app-api-1 /lab-python/bin/python - ls $KB/ < $FETCH > $OUT/minio.txt 2>&1
  echo "  MinIO objects under $KB/: $(wc -l < $OUT/minio.txt)"
  imgs=$(jq -r '.result.points[].payload.img_id // empty' $OUT/text_points.json | sort -u)
  miss=0; for i in $imgs; do grep -q "${i#*-}" $OUT/minio.txt || miss=$((miss+1)); done
  check "every text-point img_id has a stored object" "$([ $miss = 0 ] && echo true)" "$miss missing of $(echo "$imgs" | wc -l)";;
smoke)
  # one query at a paragraph that precedes an empty-text image (a formerly captionless-image paragraph), one generic
  python3 -I - "$OUT/text_points.json" > $OUT/smoke_query.txt <<'EOF'
import json, sys
pts = sorted(json.load(open(sys.argv[1]))["result"]["points"], key=lambda p: p["id"])
ps = [p["payload"] for p in pts]
for a, b in zip(ps, ps[1:]):
    if b.get("img_id") and not (b.get("content_with_weight") or "").strip() and len((a.get("content_with_weight") or "").split()) > 12:
        print(" ".join(a["content_with_weight"].split()[:14])); break
EOF
  q1=$(head -1 $OUT/smoke_query.txt); echo "  query 1: $q1"
  for q in "$q1" "acupressure points for headache relief"; do
    n=$((${n:-0}+1))
    body=$(jq -nc --arg q "$q" --arg kb "$KB" '{question:$q, dataset_ids:[$kb], top_k:64, page_size:10}')
    s=$(date +%s.%N); J -X POST -d "$body" http://127.0.0.1:9380/api/v1/retrieval > $OUT/smoke$n.json; e=$(date +%s.%N)
    echo "  smoke $n: $(jq -c '{code, n:(.data.chunks|length), top:(.data.chunks[0].similarity)}' $OUT/smoke$n.json) $(awk -v a=$s -v b=$e 'BEGIN{printf "%.1f", b-a}') s"
    jq -r '.data.chunks[] | [(.similarity|tostring), (.image_id // ""), ((.content // "")[:70])] | @tsv' $OUT/smoke$n.json | head -10
    check "smoke $n code 0, chunks > 0" "$(jq '.code == 0 and (.data.chunks|length) > 0' $OUT/smoke$n.json)" "$(jq -c '{code,message}' $OUT/smoke$n.json)"
    d=$(jq -r '.data.chunks[].content // "" | gsub("\\s+";" ") | select(length > 40)' $OUT/smoke$n.json | sort | uniq -d | wc -l)
    check "smoke $n: no duplicate text bodies in top 10" "$([ "$d" = 0 ] && echo true)" "$d"
  done;;
cleanup)
  J -X DELETE -d "{\"ids\":[\"$KB\"]}" http://127.0.0.1:9380/api/v1/datasets > $OUT/cleanup.json
  echo "  delete: $(jq -c '{code, data}' $OUT/cleanup.json)"; sleep 5
  left=$(QCOUNT $TEXT "{\"must\":[{\"key\":\"kb_id\",\"match\":{\"value\":\"$KB\"}}]}")
  vst=$(Q -o /dev/null -w '%{http_code}' "http://qdrant-go:6333/collections/$(vcol $KB)")
  check "cleanup: no text point, vision collection gone" "$([ "$left" = 0 ] && [ "$vst" = 404 ] && echo true)" "text=$left vision_http=$vst"
  docker exec -i ragflow-go-app-api-1 /lab-python/bin/python - ls $KB/ < $FETCH > $OUT/minio-after.txt 2>&1
  check "cleanup: MinIO prefix empty" "$([ ! -s $OUT/minio-after.txt ] && echo true)" "$(wc -l < $OUT/minio-after.txt) objects"
  echo "delete from api_token where source='p2b0live';" | MY
  echo "  tokens left: $(echo "select count(*) from api_token where source='p2b0live';" | MY)";;
*) echo "usage: $0 setup|parse|check|smoke|cleanup"; exit 2;;
esac
echo "== ${1}: $PASS PASS, $FAIL FAIL"
