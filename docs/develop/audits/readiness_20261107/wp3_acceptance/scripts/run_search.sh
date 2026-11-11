#!/usr/bin/env bash
# run_search.sh OUT DATASET_ID QUESTION — A-search cell: point the search app at DATASET_ID, begin a strict stub run,
# call POST /searches/<id>/completions (SSE), always end the stub run, save the SSE, the stub summary and the API log window.
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp3acc; . $W/lib.sh
O=$1; DS=$2; Q=$3; RUN=wp3-a-search-$(date -u +%H%M%S); mkdir -p $O
python3 -I -c "
import json,sys
s=json.load(open('$W/search_update.json')); s['search_config']['kb_ids']=['$DS']
json.dump(s,open('$O/search_put.json','w'),indent=1)
json.dump({'question':sys.argv[1]},open('$O/search_completion_req.json','w'))" "$Q"
AJ PUT /searches/$SEARCH $O/search_put.json > $O/search_put_resp.json
S() { timeout 40 docker exec ragflow-go-app-api-1 curl -sS -m 30 "$@"; }
S http://chat-stub:18090/_run > $O/stub_state_before.json
S -X PUT -H 'Content-Type: application/json' -d '{"mode":"strict"}' http://chat-stub:18090/_run/$RUN > $O/stub_begin.json
SINCE=$(date -u +%FT%T.%NZ); echo "$SINCE" > $O/window_since.txt
AJ POST /searches/$SEARCH/completions $O/search_completion_req.json > $O/search_sse.txt
sleep 2
S -X DELETE http://chat-stub:18090/_run/$RUN > $O/stub_end_summary.json
S http://chat-stub:18090/_run > $O/stub_state_after.json
cp /home/jo/rf/ragflow_go/.runtime/chat-stub/transcripts/$RUN.jsonl $O/stub_transcript.jsonl 2>/dev/null
UNTIL=$(date -u +%FT%T.%NZ); echo "$UNTIL" > $O/window_until.txt
timeout 60 rtk proxy docker logs --since $SINCE --until $UNTIL ragflow-go-app-api-1 > $O/api_window.txt 2>&1
{ echo "window $SINCE .. $UNTIL"; echo "lines $(wc -l < $O/api_window.txt)";
  for p in 'fork query' 'fork query worker call failed' 'fork_retrieval' 'fork_profile_mixed' 'qdrant contract operation unsupported' 'refus' 'ChatStreamlyWithSender' 'AskService' 'panic' 'traceback' 'byte drift'; do echo "grep -ci '$p': $(grep -ci "$p" $O/api_window.txt)"; done; } > $O/api_window_counts.txt
cat $O/stub_begin.json; echo; cat $O/stub_end_summary.json; echo; cat $O/api_window_counts.txt; tail -c 1500 $O/search_sse.txt
