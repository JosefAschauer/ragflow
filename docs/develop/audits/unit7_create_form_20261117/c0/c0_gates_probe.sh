#!/bin/sh
# Unit 7 C0 gates G1-G5 against the lab's qdrant-go (1.19.0).
#
# Run from a throwaway container on the lab's private Qdrant network, never against localhost:6333 (production):
#   IP=$(docker inspect qdrant-go --format '{{(index .NetworkSettings.Networks "ragflow-go-lab_qdrant-go-private").IPAddress}}')
#   docker run --rm --network ragflow-go-lab_qdrant-go-private -e QD="http://$IP:6333" -e RUNID=<runid> \
#     -v <this dir>:/probe:ro -v <signal dir>:/signal:ro --entrypoint sh curlimages/curl:8.10.1 /probe/c0_gates_probe.sh
#
# Writes only collections named u7c0_<RUNID>_*, and deletes exactly the names it created (trap).
set -u
: "${QD:?QD unset}"
: "${RUNID:?RUNID unset}"
P="u7c0_${RUNID}_"
CREATED=""

say() { printf '%s\n' "$*"; }

req() { # method path [body]
  m=$1; p=$2; b=${3:-}
  say ""
  say ">>> $m $p"
  if [ -n "$b" ]; then
    say "$b"
    r=$(curl -sS -X "$m" "$QD$p" -H 'Content-Type: application/json' -d "$b" -w '\n<<< HTTP %{http_code}')
  else
    r=$(curl -sS -X "$m" "$QD$p" -w '\n<<< HTTP %{http_code}')
  fi
  say "$r"
}

own() { # refuse any name outside this run's prefix
  case "$1" in
    "$P"*) return 0 ;;
    *) say "REFUSED: $1 is not a $P collection"; exit 3 ;;
  esac
}

create() { # name body
  own "$1"
  CREATED="$CREATED $1"
  req PUT "/collections/$1" "$2"
}

cleanup() {
  say ""
  say "=== cleanup"
  for c in $CREATED; do
    own "$c"
    req DELETE "/collections/$c"
  done
  existing after
}
trap cleanup EXIT INT TERM

existing() {
  say ""
  say "=== $1: pre-existing collections and their point counts (read-only)"
  names=$(curl -sS "$QD/collections" | sed 's/"name":"/\n/g' | sed -n 's/^\([^"]*\)".*/\1/p' | sort)
  for n in $names; do
    case "$n" in "$P"*|"{"*|"") continue ;; esac
    info=$(curl -sS "$QD/collections/$n")
    pc=$(printf '%s' "$info" | sed -n 's/.*"points_count":\([0-9]*\).*/\1/p')
    st=$(printf '%s' "$info" | sed -n 's/.*"status":"\([a-z]*\)".*"optimizer_status".*/\1/p')
    say "$n points=$pc status=$st"
  done
}

say "=== target"
req GET "/"
existing before

# Sparse indices stand for 32-bit token hashes: alpha 1001, beta 1002, gamma 1003, delta 1004, rare 1005.
DS="${P}ds"      # the design's layout: q_4_vec cosine, lexical with idf, keyword index on lex_terms
CTL="${P}ctl"    # control: same vectors, lexical WITHOUT the idf modifier, NO payload indexes
create "$DS" '{"vectors":{"q_4_vec":{"size":4,"distance":"Cosine"}},"sparse_vectors":{"lexical":{"modifier":"idf"}},"on_disk_payload":true}'
create "$CTL" '{"vectors":{"q_4_vec":{"size":4,"distance":"Cosine"}},"sparse_vectors":{"lexical":{}},"on_disk_payload":true}'
for f in 'lex_terms:keyword' 'doc_id:keyword' 'kb_id:keyword' 'available_int:integer'; do
  req PUT "/collections/$DS/index?wait=true" "{\"field_name\":\"${f%%:*}\",\"field_schema\":\"${f#*:}\"}"
done

POINTS='{"points":[
{"id":1,"vector":{"q_4_vec":[1,0,0,0],"lexical":{"indices":[1001,1002,1003],"values":[1,1,1]}},"payload":{"id":"c1","kb_id":"kbA","doc_id":"d1","available_int":1,"lex_terms":["alpha","beta","gamma"]}},
{"id":2,"vector":{"q_4_vec":[0.9,0.1,0,0],"lexical":{"indices":[1001,1002],"values":[1,1]}},"payload":{"id":"c2","kb_id":"kbA","doc_id":"d1","available_int":1,"lex_terms":["alpha","beta"]}},
{"id":3,"vector":{"q_4_vec":[0.6,0.8,0,0],"lexical":{"indices":[1001],"values":[1]}},"payload":{"id":"c3","kb_id":"kbA","doc_id":"d2","available_int":1,"lex_terms":["alpha"]}},
{"id":4,"vector":{"q_4_vec":[0,0,1,0],"lexical":{"indices":[1004],"values":[1]}},"payload":{"id":"c4","kb_id":"kbA","doc_id":"d2","available_int":1,"lex_terms":["delta"]}},
{"id":5,"vector":{"lexical":{"indices":[1001,1005],"values":[1,1]}},"payload":{"id":"c5","kb_id":"kbA","doc_id":"d3","available_int":1,"lex_terms":["alpha","rare"]}},
{"id":6,"vector":{"q_4_vec":[0.5,0.5,0.5,0.5],"lexical":{"indices":[1002,1003],"values":[1,1]}},"payload":{"id":"c6","kb_id":"kbA","doc_id":"d3","available_int":1,"lex_terms":["beta","gamma"]}},
{"id":7,"vector":{"q_4_vec":[0.2,0.1,0.9,0.1],"lexical":{"indices":[1003],"values":[1]}},"payload":{"id":"c7","kb_id":"kbB","doc_id":"d9","available_int":1,"lex_terms":["gamma"]}}
]}'

say ""
say "=== G4: a collection with one named dense vector accepts points that omit it (point 5 has only lexical)"
req PUT "/collections/$DS/points?wait=true" "$POINTS"
req PUT "/collections/$CTL/points?wait=true" "$POINTS"
req POST "/collections/$DS/points" '{"ids":[5,1],"with_payload":["id"],"with_vector":true}'
say "--- G4b: a point with no vector at all (empty vector map)"
req PUT "/collections/$DS/points?wait=true" '{"points":[{"id":8,"vector":{},"payload":{"id":"c8","kb_id":"kbA","doc_id":"d4","available_int":1,"lex_terms":[]}}]}'
req POST "/collections/$DS/points" '{"ids":[8],"with_payload":["id"],"with_vector":true}'
say "--- G4c: a dense query after the vectorless points (expect 1,2,3,6,4 by cosine; 5 and 8 absent)"
req POST "/collections/$DS/points/query" '{"query":[1,0,0,0],"using":"q_4_vec","filter":{"must":[{"key":"kb_id","match":{"value":"kbA"}}]},"limit":10,"with_payload":["id"]}'

# The lexical filter of design 3.4: one clause per query_string clause, min_should over clauses.
# Clauses: (alpha) OR (beta) OR phrase "beta gamma" (all of its terms), at least 2 of 3.
# Expected in kbA: 1 (3 clauses), 2 (alpha, beta), 6 (beta, phrase). Not 3 (alpha only), 4, 5 (alpha only), 8.
LEXF='{"must":[{"key":"kb_id","match":{"value":"kbA"}}],"min_should":{"conditions":[{"key":"lex_terms","match":{"any":["alpha"]}},{"key":"lex_terms","match":{"any":["beta"]}},{"must":[{"key":"lex_terms","match":{"value":"beta"}},{"key":"lex_terms","match":{"value":"gamma"}}]}],"min_count":2}}'

say ""
say "=== G1: min_should over keyword match conditions on an array field, with a nested phrase clause"
req POST "/collections/$DS/points/scroll" "{\"filter\":$LEXF,\"limit\":20,\"with_payload\":[\"id\",\"lex_terms\"]}"
req POST "/collections/$DS/points/count" "{\"filter\":$LEXF,\"exact\":true}"
say "--- G1 control: min_count 1 must widen the set to 1,2,3,5,6"
LEXF1=$(printf '%s' "$LEXF" | sed 's/"min_count":2/"min_count":1/')
req POST "/collections/$DS/points/scroll" "{\"filter\":$LEXF1,\"limit\":20,\"with_payload\":[\"id\"]}"
say "--- G1 control: the same filter on the collection WITHOUT a keyword index on lex_terms"
req POST "/collections/$CTL/points/scroll" "{\"filter\":$LEXF,\"limit\":20,\"with_payload\":[\"id\"]}"
req POST "/collections/$CTL/points/count" "{\"filter\":$LEXF,\"exact\":true}"

say ""
say "=== G2a: sparse query on lexical (modifier idf) with the G1 filter"
req POST "/collections/$DS/points/query" "{\"query\":{\"indices\":[1001,1002,1003],\"values\":[1,1,1]},\"using\":\"lexical\",\"filter\":$LEXF,\"limit\":10,\"with_payload\":[\"id\"]}"
say "--- G2b: idf has an effect. Query alpha+gamma, no lexical filter. alpha is in 4 kbA points, gamma in 2:"
say "    with idf, 6 (gamma only) must outrank 3 (alpha only); in the control (no modifier) they tie"
req POST "/collections/$DS/points/query" '{"query":{"indices":[1001,1003],"values":[1,1]},"using":"lexical","filter":{"must":[{"key":"kb_id","match":{"value":"kbA"}}]},"limit":10,"with_payload":["id"]}'
req POST "/collections/$CTL/points/query" '{"query":{"indices":[1001,1003],"values":[1,1]},"using":"lexical","filter":{"must":[{"key":"kb_id","match":{"value":"kbA"}}]},"limit":10,"with_payload":["id"]}'
say "--- G2c: dense query with the same filter and score_threshold 0.95 (expect 1 and 2 only; 6 matches the filter, cosine 0.5)"
req POST "/collections/$DS/points/query" "{\"query\":[1,0,0,0],\"using\":\"q_4_vec\",\"filter\":$LEXF,\"score_threshold\":0.95,\"limit\":10,\"with_payload\":[\"id\"]}"
say "--- G2c control: no threshold (expect 1, 2, 6)"
req POST "/collections/$DS/points/query" "{\"query\":[1,0,0,0],\"using\":\"q_4_vec\",\"filter\":$LEXF,\"limit\":10,\"with_payload\":[\"id\"]}"

say ""
say "=== G3: dense query restricted to point ids returns each id's similarity (q = [1,0.2,0,0])"
say "    ids 1,3,4,5,7: 5 has no dense vector; 7 is in kbB (scope filter must drop it)"
req POST "/collections/$DS/points/query" '{"query":[1,0.2,0,0],"using":"q_4_vec","filter":{"must":[{"has_id":[1,3,4,5,7]},{"key":"kb_id","match":{"value":"kbA"}}]},"limit":5,"params":{"exact":true},"with_payload":["id"]}'
say "--- G3 control: without has_id (expect more ids than the list)"
req POST "/collections/$DS/points/query" '{"query":[1,0.2,0,0],"using":"q_4_vec","filter":{"must":[{"key":"kb_id","match":{"value":"kbA"}}]},"limit":10,"params":{"exact":true},"with_payload":["id"]}'

say ""
say "=== G5: disk and memory of an empty and of a small dataset collection (synthetic points)"
req GET "/metrics" | grep -E '^(memory_|process_|collections_total|>>>|<<<)' || true
EMPTY="${P}empty"
create "$EMPTY" '{"vectors":{"q_1024_vec":{"size":1024,"distance":"Cosine"}},"sparse_vectors":{"lexical":{"modifier":"idf"}},"on_disk_payload":true}'
for f in 'lex_terms:keyword' 'doc_id:keyword' 'kb_id:keyword' 'available_int:integer'; do
  req PUT "/collections/$EMPTY/index?wait=true" "{\"field_name\":\"${f%%:*}\",\"field_schema\":\"${f#*:}\"}"
done
req GET "/collections/$EMPTY"
SMALL="${P}small"
create "$SMALL" '{"vectors":{"q_1024_vec":{"size":1024,"distance":"Cosine"}},"sparse_vectors":{"lexical":{"modifier":"idf"}},"on_disk_payload":true}'
for f in 'lex_terms:keyword' 'doc_id:keyword' 'kb_id:keyword' 'available_int:integer'; do
  req PUT "/collections/$SMALL/index?wait=true" "{\"field_name\":\"${f%%:*}\",\"field_schema\":\"${f#*:}\"}"
done
# 400 synthetic chunks: 1024-dim vector, ~60 lexical terms, ~1.5 KB of text in content and token fields.
i=0
while [ $i -lt 4 ]; do
  awk -v base=$((i*100)) 'BEGIN{
    srand(base+7); printf "{\"points\":[";
    for(p=0;p<100;p++){ id=base+p+1; if(p) printf ",";
      printf "{\"id\":%d,\"vector\":{\"q_1024_vec\":[", id;
      for(d=0;d<1024;d++){ if(d) printf ","; printf "%.5f", rand()-0.5 }
      printf "],\"lexical\":{\"indices\":["; for(t=0;t<60;t++){ if(t) printf ","; printf "%d", id*100+t }
      printf "],\"values\":["; for(t=0;t<60;t++){ if(t) printf ","; printf "%.3f", 1+rand() } printf "]}},";
      txt=""; for(w=0;w<120;w++){ txt=txt sprintf("word%04d ", int(rand()*5000)) }
      printf "\"payload\":{\"id\":\"chunk%05d\",\"kb_id\":\"kbS\",\"doc_id\":\"doc%02d\",\"available_int\":1,", id, id%10;
      printf "\"docnm_kwd\":\"synthetic.pdf\",\"title_tks\":\"synthetic pdf\",\"content_with_weight\":\"%s\",", txt;
      printf "\"content_ltks\":\"%s\",\"content_sm_ltks\":\"%s\",\"page_num_int\":[1],\"position_int\":[[1,10,20,30,40]],", txt, txt;
      printf "\"lex_terms\":["; for(t=0;t<60;t++){ if(t) printf ","; printf "\"t%d\"", id*100+t } printf "]}}"
    }
    printf "]}" }' > /tmp/batch.json
  r=$(curl -sS -X PUT "$QD/collections/$SMALL/points?wait=true" -H 'Content-Type: application/json' --data-binary @/tmp/batch.json -w ' HTTP %{http_code}')
  say "upsert batch $i (100 synthetic points): $r"
  i=$((i+1))
done
req GET "/collections/$SMALL"
req GET "/metrics" | grep -E '^(memory_|process_|collections_total|>>>|<<<)' || true
say ""
say "=== G5 disk: measured from the host with docker exec qdrant-go du (see the evidence file); pausing 7 s (flush_interval_sec 5)"
sleep 7
req GET "/collections/$SMALL"
say "COLLECTIONS_FOR_DU: $EMPTY $SMALL"
# Hold the collections until the host has measured them (the host creates /signal/done when finished).
n=0
while [ ! -e /signal/done ] && [ $n -lt 120 ]; do sleep 1; n=$((n+1)); done
say "du wait ended after $n s"
