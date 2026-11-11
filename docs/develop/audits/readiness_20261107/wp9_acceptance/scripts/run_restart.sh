#!/usr/bin/env bash
# run_restart.sh OUT — A-restart: R7/R3 and store hashes before, preflight, the one authorised api recreate, wait for
# the five fork pools ready (5 min bound), then R7/R3 and store hashes after.
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp9acc; . $W/lib.sh
O=$1; mkdir -p $O
store() { timeout 20 docker exec ragflow-go-app-api-1 sh -c 'cd /ragflow-go/eval-store && find . -type f | sort | xargs sha256sum'; }
AG "/datasets/$KB/evaluation?mode=retrieval" > $O/r7_before.json
AG "/datasets/$KB/coverage?symbol_map=chemistry" > $O/r3_before.json
store > $O/store_hashes_before.txt
timeout 10 docker inspect -f '{{.Id}} {{.State.StartedAt}}' ragflow-go-app-api-1 > $O/api_container_before.txt
{
echo "preflight $(date -u +%FT%TZ)"
echo "active ingestion_task: $(SQL "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')")"
echo "active task rows (non-empty type, not visual_graph_due, 0<=progress<1): $(SQL "select count(*) from task where task_type<>'' and task_type<>'visual_graph_due' and progress>=0 and progress<1")"
echo "stub: $(ST $STUB/_run)"
} | tee $O/preflight.txt
grep -q 'active ingestion_task: 0' $O/preflight.txt && grep -q 'progress<1): 0' $O/preflight.txt || { echo "preflight not clean, no recreate"; exit 1; }
cd /home/jo/rf/ragflow_go
SINCE=$(date -u +%FT%TZ); echo "$SINCE" > $O/recreate_at.txt
timeout 300 docker compose -f docker/compose.go-app.yml -p ragflow-go-app up -d --no-deps --pull never --force-recreate api > $O/recreate_out.txt 2>&1
echo "compose exit $?" >> $O/recreate_out.txt
for i in $(seq 1 60); do n=$(timeout 30 rtk proxy docker logs --since $SINCE ragflow-go-app-api-1 2>&1 | grep -c "fork worker ready"); [ "$n" -ge 5 ] && break; sleep 5; done
echo "fork worker ready lines: $n at $(date -u +%T)" > $O/ready.txt
timeout 30 rtk proxy docker logs --since $SINCE ragflow-go-app-api-1 2>&1 | grep -E "fork worker ready|fork probe workers started" | cut -c1-300 >> $O/ready.txt
timeout 10 docker inspect -f '{{.Id}} {{.State.StartedAt}} restarts={{.RestartCount}}' ragflow-go-app-api-1 > $O/api_container_after.txt
timeout 20 docker exec ragflow-go-app-api-1 sha256sum /ragflow-go/bin/ragflow_server >> $O/api_container_after.txt
AG "/datasets/$KB/evaluation?mode=retrieval" > $O/r7_after.json
AG "/datasets/$KB/coverage?symbol_map=chemistry" > $O/r3_after.json
AG "/datasets/$KB/coverage" > $O/r3_nomap_after.json
AG "/datasets/$KB/gold_cases" > $O/r4_after.json
store > $O/store_hashes_after.txt
cat $O/recreate_out.txt $O/ready.txt $O/api_container_before.txt $O/api_container_after.txt
diff $O/store_hashes_before.txt $O/store_hashes_after.txt && echo "store hashes unchanged"
python3 -I -c "
import json
for n in ('r7_before','r7_after','r3_before','r3_after','r3_nomap_after'):
  d=json.load(open('$O/'+n+'.json')); x=d.get('data') or {}
  print(n,d['code'],x.get('status'),x.get('done'),x.get('total'),x.get('summary'),x.get('started_at'),x.get('finished_at'))
a=json.load(open('$O/r7_before.json'))['data']; b=json.load(open('$O/r7_after.json'))['data']; print('R7 equal before/after:',a==b)
a=json.load(open('$O/r3_before.json'))['data']; b=json.load(open('$O/r3_after.json'))['data']; print('R3 equal before/after:',a==b)
d=json.load(open('$O/r4_after.json'));print('R4 after',d['code'],{k:len(v) for k,v in (d.get('data') or {}).items()})"
