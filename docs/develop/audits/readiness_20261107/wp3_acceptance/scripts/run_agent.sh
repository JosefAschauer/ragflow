#!/usr/bin/env bash
# run_agent.sh OUT DATASET_ID QUESTION — A-agent cell: point the canvas's Retrieval at DATASET_ID, take a /retrieval
# reference for QUESTION, run POST /agentbots/<canvas>/completions under the beta token, save the SSE and the API log window.
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp3acc; . $W/lib.sh
O=$1; DS=$2; Q=$3; mkdir -p $O
python3 -I -c "
import json,sys
c=json.load(open('$W/canvas_create.json')); d=c['dsl']
d['components']['Retrieval:Varn']['obj']['params']['kb_ids']=['$DS']
json.dump({'title':c['title'],'dsl':d},open('$O/agent_put.json','w'),indent=1)
json.dump({'question':sys.argv[1],'dataset_ids':['$DS']},open('$O/retrieval_req.json','w'))
json.dump({'question':sys.argv[1],'session_id':''},open('$O/agentbot_req.json','w'))" "$Q"
AJ PUT /agents/$CANVAS $O/agent_put.json > $O/agent_put_resp.json
AJ POST /retrieval $O/retrieval_req.json > $O/retrieval_resp.json
sleep 2
SINCE=$(date -u +%FT%T.%NZ); echo "$SINCE" > $O/window_since.txt
BETA=$(python3 -I -c "import json;print(json.load(open('$W/beta_token.secret.json'))['data']['beta'])")
{ printf 'Bearer %s\n' "$BETA"; cat $O/agentbot_req.json; } | timeout 600 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -N -m 580 -w '\nHTTP %{http_code} %{time_total}s\n' -X POST -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B/agentbots/$CANVAS/completions'" > $O/agentbot_sse.txt
unset BETA
sleep 3
UNTIL=$(date -u +%FT%T.%NZ); echo "$UNTIL" > $O/window_until.txt
timeout 60 rtk proxy docker logs --since $SINCE --until $UNTIL ragflow-go-app-api-1 > $O/api_window.txt 2>&1
{ echo "window $SINCE .. $UNTIL"; echo "lines $(wc -l < $O/api_window.txt)";
  for p in 'fork query' 'fork query worker call failed' 'fork_retrieval' 'fork_profile_mixed' 'qdrant contract operation unsupported' 'refus' 'ERROR' 'panic' 'traceback' 'byte drift'; do echo "grep -ci '$p': $(grep -ci "$p" $O/api_window.txt)"; done; } > $O/api_window_counts.txt
cat $O/api_window_counts.txt; tail -c 300 $O/agentbot_sse.txt
