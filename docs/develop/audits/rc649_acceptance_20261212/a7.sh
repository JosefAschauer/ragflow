#!/usr/bin/env bash
# A7: restart the ingestor gracefully three times during one long batch. The batch is held by the editor-500 rule
# (every "final editor" reply, 0-2 of stub_script_v2.json, answers HTTP 500, so the merge sits in retries for about
# 60 s). The batch is doc_disabled(d4), so A2's d2/d3 toggles stay meaningful. Before each stop a gate proves the hold
# (no ack/failed line, live claim_token, 500s in the stub transcript). Each stop is `docker stop -t 60`; its exit code
# and duration show whether it was graceful (137 = killed, not an A7 data point). The stub run is swapped only while
# the ingestor is down; the third start runs on a clean run and must complete.
# Pass (design §4 A7): never failed; claim_attempts 0 after each stop; the next claim comes before the lease the stop
# released would have expired (claim_expires_at read just before the stop).
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/lib.sh"
ING=ragflow-go-app-ingestor-1
P=$O/a7; mkdir -p "$P"
now() { date -u +%Y-%m-%dT%H:%M:%S.%3NZ; }
spec() { python3 -I -c "
import json,sys;d=json.load(open(sys.argv[1]))
if sys.argv[2]=='hold': d['fail']=[{'kind':'batch','reply':i,'action':'http500'} for i in (0,1,2)]
print(json.dumps(d))" "$D/stub_script_v2.json" "$1"; }
# wlines <since>: W's scheduler lines since a time, compact
wlines() { ilog "$1" | grep -a "$KB_W" | python3 -I -c '
import sys,json,re
for l in sys.stdin:
    m=re.search(r"\{.*",l); j=json.loads(m.group(0)) if m else {}
    msg=l.split("\t")[3].split("{")[0].strip() if l.count("\t")>=3 else l[24:90]
    print(l[11:23], msg[:60], "att=%s"%j.get("claim_attempts"), [(e["doc_id"][:6],e["event_type"]) for e in j.get("batch",[])])'; }
nclaim() { ilog "$1" | grep -a "$KB_W" | grep -ac "claimed dataset batch"; }
row() { SQL "SELECT state,claim_attempts,LEFT(claim_token,8),DATE_FORMAT(claim_expires_at,'%H:%i:%s.%f'),(SELECT COUNT(*) FROM knowledge_compile_docs_inflight i WHERE i.dataset_id=d.dataset_id),(SELECT COUNT(*) FROM knowledge_compile_docs_backlog b WHERE b.dataset_id=d.dataset_id) FROM knowledge_compile_docs d WHERE dataset_id='$KB_W'" | tail -1; }
s500() { timeout 20 docker exec ragflow-go-chat-stub-chat-stub-1 sh -c "grep -c '\"status\": 500' /transcripts/$1.jsonl || true" 2>/dev/null | head -1; }
die() { echo "ABORT: $*" | tee -a "$P/result.txt"; exit 1; }
echo "a7 start $(now)" > "$P/result.txt"
[ "$(docker inspect -f '{{.State.Running}}' $ING)" = true ] || die "ingestor not running"
[ "$(row | awk -F'\t' '{print $1,$2,$5,$6}')" = "completed 0 0 0" ] || die "W not idle: $(row)"
RUN=rc649a7h1; STUB begin $RUN "$(spec hold)" | tee -a "$P/result.txt"
T0=$(now); echo "$T0" > "$P/t0.txt"
python3 -I -c "import json,sys;json.dump({'doc_ids':[sys.argv[1]],'status':0},open(sys.argv[2],'w'))" "$DOC_D4" "$P/toggle_req.json"
AJ POST /datasets/$KB_W/documents/batch-update-status "$P/toggle_req.json" | tee "$P/toggle_resp.json"; echo
SINCE=$T0
for i in 1 2 3; do
  c_() { [ "$(nclaim "$SINCE")" -ge 1 ]; }
  waitfor 180 c_ || die "iter $i: no claim line since $SINCE"
  CL=$(ilog "$SINCE" | grep -a "$KB_W" | grep -a "claimed dataset batch" | head -1)
  CLT=$(echo "$CL" | cut -c1-23 | sed 's/ /T/')Z
  echo "iter $i claim $CLT (start/toggle at $SINCE)" | tee -a "$P/result.txt"
  # gate at claim+15 s
  sleep $(( 15 - ( $(date +%s) - $(date -d "$CLT" +%s) ) > 0 ? 15 - ( $(date +%s) - $(date -d "$CLT" +%s) ) : 0 ))
  G=$(ilog "$CLT" | grep -a "$KB_W" | grep -acE "acked dataset batch|batch processing failed|failed after the claim attempt cap")
  R=$(row); N5=$(s500 $RUN)
  echo "iter $i gate $(now): ack/fail lines=$G row=[$R] stub500=$N5" | tee -a "$P/result.txt"
  [ "$G" = 0 ] && [ -n "$(echo "$R" | awk -F'\t' '{print $3}')" ] && [ "$N5" -ge 1 ] || die "iter $i: hold not proven"
  sleep 7
  PRE=$(row); echo "iter $i pre-stop $(now): [$PRE]" | tee -a "$P/result.txt"
  S0=$(now); s0=$(date +%s.%N)
  timeout 90 docker stop -t 60 $ING >/dev/null; s1=$(date +%s.%N)
  EC=$(docker inspect -f '{{.State.ExitCode}}' $ING)
  POST=$(row)
  echo "iter $i stop at $S0 took $(python3 -c "print(round($s1-$s0,2))") s exit=$EC; post-stop: [$POST]" | tee -a "$P/result.txt"
  STUB end $RUN > "$P/stub_end_$RUN.json"; cat "$P/stub_end_$RUN.json" >> "$P/result.txt"
  if [ $i -lt 3 ]; then RUN=rc649a7h$((i+1)); STUB begin $RUN "$(spec hold)" >> "$P/result.txt"
  else RUN=rc649a7c; STUB begin $RUN "$(spec clean)" >> "$P/result.txt"; fi
  SINCE=$(now); docker start $ING >/dev/null; echo "iter $i start at $SINCE (stub run $RUN)" | tee -a "$P/result.txt"
done
c_() { [ "$(nclaim "$SINCE")" -ge 1 ]; }
waitfor 180 c_ || die "final: no claim line"
a_() { [ "$(ilog "$SINCE" | grep -a "$KB_W" | grep -ac "acked dataset batch")" -ge 1 ]; }
waitfor 180 a_ || echo "final: no ack within 180 s" | tee -a "$P/result.txt"
echo "final $(now): [$(row)]" | tee -a "$P/result.txt"
kc $KB_W >> "$P/result.txt"
STUB end $RUN > "$P/stub_end_$RUN.json"; cat "$P/stub_end_$RUN.json" >> "$P/result.txt"
wlines "$T0" | tee "$P/wlines.txt"
timeout 30 docker logs --since "$T0" $ING > "$P/ingestor_log.txt" 2>&1
echo "a7 end $(now)" >> "$P/result.txt"
