#!/usr/bin/env bash
# run_search.sh OUT DATASET_ID QUESTION — WP3 A-search on the WP9 throwaway: point the search app at DATASET_ID
# (WP3's search_update.json body, stub chat model), begin a script stub run (one reply keyed on the known sentence,
# a distinct default), call POST /searches/<id>/completions (SSE), always end the stub run, save the SSE, the stub
# summary, transcript and request bodies, and the API log window.
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp9acc; . $W/lib.sh
O=$1; DS=$2; Q=$3; RUN=wp9-a-search-$(date -u +%H%M%S); mkdir -p $O
python3 -I -c "
import json,sys
s=json.load(open('$W/search_update.json')); s['name']='wp9acc-search-brennholt'; s['search_config']['kb_ids']=['$DS']
json.dump(s,open('$O/search_put.json','w'),indent=1)
json.dump({'question':sys.argv[1]},open('$O/search_completion_req.json','w'))" "$Q"
AJ PUT /searches/$SEARCH $O/search_put.json > $O/search_put_resp.json
cat > $O/stub_begin_req.json <<EOF
{"mode":"script","replies":[{"contains":"fifty-three grey herons","text":"WP9-STUB-ANSWER-A-SEARCH: the keeper counted fifty-three grey herons."}],"default":"WP9-STUB-DEFAULT-NO-CHUNK"}
EOF
ST $STUB/_run > $O/stub_state_before.json
trap 'stub_end $RUN > $O/stub_end_summary.json' EXIT
stub_begin $RUN $O/stub_begin_req.json > $O/stub_begin.json || { trap - EXIT; exit 1; }
SINCE=$(date -u +%FT%T.%NZ); echo "$SINCE" > $O/window_since.txt
AJ POST /searches/$SEARCH/completions $O/search_completion_req.json > $O/search_sse.txt
sleep 2
stub_end $RUN > $O/stub_end_summary.json; trap - EXIT
ST $STUB/_run > $O/stub_state_after.json
cp $TRANSCRIPTS/$RUN.jsonl $O/stub_transcript.jsonl; cp $TRANSCRIPTS/$RUN.bodies.jsonl $O/stub_bodies.jsonl
UNTIL=$(date -u +%FT%T.%NZ); echo "$UNTIL" > $O/window_until.txt
timeout 60 rtk proxy docker logs --since $SINCE --until $UNTIL ragflow-go-app-api-1 > $O/api_window.txt 2>&1
{ echo "window $SINCE .. $UNTIL"; echo "lines $(wc -l < $O/api_window.txt)";
  for p in 'fork query worker call failed' 'fork_retrieval' 'fork_profile_mixed' 'qdrant contract operation unsupported' 'refus' 'ChatStreamlyWithSender' 'AskService' 'panic' 'traceback' 'byte drift'; do echo "grep -ci '$p': $(grep -ci "$p" $O/api_window.txt)"; done; } > $O/api_window_counts.txt
cat $O/stub_begin.json; echo; cat $O/stub_end_summary.json; echo; cat $O/api_window_counts.txt; tail -c 1500 $O/search_sse.txt
