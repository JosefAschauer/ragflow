#!/usr/bin/env bash
# run_mem.sh OUT — A-mem: a second chemistry coverage run with one interactive /retrieval and one stub-answered chat
# turn in flight. memory.peak is absent on this kernel (5.15), so the api cgroup's memory.current is sampled every
# 0.5 s for the whole window; memory.events and each fork worker's VmHWM are read before and after.
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp9acc; . $W/lib.sh
O=$1; mkdir -p $O; RUN=wp9-a-mem-$(date -u +%H%M%S)
hwm() { timeout 20 docker exec ragflow-go-app-api-1 sh -c 'for p in /proc/[0-9]*; do c=$(tr "\0" " " < $p/cmdline 2>/dev/null); case "$c" in *canonical_*|*ragflow_server*) echo "${p#/proc/} $(echo $c | cut -c1-60) $(grep -E "VmHWM|VmRSS" $p/status | tr -s " \t" " " | tr "\n" " ")";; esac; done; echo "memory.events: $(tr "\n" " " < /sys/fs/cgroup/memory.events)"; echo "memory.max: $(cat /sys/fs/cgroup/memory.max)"; ls /sys/fs/cgroup/memory.peak 2>&1'; }
hwm > $O/hwm_before.txt
cat > $O/stub_begin_req.json <<EOF
{"mode":"script","replies":[{"contains":"fifty-three grey herons","text":"WP9-STUB-ANSWER-A-MEM: the keeper counted fifty-three grey herons [ID:0]."}],"default":"WP9-STUB-DEFAULT-NO-CHUNK"}
EOF
stub_begin $RUN $O/stub_begin_req.json > $O/stub_begin.json || exit 1
SINCE=$(date -u +%FT%T.%NZ); echo "$SINCE" > $O/window_since.txt
( end=$(( $(date +%s) + 600 )); while [ ! -f $W/mem.stop ] && [ $(date +%s) -lt $end ]; do echo "$(date -u +%T.%N | cut -c1-12) $(timeout 5 docker exec ragflow-go-app-api-1 cat /sys/fs/cgroup/memory.current)"; sleep 0.5; done ) > $O/memory_current_samples.txt &
SAMPLER=$!
echo '{"symbol_map":"chemistry"}' > $O/coverage_post_req.json
echo "{\"question\":\"How many grey herons did the lighthouse keeper count?\",\"dataset_ids\":[\"$KB\"]}" > $O/retrieval_req.json
echo "{\"chat_id\":\"$CHAT\",\"question\":\"How many grey herons did the lighthouse keeper of Brennholt count?\",\"stream\":true}" > $O/chat_req.json
AJ POST /datasets/$KB/coverage $O/coverage_post_req.json > $O/coverage_post_resp.json &
P1=$!
AJ POST /retrieval $O/retrieval_req.json > $O/retrieval_resp.json &
P2=$!
AJ POST /chat/completions $O/chat_req.json > $O/chat_sse.txt &
P3=$!
wait $P1 $P2 $P3; echo "calls returned $(date -u +%T.%N | cut -c1-12)" > $O/calls_returned.txt
end=$(( $(date +%s) + 900 ))
while :; do
  AG "/datasets/$KB/coverage?symbol_map=chemistry" > $O/coverage_get.json
  st=$(python3 -I -c "import json;d=json.load(open('$O/coverage_get.json'));x=d.get('data') or {};print(x.get('status'),x.get('done'),x.get('total'))")
  echo "$(date -u +%T) $st" >> $O/coverage_poll.txt
  case "$st" in running*) ;; *) break;; esac
  [ $(date +%s) -gt $end ] && break; sleep 3
done
sleep 2; touch $W/mem.stop; wait $SAMPLER; rm -f $W/mem.stop
stub_end $RUN > $O/stub_end_summary.json
UNTIL=$(date -u +%FT%T.%NZ); echo "$UNTIL" > $O/window_until.txt
hwm > $O/hwm_after.txt
cp $TRANSCRIPTS/$RUN.jsonl $O/stub_transcript.jsonl; cp $TRANSCRIPTS/$RUN.bodies.jsonl $O/stub_bodies.jsonl
timeout 60 rtk proxy docker logs --since $SINCE --until $UNTIL ragflow-go-app-api-1 > $O/api_window.txt 2>&1
for e in answer-chat-egress answer-rerank-egress jina-egress; do echo "== $e"; timeout 60 rtk proxy docker logs --since $SINCE --until $UNTIL ragflow-go-egress-$e-1 2>&1 | tail -n 50; done > $O/egress_window.txt
{ echo "window $SINCE .. $UNTIL"; echo "lines $(wc -l < $O/api_window.txt)";
  for p in 'fork answer turn' 'fork worker ended' 'rss' 'oom' 'kill' 'refus' 'panic' 'traceback' 'byte drift'; do echo "grep -ci '$p': $(grep -ci "$p" $O/api_window.txt)"; done
  python3 -I -c "
v=[(l.split()[0],int(l.split()[1])) for l in open('$O/memory_current_samples.txt') if len(l.split())==2 and l.split()[1].isdigit()]
m=max(v,key=lambda x:x[1]); print('samples',len(v),'max memory.current',m[1],'bytes =',round(m[1]/2**20,1),'MiB at',m[0],'; limit 11264 MiB')"; } > $O/summary.txt
cat $O/summary.txt; tail -2 $O/coverage_poll.txt; cat $O/stub_end_summary.json; echo; tail -c 600 $O/chat_sse.txt; echo; head -c 300 $O/retrieval_resp.json
