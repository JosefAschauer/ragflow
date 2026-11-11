#!/usr/bin/env bash
# run_cov.sh OUT [MAP] — A-cov: POST /datasets/$KB/coverage {"symbol_map": MAP} then poll GET every 3 s until the
# run leaves "running" (20 min bound). Saves the requests, the final result, the api log window and its counts, and
# the CPU ticks (utime+stime) of every fork worker before and after (a worker call writes no info line).
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp9acc; . $W/lib.sh
O=$1; MAP=${2:-chemistry}; mkdir -p $O
ticks() { timeout 20 docker exec ragflow-go-app-api-1 sh -c 'for p in /proc/[0-9]*; do c=$(tr "\0" " " < $p/cmdline 2>/dev/null); case "$c" in *canonical_*) set -- $(cut -d" " -f14,15 $p/stat); echo "${p#/proc/} $(echo $c | sed "s#.*/sidecar/##") utime=$1 stime=$2";; esac; done'; }
ticks > $O/worker_ticks_before.txt
echo "{\"symbol_map\":\"$MAP\"}" > $O/coverage_post_req.json
SINCE=$(date -u +%FT%T.%NZ); echo "$SINCE" > $O/window_since.txt
AJ POST /datasets/$KB/coverage $O/coverage_post_req.json > $O/coverage_post_resp.json
cat $O/coverage_post_resp.json; echo
end=$(( $(date +%s) + 1200 ))
while :; do
  AG "/datasets/$KB/coverage?symbol_map=$MAP" > $O/coverage_get.json
  st=$(python3 -I -c "import json;d=json.load(open('$O/coverage_get.json'));x=d.get('data') or {};print(x.get('status'),x.get('done'),x.get('total'))")
  echo "$(date -u +%T) $st" >> $O/coverage_poll.txt
  case "$st" in running*) ;; *) break;; esac
  [ $(date +%s) -gt $end ] && { echo "bound reached" >> $O/coverage_poll.txt; break; }
  sleep 3
done
UNTIL=$(date -u +%FT%T.%NZ); echo "$UNTIL" > $O/window_until.txt
ticks > $O/worker_ticks_after.txt
timeout 60 rtk proxy docker logs --since $SINCE --until $UNTIL ragflow-go-app-api-1 > $O/api_window.txt 2>&1
{ echo "window $SINCE .. $UNTIL"; echo "lines $(wc -l < $O/api_window.txt)";
  for p in 'fork probe' 'fork query worker call failed' 'probe' 'fork_retrieval' 'refus' 'oom' 'rss' 'panic' 'traceback' 'byte drift'; do echo "grep -ci '$p': $(grep -ci "$p" $O/api_window.txt)"; done; } > $O/api_window_counts.txt
tail -3 $O/coverage_poll.txt; cat $O/api_window_counts.txt
paste $O/worker_ticks_before.txt $O/worker_ticks_after.txt
