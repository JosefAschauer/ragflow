#!/usr/bin/env bash
# run_abstain.sh OUT — A-abstain on the throwaway, inside the api container (both api and ingestor mount the store):
# two exports started together (the second must meet the first's lock: abstain_busy), a third export alone, the A/B
# with the stub chat model (expected: no labelled candidates → hint, exit 1, no model call), R8, the store files, and
# a stub run around it all that must record zero requests.
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp9acc; . $W/lib.sh
O=$1; mkdir -p $O; RUN=wp9-a-abstain-$(date -u +%H%M%S)
X() { timeout 600 docker exec ragflow-go-app-api-1 /ragflow-go/bin/ragflow_server -f /ragflow-go/lab-conf/service_conf.yaml --log-level info "$@"; }
echo '{"mode":"script","replies":[],"default":null}' > $O/stub_begin_req.json
trap 'stub_end $RUN > $O/stub_end_summary.json' EXIT
stub_begin $RUN $O/stub_begin_req.json > $O/stub_begin.json || { trap - EXIT; exit 1; }
SINCE=$(date -u +%FT%T.%NZ); echo "$SINCE" > $O/window_since.txt
s=$(date +%s.%N)
( X --fork-abstain=export --dataset $KB > $O/export1_out.txt 2>&1; echo "exit $? at $(date -u +%T.%N | cut -c1-12)" >> $O/export1_out.txt ) &
P1=$!
sleep 3
X --fork-abstain=export --dataset $KB > $O/export2_concurrent_out.txt 2>&1; echo "exit $? at $(date -u +%T.%N | cut -c1-12)" >> $O/export2_concurrent_out.txt
wait $P1; echo "export1 seconds $(python3 -I -c "import time;print(round(time.time()-$s,1))")" > $O/durations.txt
s=$(date +%s.%N)
X --fork-abstain=export --dataset $KB > $O/export3_out.txt 2>&1; echo "exit $? at $(date -u +%T.%N | cut -c1-12)" >> $O/export3_out.txt
echo "export3 seconds $(python3 -I -c "import time;print(round(time.time()-$s,1))")" >> $O/durations.txt
X --fork-abstain=ab --dataset $KB --model lab-chat-stub@chat-stub@OpenAI-API-Compatible > $O/ab_out.txt 2>&1; echo "exit $?" >> $O/ab_out.txt
AG /datasets/$KB/abstain_eval > $O/r8_resp.json
timeout 20 docker exec ragflow-go-app-api-1 sh -c 'cd /ragflow-go/eval-store && find . -type f | sort | xargs sha256sum; ls -la artifact_gold 2>&1; for f in artifact_gold/*.json; do echo "== $f"; head -c 1500 "$f"; echo; done' > $O/store_files.txt
stub_end $RUN > $O/stub_end_summary.json; trap - EXIT
UNTIL=$(date -u +%FT%T.%NZ); echo "$UNTIL" > $O/window_until.txt
timeout 60 rtk proxy docker logs --since $SINCE --until $UNTIL ragflow-go-app-api-1 > $O/api_window.txt 2>&1
for f in export1_out export2_concurrent_out export3_out ab_out; do echo "== $f"; tail -n 12 $O/$f.txt | cut -c1-400; done
cat $O/durations.txt; echo "R8: $(head -c 800 $O/r8_resp.json)"; cat $O/stub_end_summary.json; echo; cat $O/store_files.txt | head -40
echo "api window lines $(wc -l < $O/api_window.txt); panic/traceback/byte drift: $(grep -ciE 'panic|traceback|byte drift' $O/api_window.txt)"
