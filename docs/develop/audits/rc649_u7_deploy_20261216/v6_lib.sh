# RC-649 U7 acceptance helpers (plan V6). Source after setting NAME. Builds on the RC-649 §4 helpers (lib.sh).
. /home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/lib.sh
TEN=18ae692a25c011f0b40b0242ac140007; QD=http://172.20.0.2:6333
# EVD defaults to the recorded 2026-12-16 V6 evidence; set it to a fresh directory for any new run
EVD=${EVD:-/home/jo/rf/ragflow-go-lab/build-wp17/u7deploy-evidence/v6}; P=$EVD/$NAME; R=$P/result.txt
# never write into an earlier run's evidence (the runs overwrite and delete files in $P)
[ -e "$R" ] && { echo "refusing: $R exists; set EVD to a fresh directory" >&2; exit 1; }
mkdir -p "$P"
VERDICT=PASS
now() { date -u +%Y-%m-%dT%H:%M:%S.%3NZ; }
log() { echo "$*" | tee -a "$R"; }
claim() { if [ "$1" = ok ]; then log "CLAIM $2: PASS ${3:-}"; else log "CLAIM $2: FAIL ${3:-}"; VERDICT=FAIL; fi; }
die() { log "ABORT: $*"; log "VERDICT $NAME: ABORT"; exit 1; }
one() { SQL "$1" | tail -1; }
# code0 <label> <response.json>: claim on the API response code being 0
code0() { local c; c=$(jq -r '.code' "$2" 2>/dev/null); [ "$c" = 0 ] && claim ok "$1" "code=$c" || claim no "$1" "code=${c:-none}"; }
# nbefore <file> <pattern> <time>: lines of a kclines file matching pattern whose time is at or before <time>
nbefore() { local n=0 t; while IFS= read -r t; do [[ "$t" > "$3" ]] || n=$((n + 1)); done < <(grep -a "$2" "$1" | cut -c1-23); echo "$n"; }
# row <kb>: state attempts backlog inflight
row() { one "SELECT CONCAT_WS(' ',state,claim_attempts,(SELECT COUNT(*) FROM knowledge_compile_docs_backlog b WHERE b.dataset_id=d.dataset_id),(SELECT COUNT(*) FROM knowledge_compile_docs_inflight i WHERE i.dataset_id=d.dataset_id)) FROM knowledge_compile_docs d WHERE dataset_id='$1'"; }
settle() { local kb=$1; sleep 2; s_() { [ "$(row "$kb")" = "completed 0 0 0" ]; }; waitfor "${2:-240}" s_; }
active() { one "SELECT COUNT(*) FROM ingestion_task WHERE status IN ('CREATED','SCHEDULED','RUNNING','STOPPING')"; }
queues() { one "SELECT CONCAT((SELECT COUNT(*) FROM knowledge_compile_docs_backlog),' ',(SELECT COUNT(*) FROM knowledge_compile_docs_inflight))"; }
stub_begin() { STUB begin "$1" "$(jq -c 'del(.default)' "$D/stub_script_v2.json")" > "$P/stub_begin.txt" 2>&1; log "stub begin: $(cat "$P/stub_begin.txt")"; }
# stub_end <run>: closes the run; claim on 0 misses and no failures
stub_end() { STUB end "$1" > "$P/stub_end.json" 2>&1; log "stub end: $(head -c 400 "$P/stub_end.json")"
  local m; m=$(jq -r '"\(.misses) \(.fail|length)"' "$P/stub_end.json" 2>/dev/null)
  [ "$m" = "0 0" ] && claim ok stub "misses/fail=$m" || claim no stub "misses/fail=$m"; }
# kclines <kb> <since>: claim/ack/publish lines of a dataset as "time kind [doc6:event ...]"
# (each source may have no line: under pipefail a grep without a match would fail the whole function)
kclines() { { ilog "$2" || true; timeout 30 docker logs --since "$2" ragflow-go-app-api-1 2>&1 | grep -a "knowledge_compile" || true; } | { grep -a "$1" || true; } \
  | { grep -aE "published backlog entry|claimed dataset batch|acked dataset batch|ack failed|dataset failed|reclaimed|claim folded" || true; } | python3 -I -c '
import sys,json,re
out=[]
for l in sys.stdin:
    m=re.search(r"\{.*",l); j=json.loads(m.group(0)) if m else {}
    kind=re.search(r"knowledge_compile: ([a-z ]+)",l).group(1).strip()
    ev=[(e["doc_id"][:6]+":"+e["event_type"]) for e in j.get("batch",[])] or ([j["doc_id"][:6]+":"+j.get("event_type","")] if "doc_id" in j else [])
    out.append((l[:23], ("api " if "api_server" in l else "ing ")+kind, " ".join(ev)))
for t,k,e in sorted(out): print(t,"|",k,"|",e)'; }
# merged_cites <kb> <doc>: "<merged rows listing doc>/<merged rows>" (merged = doc_id equals the dataset id)
merged_cites() { python3 -I "$D/snap.py" take "$QD/collections/chunks_ragflow_${TEN}_$1" "$P/snap_tmp.json" >/dev/null && python3 -I "$D/snap.py" has "$P/snap_tmp.json" "$2"; }
# pts <kb> <doc>: points with doc_id=doc in the dataset's collection
pts() { timeout 10 curl -s -X POST "$QD/collections/chunks_ragflow_${TEN}_$1/points/count" -H 'Content-Type: application/json' \
  -d "{\"exact\":true,\"filter\":{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$2\"}}]}}" | jq -r '.result.count'; }
# scan <since>: the U7 failure markers and crash lines in api/ingestor/admin since a time.
# A failed read fails the scan. So does a read of 0 lines from api or ingestor: both log
# knowledge_compile lines in every run window. Admin logs only a 12 s heartbeat, which a short
# run window can miss, so an empty admin read with exit status 0 is accepted.
scan() { local n=0 bad=0 c l rc out
  for s in api ingestor admin; do
    out=$(timeout 30 docker logs --since "$1" ragflow-go-app-$s-1 2>&1); rc=$?
    l=$(printf '%s' "$out" | grep -ac '')
    if [ "$rc" != 0 ] || { [ "$l" = 0 ] && [ "$s" != admin ]; }; then
      log "scan $s since $1: read failed (rc=$rc, $l lines)"; bad=1; continue; fi
    c=$(printf '%s\n' "$out" | grep -acE 'COMPLETE-ENQUEUE-FAILED|STATUS-ENQUEUE-FAILED|DELETE-ENQUEUE-FAILED|STALE-REPAIR-FAILED|REVERT-EVENT-FAILED|DELETE-RETRACT-PENDING|STALE-|byte drift|[Tt]raceback|panic')
    log "scan $s since $1: $c marker lines ($l lines read)"; n=$((n + c)); done
  [ "$bad" = 0 ] && [ "$n" = 0 ]; }
