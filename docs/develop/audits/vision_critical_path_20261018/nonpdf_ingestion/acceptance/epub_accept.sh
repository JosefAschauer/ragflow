#!/usr/bin/env bash
# EPUB ingestion acceptance on lab data (operator OK, handover r45 step 1). Lab only. Run: bash epub_accept.sh
# Three throwaway datasets in tenant ingest-check (names acc0f5e4-epub-<case>-<ts>), one acceptance EPUB each
# (two chapters, two PNG figures; offline merge at chunk_token_num 128: 4 chunks, 3 with an image):
#   a  vision off                         -> COMPLETED, text points only, no vision point
#   b  vision on, vision_adaptive_scope off -> COMPLETED (no refusal), text-only
#   c  vision on, vision_adaptive_scope on  -> COMPLETED, region vision points = text chunks with img_id (> 0),
#                                              retrieval answers with a vision hit
# A temporary api_token (source 'acc0f5e4') is inserted and deleted; all three datasets are deleted at the end.
set -uo pipefail
S=/tmp/claude-1000/-home-jo-rf-ragflow-go/06978451-191a-47ad-9111-c048e03e2561/scratchpad/epub_accept
EPUB=/tmp/claude-1000/-home-jo-rf-ragflow-go/06978451-191a-47ad-9111-c048e03e2561/scratchpad/acc_epub.epub
mkdir -p $S
TEN=b6d5c4fe0e4445399d07b8102c27d857         # ingest-check
MODEL_REF="jinaai/jina-embeddings-v4@jina-runtime@HuggingFace"
SPLADE="naver/splade-v3-distilbert"
MY() { docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'mysql -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" ragflow_go -N' 2>/dev/null; }
TOK="ragflow-acc0f5e4$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"
echo "insert into api_token (tenant_id, token, source, create_time, create_date, update_time, update_date) values ('$TEN', '$TOK', 'acc0f5e4', 1793370000000, now(3), 1793370000000, now(3));" | MY
API() { docker exec -i ragflow-go-app-api-1 curl -sS -m 700 -H "Authorization: Bearer $TOK" "$@"; }
J() { API -H 'Content-Type: application/json' "$@"; }
Q() { docker exec -i ragflow-go-app-api-1 curl -sS -m 120 -H 'Content-Type: application/json' "$@"; }
QCOUNT() { # collection, filter json -> count (0 when the collection does not exist)
  local out; out=$(Q -X POST -d "{\"exact\":true,\"filter\":$2}" "http://qdrant-go:6333/collections/$1/points/count")
  echo "$out" | jq -r 'if .result then .result.count else (if (.status|tostring|test("Not found|404";"i")) then 0 else "ERR:"+(.status|tostring) end) end'; }
VKEYS='{enable_vision_rag, vision_adaptive_scope, vision_quantization, vision_sparse_mode, vision_sparse_model_id, vision_retrieval_id}'
PASS=0; FAIL=0
check() { if [ "$2" = true ]; then echo "  PASS $1"; PASS=$((PASS+1)); else echo "  FAIL $1 ($3)"; FAIL=$((FAIL+1)); fi; }
KBS=()

run_case() {
  local c=$1 pc=$2 ts kb doc st deadline last now
  ts=$(date +%s)
  echo "== case $c"
  J -X POST -d "{\"name\":\"acc0f5e4-epub-$c-$ts\",\"chunk_method\":\"naive\",\"language\":\"English\",\"embedding_model\":\"$MODEL_REF\",\"parser_config\":$pc}" \
    http://127.0.0.1:9380/api/v1/datasets > $S/$c-create.json
  kb=$(jq -r '.data.id // empty' $S/$c-create.json)
  check "$c create code 0" "$([ -n "$kb" ] && echo true)" "$(jq -c '{code,message}' $S/$c-create.json)"
  [ -n "$kb" ] || return
  KBS+=("$kb"); echo "$c $kb" >> $S/kbs.txt
  J http://127.0.0.1:9380/api/v1/datasets/$kb > $S/$c-get.json
  echo "  vision keys: $(jq -c ".data.fork_parser_config | $VKEYS" $S/$c-get.json)"
  # No LLM stage may run (standing constraint): stop the case before upload when the stored config enables one.
  echo "  llm keys: $(jq -c '.data.fork_parser_config | {toc_extraction, auto_keywords, auto_questions, raptor: .raptor.use_raptor, graphrag: .graphrag.use_graphrag}' $S/$c-get.json)"
  if ! jq -e '.data.fork_parser_config | ((.toc_extraction // false) == false) and ((.auto_keywords // 0) == 0)
       and ((.auto_questions // 0) == 0) and ((.raptor.use_raptor // false) == false)
       and ((.graphrag.use_graphrag // false) == false)' $S/$c-get.json > /dev/null; then
    check "$c stored config enables no LLM stage" false "see $c-get.json; case skipped"; return
  fi
  API -F "file=@-;filename=acceptance_stories.epub;type=application/epub+zip" \
    http://127.0.0.1:9380/api/v1/datasets/$kb/documents < $EPUB > $S/$c-upload.json
  doc=$(jq -r '.data[0].id // empty' $S/$c-upload.json)
  check "$c upload code 0" "$([ -n "$doc" ] && echo true)" "$(jq -c '{code,message}' $S/$c-upload.json)"
  [ -n "$doc" ] || return
  J -X POST -d "{\"doc_ids\":[\"$doc\"],\"run\":1}" http://127.0.0.1:9380/api/v1/documents/ingest > $S/$c-ingest.json
  check "$c ingest code 0" "$(jq '.code == 0' $S/$c-ingest.json)" "$(jq -c '{code,message}' $S/$c-ingest.json)"
  deadline=$(( $(date +%s) + 1800 )); last=""
  while :; do
    st=$(J -X GET -d "{\"dataset_id\":\"$kb\"}" http://127.0.0.1:9380/api/v1/datasets/ingestion/tasks \
      | jq -r --arg d "$doc" '[(.data // [] | if type == "array" then . else (.tasks // .items // []) end)[] | select(.document_id == $d)] | sort_by(.create_time) | last | .status // "none"')
    now="$st"; [ "$now" != "$last" ] && echo "  $(date +%T) task $st" && last=$now
    case "$st" in COMPLETED|FAILED|STOPPED) break;; esac
    [ "$(date +%s)" -gt "$deadline" ] && echo "  timeout" && break
    sleep 5
  done
  J "http://127.0.0.1:9380/api/v1/datasets/$kb/documents?id=$doc" > $S/$c-doc.json
  echo "  doc: $(jq -c '.data.docs[0] // .data[0] | {chunk_count, token_count, progress, progress_msg: ((.progress_msg // "")[-300:])}' $S/$c-doc.json)"
  check "$c task COMPLETED" "$([ "$st" = COMPLETED ] && echo true)" "$st"
  local T="ragflow_$TEN" V="ragflow_${TEN}_${kb}_vision"
  local text img vis reg
  text=$(QCOUNT $T "{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$doc\"}}]}")
  vis=$(QCOUNT $V "{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$doc\"}}]}")
  reg=$(QCOUNT $V "{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$doc\"}},{\"key\":\"vision_scope_kwd\",\"match\":{\"value\":\"region\"}}]}")
  echo "  points: text=$text vision=$vis vision_region=$reg"
  Q -X POST -d "{\"limit\":20,\"with_payload\":[\"img_id\",\"page_num_int\",\"doc_type_kwd\"],\"with_vector\":false,\"filter\":{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$doc\"}}]}}" \
    http://qdrant-go:6333/collections/$T/points/scroll > $S/$c-text-points.json
  img=$(jq '[(.result.points // [])[] | select((.payload.img_id // "") != "")] | length' $S/$c-text-points.json)
  echo "  text chunks with img_id (scroll of $(jq '(.result.points // [])|length' $S/$c-text-points.json)): $img"
  check "$c text points > 0" "$([ "$text" -gt 0 ] 2>/dev/null && echo true)" "$text"
  if [ "$c" = c ]; then
    check "c region points = text chunks with img_id, > 0" "$([ "$img" -gt 0 ] 2>/dev/null && [ "$reg" = "$img" ] && [ "$vis" = "$reg" ] && echo true)" "img=$img region=$reg vision=$vis"
    J -X POST -d "{\"question\":\"red lantern room drawn as a circle in the lighthouse keeper's logbook\",\"dataset_ids\":[\"$kb\"]}" \
      http://127.0.0.1:9380/api/v1/retrieval > $S/c-retrieval.json
    echo "  retrieval: $(jq -c '{code, n: ((.data.chunks // [])|length), vision: ([(.data.chunks // [])[] | select(.modality == "vision" or .vision_hit == true)]|length)}' $S/c-retrieval.json)"
    jq -c '(.data.chunks // [])[] | {similarity, modality, vision_hit, vision_scope, content: ((.content // "")[:80])}' $S/c-retrieval.json | head -8
    check "c retrieval returns a vision hit" "$(jq '.code == 0 and ([(.data.chunks // [])[] | select(.modality == "vision" or .vision_hit == true)]|length) > 0' $S/c-retrieval.json)" "see c-retrieval.json"
  else
    check "$c no vision point" "$([ "$vis" = 0 ] && echo true)" "vision=$vis"
  fi
}

: > $S/kbs.txt
run_case a '{"chunk_token_num":128,"toc_extraction":false,"auto_keywords":0,"auto_questions":0,"raptor":{"use_raptor":false},"graphrag":{"use_graphrag":false},"enable_vision_rag":false}'
VIS="\"enable_vision_rag\":true,\"vision_quantization\":\"int8\",\"vision_sparse_mode\":\"sentence_transformers\",\"vision_sparse_model_id\":\"$SPLADE\",\"vision_retrieval_id\":\"$MODEL_REF\""
run_case b "{\"chunk_token_num\":128,\"toc_extraction\":false,\"auto_keywords\":0,\"auto_questions\":0,\"raptor\":{\"use_raptor\":false},\"graphrag\":{\"use_graphrag\":false},$VIS,\"vision_adaptive_scope\":false}"
run_case c "{\"chunk_token_num\":128,\"toc_extraction\":false,\"auto_keywords\":0,\"auto_questions\":0,\"raptor\":{\"use_raptor\":false},\"graphrag\":{\"use_graphrag\":false},$VIS,\"vision_adaptive_scope\":true}"

echo "== cleanup"
if [ ${#KBS[@]} -gt 0 ]; then
  ids=$(printf '"%s",' "${KBS[@]}"); ids="[${ids%,}]"
  J -X DELETE -d "{\"ids\":$ids}" http://127.0.0.1:9380/api/v1/datasets > $S/cleanup.json
  echo "  delete: $(jq -c '{code, data}' $S/cleanup.json)"
  for kb in "${KBS[@]}"; do
    left=$(QCOUNT "ragflow_$TEN" "{\"must\":[{\"key\":\"kb_id\",\"match\":{\"value\":\"$kb\"}}]}")
    vst=$(Q -o /dev/null -w '%{http_code}' "http://qdrant-go:6333/collections/ragflow_${TEN}_${kb}_vision")
    rows=$(echo "select count(*) from knowledgebase where id='$kb';" | MY)
    echo "  $kb: knowledgebase rows left $rows"
    check "cleanup $kb: no text point, vision collection gone" "$([ "$left" = 0 ] && [ "$vst" = 404 ] && echo true)" "text=$left vision_http=$vst"
  done
fi
echo "delete from api_token where source='acc0f5e4';" | MY
echo "tokens left: $(echo "select count(*) from api_token where source='acc0f5e4';" | MY)"
echo "== $PASS PASS, $FAIL FAIL; outputs in $S"
