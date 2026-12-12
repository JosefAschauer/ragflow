#!/usr/bin/env bash
# A2: controlled claim interruption (design §4 A2, four steps). The kill window is the editor-500 hold (replies 0-2
# of stub_script_v2.json answer HTTP 500); the stub run is swapped only while the ingestor is down.
# (1) disable d2, wait for its ack (clean run); stop the ingestor gracefully.
# (2) ingestor down, hold run: enable d2, re-parse d1 -> backlog doc_enabled(d2), doc_deleted(d1); row `pending`
#     (A5b's state, observed directly here).
# (3) start; when the claim line lists both entries and the hold is proven, kill -9. Confirm in MySQL: claim_token
#     set, inflight holds the claimed entries.
# (4) ingestor down: disable d3; clean run; start. Then wait for the batches and d1's parse to settle.
# Afterwards the fixture is restored: d3 and d4 enabled (d2 is enabled by step 2), all under the clean run.
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/lib.sh"
ING=ragflow-go-app-ingestor-1
P=$O/a2; mkdir -p "$P"
QIP=172.20.0.2; C=chunks_ragflow_18ae692a25c011f0b40b0242ac140007_$KB_W
now() { date -u +%Y-%m-%dT%H:%M:%S.%3NZ; }
spec() { python3 -I -c "
import json,sys;d=json.load(open(sys.argv[1]))
if sys.argv[2]=='hold': d['fail']=[{'kind':'batch','reply':i,'action':'http500'} for i in (0,1,2)]
print(json.dumps(d))" "$D/stub_script_v2.json" "$1"; }
wlines() { ilog "$1" | grep -a "$KB_W" | python3 -I -c '
import sys,json,re
for l in sys.stdin:
    m=re.search(r"\{.*",l); j=json.loads(m.group(0)) if m else {}
    msg=l.split("\t")[3].split("{")[0].strip() if l.count("\t")>=3 else l[24:90]
    print(l[11:23], msg[:60], "att=%s"%j.get("claim_attempts"), [(e["doc_id"][:6],e["event_type"]) for e in j.get("batch",[])])'; }
nline() { ilog "$1" | grep -a "$KB_W" | grep -ac "$2"; }
row() { SQL "SELECT state,claim_attempts,LEFT(claim_token,8),DATE_FORMAT(claim_expires_at,'%H:%i:%s.%f'),(SELECT COUNT(*) FROM knowledge_compile_docs_inflight i WHERE i.dataset_id=d.dataset_id),(SELECT COUNT(*) FROM knowledge_compile_docs_backlog b WHERE b.dataset_id=d.dataset_id) FROM knowledge_compile_docs d WHERE dataset_id='$KB_W'" | tail -1; }
queues() { SQL "SELECT 'backlog',queue_position,LEFT(doc_id,6),event_type FROM knowledge_compile_docs_backlog WHERE dataset_id='$KB_W' ORDER BY queue_position; SELECT 'inflight',queue_position,LEFT(doc_id,6),event_type FROM knowledge_compile_docs_inflight WHERE dataset_id='$KB_W' ORDER BY queue_position;" | grep -v queue_position; }
d1st() { SQL "SELECT CONCAT('d1 doc progress=',d.progress,' chunk_num=',d.chunk_num,' task=',IFNULL(t.status,'-')) FROM document d LEFT JOIN ingestion_task t ON t.document_id=d.id WHERE d.id='$DOC_D1'" | tail -1; }
s500() { timeout 20 docker exec ragflow-go-chat-stub-chat-stub-1 sh -c "grep -c '\"status\": 500' /transcripts/$1.jsonl || true" 2>/dev/null | head -1; }
toggle() { python3 -I -c "import json,sys;json.dump({'doc_ids':[sys.argv[1]],'status':int(sys.argv[2])},open(sys.argv[3],'w'))" "$1" "$2" "$P/toggle_$3_req.json"
  AJ POST /datasets/$KB_W/documents/batch-update-status "$P/toggle_$3_req.json" | tee "$P/toggle_$3_resp.json"; echo; }
log() { echo "$*" | tee -a "$P/result.txt"; }
die() { log "ABORT: $*"; exit 1; }
stopg() { local s0 s1; s0=$(date +%s.%N); timeout 90 docker stop -t 60 $ING >/dev/null; s1=$(date +%s.%N)
  log "graceful stop took $(python3 -c "print(round($s1-$s0,2))") s exit=$(docker inspect -f '{{.State.ExitCode}}' $ING)"; }
echo "a2 start $(now)" > "$P/result.txt"
[ "$(docker inspect -f '{{.State.Running}}' $ING)" = true ] || die "ingestor not running"
[ "$(row | awk -F'\t' '{print $1,$2,$5,$6}')" = "completed 0 0 0" ] || die "W not idle: $(row)"
T0=$(now); echo "$T0" > "$P/t0.txt"
# (1)
RUN=rc649a2c1; STUB begin $RUN "$(spec clean)" >> "$P/result.txt"
toggle "$DOC_D2" 0 s1_disable_d2
a_() { [ "$(nline "$T0" "acked dataset batch")" -ge 1 ]; }
waitfor 120 a_ || die "step 1: no ack for doc_disabled(d2)"
sleep 1; log "step 1 acked; row=[$(row)]"
stopg
STUB end $RUN > "$P/stub_end_$RUN.json"
# (2)
RUN=rc649a2h; STUB begin $RUN "$(spec hold)" >> "$P/result.txt"
T2=$(now); log "step 2 at $T2 (ingestor down)"
toggle "$DOC_D2" 1 s2_enable_d2
python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$DOC_D1" "$P/s2_parse_req.json"
AJ POST /datasets/$KB_W/chunks "$P/s2_parse_req.json" | tee "$P/s2_parse_resp.json"; echo
sleep 2
log "step 2 row=[$(row)]  $(d1st)"; queues | tee -a "$P/result.txt"
# (3)
T3=$(now); docker start $ING >/dev/null; log "step 3 start at $T3"
c_() { [ "$(nline "$T3" "claimed dataset batch")" -ge 1 ]; }
waitfor 120 c_ || die "step 3: no claim line"
CL=$(ilog "$T3" | grep -a "$KB_W" | grep -a "claimed dataset batch" | head -1)
CLT=$(echo "$CL" | cut -c1-23 | sed 's/ /T/')Z
log "step 3 claim $CLT: $(wlines "$T3" | grep "claimed dataset batch" | head -1)"
sleep 8
G=$(ilog "$CLT" | grep -a "$KB_W" | grep -acE "acked dataset batch|batch processing failed|failed after the claim attempt cap")
R=$(row); N5=$(s500 $RUN)
log "step 3 gate $(now): ack/fail lines=$G row=[$R] stub500=$N5  $(d1st)"
[ "$G" = 0 ] && [ -n "$(echo "$R" | awk -F'\t' '{print $3}')" ] && [ "$N5" -ge 1 ] || die "step 3: hold not proven (repeat from 1 by hand)"
K=$(now); timeout 30 docker kill -s KILL $ING >/dev/null; sleep 1
log "step 3 kill -9 at $K exit=$(docker inspect -f '{{.State.ExitCode}}' $ING)"
log "step 3 confirm row=[$(row)]  $(d1st)"; queues | tee -a "$P/result.txt"
# (4)
T4=$(now); log "step 4 at $T4 (ingestor down)"
toggle "$DOC_D3" 0 s4_disable_d3
sleep 1; log "step 4 row=[$(row)]"; queues | tee -a "$P/result.txt"
STUB end $RUN > "$P/stub_end_$RUN.json"
RUN=rc649a2c2; STUB begin $RUN "$(spec clean)" >> "$P/result.txt"
T5=$(now); docker start $ING >/dev/null; log "step 4 start at $T5"
c_() { [ "$(nline "$T5" "claimed dataset batch")" -ge 1 ]; }
waitfor 300 c_ || die "step 4: no claim line within 300 s"
log "step 4 first claim: $(wlines "$T5" | grep "claimed dataset batch" | head -1)"
# settle: row completed, queues empty, d1 progress 1, and a doc_completed(d1) acked since T3
s_() { [ "$(row | awk -F'\t' '{print $1,$5,$6}')" = "completed 0 0" ] && [ "$(SQL "SELECT progress FROM document WHERE id='$DOC_D1'" | tail -1)" = 1 ] \
  && ilog "$T3" | grep -a "$KB_W" | grep -a "acked dataset batch" | grep -aq "$DOC_D1\",\"event_type\":\"doc_completed"; }
waitfor 420 s_; log "settle wait=$? at $(now) row=[$(row)]  $(d1st)"
timeout 20 curl -s -X POST http://$QIP:6333/collections/$C/points/scroll -H 'Content-Type: application/json' \
  -d "{\"limit\":500,\"with_payload\":true,\"with_vector\":false,\"filter\":{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$DOC_D1\"}}]}}" > "$P/rows_d1_after.json"
python3 -I - "$P/rows_d1_after.json" <<'EOF' | tee -a "$P/result.txt"
import json,sys,collections
d=json.load(open(sys.argv[1]))['result']['points']
c=collections.Counter((str(p['payload'].get('compile_kwd') or 'chunk'),str(p['payload'].get('available_int'))) for p in d)
print('d1 rows', len(d), dict(c))
EOF
wlines "$T0" > "$P/wlines.txt"
timeout 30 docker logs --since "$T0" $ING > "$P/ingestor_log.txt" 2>&1
# (ii): the removed sweeper's literal must be absent; the claim fold (RC-699: pre-fix binaries log it under that
# literal) appears once, at the first claim after the restart, with claim_attempts 1 on a fixed binary.
log "old-literal lines since T5: $(nline "$T5" "reclaimed expired inflight lease")"
log "claim fold lines since T5: $(ilog "$T5" | grep -a "$KB_W" | grep -a "claim folded unacked inflight entries" | sed -E 's/.*("folded_entries"[^}]*).*/\1/' | tr '\n' ' ')"
# restore the fixture: d3 and d4 enabled
TR=$(now); toggle "$DOC_D3" 1 r_enable_d3; toggle "$DOC_D4" 1 r_enable_d4
r_() { [ "$(row | awk -F'\t' '{print $1,$5,$6}')" = "completed 0 0" ] && [ "$(nline "$TR" "acked dataset batch")" -ge 1 ]; }
sleep 2; waitfor 180 r_; log "restore wait=$? row=[$(row)]"
wlines "$TR" | grep -E "claimed|acked|failed" | tee -a "$P/result.txt"
SQL "SELECT LEFT(id,6),status,progress,chunk_num FROM document WHERE kb_id='$KB_W'" | tee -a "$P/result.txt"
STUB end $RUN > "$P/stub_end_$RUN.json"; cat "$P"/stub_end_*.json >> "$P/result.txt"
log "a2 end $(now)"
