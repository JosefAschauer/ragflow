#!/usr/bin/env bash
# Artifact-enrichment acceptance A1 (design.md §5, handover r52). Lab only, stub chat model, no VLM model, call cap 0.
# Phases (state in $S/state.env):  bash a1_accept.sh setup|parse|check|toggle|delete_reparse|vision|cleanup
#   setup          temporary api_token (source a1e5c0de) in tenant ingest-check; dataset A (vision off, enrichment on)
#   parse          upload the 24-page TCM PDF excerpt and one TCM EPUB to A; parse both; wait for enrichment rows
#   check          rows, stamps, groups, member stamps, panels/inventory, retrieval smoke (A)
#   toggle         dataset-level artifact_enrichment_enabled false then true: marker rows appear, pass clears them
#   delete_reparse delete the PDF (groups/panels/rows gone); re-parse the EPUB (new generation row, stamped)
#   vision         dataset B (vision on, jina-v4): PDF only; vision groups, no text twins, Jina log window
#   cleanup        delete datasets, token
set -uo pipefail
S=${S:-/tmp/claude-1000/-home-jo-rf-ragflow-go/6babb278-3d6f-4c1f-908d-27d4946c1d53/scratchpad/a1}
OUT=$S/run; mkdir -p $OUT
PDF=$S/stux_p138-161.pdf; EPUB=$S/seem.epub
TEN=b6d5c4fe0e4445399d07b8102c27d857         # ingest-check
MODEL_REF="jinaai/jina-embeddings-v4@jina-runtime@HuggingFace"
SPLADE="naver/splade-v3-distilbert"
MY() { docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'mysql -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" ragflow_go -N' 2>/dev/null; }
MYH() { docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'mysql -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" ragflow_go' 2>/dev/null; }
touch $S/state.env; . $S/state.env
save() { echo "$1=$2" >> $S/state.env; eval "$1=$2"; }
API() { docker exec -i ragflow-go-app-api-1 curl -sS -m 700 -H "Authorization: Bearer $TOK" "$@"; }
J() { API -H 'Content-Type: application/json' "$@"; }
Q() { docker exec -i ragflow-go-app-api-1 curl -sS -m 120 -H 'Content-Type: application/json' "$@"; }
QCOUNT() { local out; out=$(Q -X POST -d "{\"exact\":true,\"filter\":$2}" "http://qdrant-go:6333/collections/$1/points/count")
  echo "$out" | jq -r 'if .result then .result.count else (if (.status|tostring|test("Not found|404";"i")) then 0 else "ERR:"+(.status|tostring) end) end'; }
QSCROLL() { Q -X POST -d "{\"limit\":1000,\"with_payload\":$3,\"with_vector\":false,\"filter\":$2}" "http://qdrant-go:6333/collections/$1/points/scroll"; }
PASS=0; FAIL=0
check() { if [ "$2" = true ]; then echo "  PASS $1"; PASS=$((PASS+1)); else echo "  FAIL $1 ($3)"; FAIL=$((FAIL+1)); fi; }
NOLLM='"toc_extraction":false,"auto_keywords":0,"auto_questions":0,"raptor":{"use_raptor":false},"graphrag":{"use_graphrag":false}'
VIS="\"enable_vision_rag\":true,\"vision_adaptive_scope\":true,\"vision_quantization\":\"int8\",\"vision_sparse_mode\":\"sentence_transformers\",\"vision_sparse_model_id\":\"$SPLADE\",\"vision_retrieval_id\":\"$MODEL_REF\""
TEXT="ragflow_$TEN"; vcol() { echo "ragflow_${TEN}_$1_vision"; }
ROWS() { echo "select id, progress, retry_count, left(progress_msg,160), chunk_ids from task where doc_id='$1' and task_type='artifact_enrichment' order by create_time;" | MY; }
MARKERS() { echo "select count(*) from task t join document d on d.id=t.doc_id where d.kb_id='$1' and t.task_type='artifact_enrichment_backfill';" | MY; }
VER() { echo "select ifnull(artifact_enrichment_version,'NULL') from document where id='$1';" | MY; }
GEN() { echo "select pipeline_log_id from ingestion_task where document_id='$1';" | MY; }

create_ds() { # name parser_config -> kb id
  local name=$1 pc=$2 kb
  J -X POST -d "{\"name\":\"$name\",\"chunk_method\":\"naive\",\"language\":\"English\",\"embedding_model\":\"$MODEL_REF\",\"parser_config\":$pc}" \
    http://127.0.0.1:9380/api/v1/datasets > $OUT/$name-create.json
  kb=$(jq -r '.data.id // empty' $OUT/$name-create.json)
  [ -n "$kb" ] || { echo "  create failed: $(jq -c '{code,message}' $OUT/$name-create.json)" >&2; return 1; }
  J http://127.0.0.1:9380/api/v1/datasets/$kb > $OUT/$name-get.json
  echo "  stored keys: $(jq -c '.data.fork_parser_config | {artifact_enrichment_enabled, artifact_enrichment_vlm_model, artifact_heading_prefix_enabled, enable_vision_rag, toc_extraction, auto_keywords, auto_questions, raptor: .raptor.use_raptor, graphrag: .graphrag.use_graphrag}' $OUT/$name-get.json)" >&2
  echo "  mysql: $(echo "select json_extract(k.parser_config,'$.artifact_enrichment_enabled'), json_extract(p.parser_config,'$.artifact_enrichment_enabled') from knowledgebase k left join fork_dataset_profile p on p.kb_id=k.id where k.id='$kb';" | MY)" >&2
  if ! jq -e '.data.fork_parser_config | ((.toc_extraction // false) == false) and ((.auto_keywords // 0) == 0)
       and ((.auto_questions // 0) == 0) and ((.raptor.use_raptor // false) == false) and ((.graphrag.use_graphrag // false) == false)
       and (.artifact_enrichment_enabled == true) and ((.artifact_enrichment_vlm_model // "") == "")' $OUT/$name-get.json > /dev/null; then
    echo "  stored config fails the no-LLM / enrichment gate" >&2; return 1
  fi
  echo "$kb"
}

upload() { # kb file name type -> doc id
  API -F "file=@-;filename=$3;type=$4" http://127.0.0.1:9380/api/v1/datasets/$1/documents < $2 > $OUT/upload-$3.json
  jq -r '.data[0].id // empty' $OUT/upload-$3.json
}

wait_task() { # kb doc -> final ingestion status
  local kb=$1 doc=$2 st last="" deadline=$(( $(date +%s) + 2400 ))
  while :; do
    st=$(echo "select status from ingestion_task where document_id='$doc';" | MY)
    [ "$st" != "$last" ] && echo "  $(date +%T) $doc ingestion $st" >&2 && last=$st
    case "$st" in COMPLETED|FAILED|STOPPED) break;; esac
    [ "$(date +%s)" -gt "$deadline" ] && echo "  timeout" >&2 && break
    sleep 10
  done
  echo "$st"
}

wait_row() { # doc -> waits for a terminal enrichment row of the current generation
  local doc=$1 p gen deadline=$(( $(date +%s) + 900 ))
  gen=$(GEN $doc)
  while :; do
    p=$(echo "select progress from task where doc_id='$doc' and task_type='artifact_enrichment' and json_extract(chunk_ids,'$.generation')='$gen' order by create_time desc limit 1;" | MY)
    case "$p" in 1|-1) break;; esac
    [ "$(date +%s)" -gt "$deadline" ] && echo "  row timeout (progress '$p')" >&2 && break
    sleep 5
  done
  echo "  $(date +%T) $doc enrichment row progress $p" >&2
}

groups_of() { # collection doc -> json of group points
  QSCROLL "$1" "{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$2\"}},{\"key\":\"vision_scope_kwd\",\"match\":{\"value\":\"group\"}}]}" \
    '["artifact_group_id","artifact_group_kind","display_img_id","display_members_json","vision_scope_kwd","doc_id"]'
}
members_of() {
  QSCROLL "$1" "{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$2\"}}],\"must_not\":[{\"key\":\"vision_scope_kwd\",\"match\":{\"value\":\"group\"}},{\"is_empty\":{\"key\":\"artifact_group_id\"}}]}" \
    '["artifact_group_id","id","vision_scope_kwd","doc_type_kwd"]'
}

case "${1:-}" in
setup)
  if [ -z "${TOK:-}" ]; then TOK="ragflow-a1e5c0de$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  # The API resolves a token through its user_id (service/user.go resolveAPITokenIdentity): bind the tenant owner.
  echo "insert into api_token (tenant_id, user_id, token, source, create_time, create_date, update_time, update_date) select '$TEN', user_id, '$TOK', 'a1e5c0de', 1793600000000, now(3), 1793600000000, now(3) from user_tenant where tenant_id='$TEN' and role='owner' limit 1;" | MY
  save TOK "$TOK"; fi
  KA=$(create_ds "a1e5c0de-enrich-a-$(date +%s)" "{\"chunk_token_num\":${CTN:-0},\"children_delimiter\":\"\",\"layout_recognize\":\"${LAYOUT:-Docling}\",\"ocr\":{\"mode\":\"explicit\",\"languages\":[\"en\"],\"scan_policy\":\"auto\"},$NOLLM,\"enable_vision_rag\":false,\"artifact_enrichment_enabled\":true}") || exit 1
  save KA $KA; echo "  dataset A $KA";;
parse)
  DP=$(upload $KA $PDF stux_p138-161.pdf application/pdf); DE=$(upload $KA $EPUB seem.epub application/epub+zip)
  check "upload pdf+epub" "$([ -n "$DP" ] && [ -n "$DE" ] && echo true)" "pdf=$DP epub=$DE"; save DP $DP; save DE $DE
  J -X POST -d "{\"doc_ids\":[\"$DP\",\"$DE\"],\"run\":1}" http://127.0.0.1:9380/api/v1/documents/ingest > $OUT/ingest-a.json
  check "ingest code 0" "$(jq '.code == 0' $OUT/ingest-a.json)" "$(jq -c . $OUT/ingest-a.json)"
  echo "$(date -u +%FT%TZ) parse start" >> $OUT/timeline.txt
  for d in $DP $DE; do st=$(wait_task $KA $d); check "$d ingestion COMPLETED" "$([ "$st" = COMPLETED ] && echo true)" "$st"; done
  for d in $DP $DE; do wait_row $d; done
  echo "$(date -u +%FT%TZ) rows terminal" >> $OUT/timeline.txt;;
check)
  for d in $DP $DE; do
    echo "== doc $d ($([ $d = $DP ] && echo PDF || echo EPUB))"
    ROWS $d | tee $OUT/rows-$d.txt | cut -c1-400
    n=$(ROWS $d | wc -l); r=$(ROWS $d | tail -1); gen=$(GEN $d); ver=$(VER $d)
    cj=$(echo "$r" | cut -f5)
    check "one enrichment row" "$([ "$n" = 1 ] && echo true)" "$n"
    check "row progress 1" "$([ "$(echo "$r" | cut -f2)" = 1 ] && echo true)" "$(echo "$r" | cut -f2-4)"
    check "row generation = pipeline_log_id" "$(echo "$cj" | jq --arg g "$gen" '(.generation|tostring) == $g')" "$cj gen=$gen"
    check "row vlm_model empty, vision_for_doc false" "$(echo "$cj" | jq '((.vlm_model // "") == "") and (.vision_for_doc == false)')" "$cj"
    check "stamp = expected_version" "$(echo "$cj" | jq --arg v "$ver" '.expected_version == $v')" "stamp=$ver"
    groups_of $TEXT $d > $OUT/groups-$d.json; members_of $TEXT $d > $OUT/members-$d.json
    ng=$(jq '.result.points|length' $OUT/groups-$d.json); nm=$(jq '.result.points|length' $OUT/members-$d.json)
    inv=$(echo "select count(*) from fork_object_inventory where doc_id='$d';" | MY 2>/dev/null)
    echo "  groups=$ng members_stamped=$nm inventory_rows=$inv"
    jq -c '.result.points[] | .payload | {artifact_group_kind, display_img_id, members: ((.display_members_json // "[]") | fromjson? // . | length)}' $OUT/groups-$d.json | sort | uniq -c | head -20
    # listed members of every group (display_members_json ids) vs the stamped members
    jq -r '.result.points[] | .payload.display_members_json // "[]" | (fromjson? // {}) | (.members // [])[] | .id' $OUT/groups-$d.json | sort -u > $OUT/listed-$d.txt
    jq -r '.result.points[] | .payload.id // .id' $OUT/members-$d.json | sort -u > $OUT/stamped-$d.txt
    if [ $d = $DP ]; then
      check "PDF groups > 0" "$([ "$ng" -gt 0 ] && echo true)" "$ng"
      check "PDF stamped members = listed members" "$(cmp -s $OUT/listed-$d.txt $OUT/stamped-$d.txt && echo true)" "listed $(wc -l < $OUT/listed-$d.txt) stamped $(wc -l < $OUT/stamped-$d.txt); diff in $OUT"
      check "every member's group exists" "$(jq -r '.result.points[].payload.artifact_group_id' $OUT/members-$d.json | sort -u | comm -23 - <(jq -r '.result.points[] | .payload.artifact_group_id // .id' $OUT/groups-$d.json | sort -u) | wc -l | grep -qx 0 && echo true)" "orphans"
      for p in $(jq -r '.result.points[].payload.display_img_id // empty' $OUT/groups-$d.json | sort -u); do echo "$p"; done > $OUT/panels-$d.txt
      echo "  panels: $(wc -l < $OUT/panels-$d.txt)"
    else
      check "EPUB 0 groups, 0 stamped members" "$([ "$ng" = 0 ] && [ "$nm" = 0 ] && echo true)" "groups=$ng members=$nm"
    fi
  done;;
toggle)
  for v in false true; do
    J http://127.0.0.1:9380/api/v1/datasets/$KA > $OUT/toggle-get-$v.json
    body=$(jq -c --argjson v $v '{parser_config: (.data.fork_parser_config | .artifact_enrichment_enabled = $v | .vision_quantization = (.vision_quantization // "none") | .vision_adaptive_scope = (.vision_adaptive_scope // false))}' $OUT/toggle-get-$v.json)
    rows_before=$(echo "select count(*) from task where doc_id in ('$DP','$DE') and task_type='artifact_enrichment';" | MY)
    J -X PUT -d "$body" http://127.0.0.1:9380/api/v1/datasets/$KA > $OUT/toggle-put-$v.json; m=$(MARKERS $KA)
    echo "$(date -u +%FT%TZ) toggle $v put" >> $OUT/timeline.txt
    check "PUT enabled=$v code 0" "$(jq '.code == 0' $OUT/toggle-put-$v.json)" "$(jq -c '{code,message}' $OUT/toggle-put-$v.json)"
    echo "  markers right after PUT: $m"; echo "select id, doc_id, progress, retry_count, chunk_ids, update_date from task where task_type='artifact_enrichment_backfill' and doc_id in ('$DP','$DE');" | MYH | tee $OUT/markers-$v.txt
    check "toggle $v: one marker per document (2)" "$([ "$m" = 2 ] && echo true)" "$m"
    deadline=$(( $(date +%s) + 150 ))
    while [ "$(MARKERS $KA)" != 0 ] && [ "$(date +%s)" -lt "$deadline" ]; do sleep 5; done
    echo "$(date -u +%FT%TZ) toggle $v markers cleared=$(MARKERS $KA)" >> $OUT/timeline.txt
    check "toggle $v: markers cleared by the pass" "$([ "$(MARKERS $KA)" = 0 ] && echo true)" "$(MARKERS $KA)"
    rows_after=$(echo "select count(*) from task where doc_id in ('$DP','$DE') and task_type='artifact_enrichment';" | MY)
    check "toggle $v: no new enrichment row" "$([ "$rows_before" = "$rows_after" ] && echo true)" "$rows_before -> $rows_after"
    echo "  stamps: pdf=$(VER $DP) epub=$(VER $DE)"
  done;;
delete_reparse)
  J -X DELETE http://127.0.0.1:9380/api/v1/documents/$DP > $OUT/delete-pdf.json
  check "delete PDF code 0" "$(jq '.code == 0' $OUT/delete-pdf.json)" "$(jq -c . $OUT/delete-pdf.json)"
  sleep 5
  g=$(QCOUNT $TEXT "{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$DP\"}}]}")
  r=$(echo "select count(*) from task where doc_id='$DP' and task_type='artifact_enrichment';" | MY)
  inv=$(echo "select count(*) from fork_object_inventory where doc_id='$DP';" | MY)
  check "PDF delete: 0 points (groups+members), 0 enrichment rows, 0 inventory rows" "$([ "$g" = 0 ] && [ "$r" = 0 ] && [ "$inv" = 0 ] && echo true)" "points=$g rows=$r inv=$inv"
  docker exec -i ragflow-go-app-api-1 /lab-python/bin/python - ls $KA/ < $S/fetch.py > $OUT/minio-after-delete.txt 2>&1
  left=0; for p in $(cat $OUT/panels-$DP.txt 2>/dev/null); do grep -q "$p" $OUT/minio-after-delete.txt && left=$((left+1)); done
  check "PDF delete: panel objects gone" "$([ $left = 0 ] && echo true)" "$left panel objects left"
  gen0=$(GEN $DE); ver0=$(VER $DE)
  J -X POST -d "{\"doc_ids\":[\"$DE\"],\"run\":1,\"delete\":true}" http://127.0.0.1:9380/api/v1/documents/ingest > $OUT/reparse-epub.json
  check "re-parse EPUB code 0" "$(jq '.code == 0' $OUT/reparse-epub.json)" "$(jq -c . $OUT/reparse-epub.json)"
  sleep 3; echo "  version right after re-parse request: $(VER $DE) (was $ver0)"
  st=$(wait_task $KA $DE); check "EPUB re-parse COMPLETED" "$([ "$st" = COMPLETED ] && echo true)" "$st"
  wait_row $DE; ROWS $DE | tee $OUT/rows-reparse-$DE.txt | cut -c1-300
  gen=$(GEN $DE); r=$(ROWS $DE | tail -1); n=$(ROWS $DE | wc -l)
  check "EPUB re-parse: new generation" "$([ "$gen" != "$gen0" ] && echo true)" "$gen0 -> $gen"
  check "EPUB re-parse: one row, generation = new pipeline_log_id, progress 1" "$([ "$n" = 1 ] && [ "$(echo "$r" | cut -f2)" = 1 ] && echo "$r" | cut -f5 | jq --arg g "$gen" '(.generation|tostring) == $g')" "n=$n $r"
  check "EPUB re-stamped" "$([ "$(VER $DE)" != NULL ] && echo true)" "$(VER $DE)";;
vision)
  KB=$(create_ds "a1e5c0de-enrich-b-$(date +%s)" "{\"chunk_token_num\":${CTN:-0},\"children_delimiter\":\"\",\"layout_recognize\":\"${LAYOUT:-Docling}\",\"ocr\":{\"mode\":\"explicit\",\"languages\":[\"en\"],\"scan_policy\":\"auto\"},$NOLLM,$VIS,\"artifact_enrichment_enabled\":true}") || exit 1
  save KB $KB; DV=$(upload $KB $PDF stux_p138-161.pdf application/pdf); save DV $DV
  J -X POST -d "{\"doc_ids\":[\"$DV\"],\"run\":1}" http://127.0.0.1:9380/api/v1/documents/ingest > $OUT/ingest-b.json
  st=$(wait_task $KB $DV); check "B ingestion COMPLETED" "$([ "$st" = COMPLETED ] && echo true)" "$st"
  wait_row $DV; ROWS $DV | tee $OUT/rows-$DV.txt | cut -c1-400
  r=$(ROWS $DV | tail -1); cj=$(echo "$r" | cut -f5)
  check "B row progress 1, vision_for_doc true" "$([ "$(echo "$r" | cut -f2)" = 1 ] && echo "$cj" | jq '.vision_for_doc == true')" "$r"
  echo "select id, begin_at, create_date, update_date from task where doc_id='$DV' and task_type='artifact_enrichment';" | MYH | tee $OUT/window-$DV.txt
  V=$(vcol $KB); groups_of $V $DV > $OUT/vgroups-$DV.json; groups_of $TEXT $DV > $OUT/tgroups-$DV.json
  nv=$(jq '.result.points|length' $OUT/vgroups-$DV.json); nt=$(jq '.result.points|length' $OUT/tgroups-$DV.json)
  twins=$(comm -12 <(jq -r '.result.points[] | .payload.artifact_group_id // .id' $OUT/vgroups-$DV.json | sort -u) <(jq -r '.result.points[] | .payload.artifact_group_id // .id' $OUT/tgroups-$DV.json | sort -u) | wc -l)
  echo "  vision groups=$nv text groups=$nt twins=$twins"
  check "B vision groups > 0" "$([ "$nv" -gt 0 ] && echo true)" "$nv"
  check "B no text twin of a vision group" "$([ "$twins" = 0 ] && echo true)" "$twins";;
cleanup)
  ids=$(printf '"%s",' ${KA512:-} ${KA0:-} ${KAF:-} ${KA:-} ${KB:-}); ids="[${ids%,}]"
  J -X DELETE -d "{\"ids\":$ids}" http://127.0.0.1:9380/api/v1/datasets > $OUT/cleanup.json
  echo "  delete: $(jq -c '{code, data}' $OUT/cleanup.json)"
  for kb in ${KA512:-} ${KA0:-} ${KAF:-} ${KA:-} ${KB:-}; do
    left=$(QCOUNT $TEXT "{\"must\":[{\"key\":\"kb_id\",\"match\":{\"value\":\"$kb\"}}]}")
    vst=$(Q -o /dev/null -w '%{http_code}' "http://qdrant-go:6333/collections/$(vcol $kb)")
    rows=$(echo "select count(*) from task t join document d on d.id=t.doc_id where d.kb_id='$kb';" | MY)
    check "cleanup $kb: no text point, vision collection gone" "$([ "$left" = 0 ] && [ "$vst" = 404 ] && echo true)" "text=$left vision_http=$vst"
  done
  echo "  enrichment/marker rows of the run's docs: $(echo "select task_type, count(*) from task where doc_id in ('${DP:-}','${DE:-}','${DV:-}') group by task_type;" | MY)"
  echo "delete from api_token where source='a1e5c0de';" | MY
  echo "  tokens left: $(echo "select count(*) from api_token where source='a1e5c0de';" | MY)";;
*) echo "usage: $0 setup|parse|check|toggle|delete_reparse|vision|cleanup"; exit 2;;
esac
echo "== ${1}: $PASS PASS, $FAIL FAIL"
