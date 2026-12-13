#!/usr/bin/env bash
# A6 (design §4, U5) on d2, per a6_a8_scenario.md: references, sequential rapid series, overlapping rounds, A6b
# induced mismatch (the discriminator). Every snapshot is compared to the reference of d2's final status.
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/lib.sh"
ING=ragflow-go-app-ingestor-1; API=ragflow-go-app-api-1
P=$O/a6; mkdir -p "$P"; R=$P/result.txt
COL=http://172.20.0.2:6333/collections/chunks_ragflow_18ae692a25c011f0b40b0242ac140007_$KB_W
now() { date -u +%Y-%m-%dT%H:%M:%S.%3NZ; }
log() { echo "$*" | tee -a "$R"; }
die() { log "ABORT: $*"; [ "$(docker inspect -f '{{.State.Running}}' $ING)" = true ] || docker start $ING >/dev/null
  log "fixture on abort: d2 status $(dst); snapshot for availability in $P/abort.json; manual repair: disable then enable d2"; snap abort; exit 1; }
snap() { python3 -I "$D/snap.py" take "$COL" "$P/$1.json" >/dev/null; }
match() { python3 -I "$D/snap.py" cmp "$P/$2.json" "$P/$1.json" > "$P/cmp_$1.txt"; }
has() { python3 -I "$D/snap.py" has "$P/$1.json" "$DOC_D2"; }
avail() { python3 -I "$D/snap.py" avail "$P/$1.json" "$DOC_D2"; }
dst() { SQL "SELECT IFNULL(status,'NULL') FROM document WHERE id='$DOC_D2'" | tail -1; }
row() { SQL "SELECT state,claim_attempts,(SELECT COUNT(*) FROM knowledge_compile_docs_backlog b WHERE b.dataset_id=d.dataset_id),(SELECT COUNT(*) FROM knowledge_compile_docs_inflight i WHERE i.dataset_id=d.dataset_id) FROM knowledge_compile_docs d WHERE dataset_id='$KB_W'" | tail -1 | tr '\t' ' '; }
active() { SQL "SELECT COUNT(*) FROM ingestion_task WHERE status IN ('CREATED','SCHEDULED','RUNNING','STOPPING')" | tail -1; }
# settle: W completed with empty queues (every publish is committed before its request returns)
settle() { sleep 2; s_() { [ "$(row)" = "completed 0 0 0" ]; }; waitfor 240 s_ || die "W did not settle: $(row)"; case "$(row)" in failed*) die "W failed";; esac; }
toggle() { python3 -I -c "import json,sys;json.dump({'doc_ids':[sys.argv[1]],'status':int(sys.argv[2])},open(sys.argv[3],'w'))" "$DOC_D2" "$1" "$P/req_$1.json"
  AJ POST /datasets/$KB_W/documents/batch-update-status "$P/req_$1.json"; echo; }
# overlap: a disable and an enable sent at the same moment from inside the api container
overlap() { { _tok; } | timeout 120 docker exec -i $API sh -c "read -r T
  for s in 0 1; do curl -sS -m 100 -X POST -H \"Authorization: \$T\" -H 'Content-Type: application/json' \
    -d '{\"doc_ids\":[\"$DOC_D2\"],\"status\":'\$s'}' '$B/datasets/$KB_W/documents/batch-update-status' -o /tmp/ov_\$s.json & done; wait
  for s in 0 1; do echo \"status=\$s: \$(cat /tmp/ov_\$s.json)\"; done"; }
apipub() { timeout 30 docker logs --since "$1" $API 2>&1 | grep -a "published backlog entry" | grep -a "$DOC_D2" | python3 -I -c '
import sys,json,re
for l in sys.stdin:
    j=json.loads(re.search(r"\{.*",l).group(0)); print(l[11:23], j.get("event_type"))'; }
claims() { ilog "$1" | grep -a "$KB_W" | grep -a "claimed dataset batch" | python3 -I -c '
import sys,json,re
for l in sys.stdin:
    j=json.loads(re.search(r"\{.*",l).group(0))
    print(l[11:23], "att=%s"%j.get("claim_attempts"), [(e["doc_id"][:6],e["event_type"]) for e in j.get("batch",[])])'; }

T0=$(now); echo "$T0" > "$P/t0.txt"; log "a6 start $T0"
# 0. preflight
[ "$(active)" = 0 ] || die "active ingestion tasks"
[ "$(row)" = "completed 0 0 0" ] || die "W not idle: $(row)"
[ "$(SQL "SELECT COUNT(*) FROM knowledge_compile_docs_backlog" | tail -1)$(SQL "SELECT COUNT(*) FROM knowledge_compile_docs_inflight" | tail -1)" = 00 ] || die "queues not empty"
[ "$(dst)" = 1 ] || die "d2 not enabled"
STUB begin rc649a6 "$(cat "$D/stub_script_v2.json")" | tee -a "$R"

# 1. references
snap r0; log "R0: d2 in merged $(has r0), d2 chunk avail $(avail r0)"
toggle 0 | tee -a "$R"; settle; snap d_ref; log "D_REF: status $(dst), d2 in merged $(has d_ref), chunk avail $(avail d_ref)"
toggle 1 | tee -a "$R"; settle; snap e_ref; log "E_REF: status $(dst), d2 in merged $(has e_ref), chunk avail $(avail e_ref)"
match e_ref r0 || die "E_REF does not match R0: $(cat "$P/cmp_e_ref.txt")"
case "$(has d_ref)" in 0/*) ;; *) die "D_REF still lists d2";; esac
E=$(has e_ref); [ "${E%%/*}" = "${E##*/}" ] && [ "${E##*/}" -gt 0 ] || die "E_REF does not list d2 in every merged row: $E"
log "gate references: PASS"

# score <name>: snapshot and compare with the reference of d2's current status
score() { local st; st=$(dst); snap "$1"; local ref=e_ref; [ "$st" = 0 ] && ref=d_ref
  if match "$1" $ref; then v=PASS; else v=FAIL; fi
  log "$1: status $st, d2 in merged $(has "$1"), chunk avail $(avail "$1"), vs $ref: $v ($(head -1 "$P/cmp_$1.txt"))"; }

# 2. sequential rapid series
T=$(now); for s in 0 1 0 1 0; do toggle $s >> "$R"; done; settle; score s0
log "  api publishes: $(apipub "$T" | tr '\n' ';')"; claims "$T" >> "$R"
T=$(now); for s in 1 0 1 0 1; do toggle $s >> "$R"; done; settle; score s1
log "  api publishes: $(apipub "$T" | tr '\n' ';')"; claims "$T" >> "$R"

# 3. overlapping rounds, each from status 1
for i in 1 2 3 4; do
  [ "$(dst)" = 1 ] || { toggle 1 >> "$R"; settle; }
  T=$(now); overlap >> "$R"; settle; score ov$i
  log "  api publishes: $(apipub "$T" | tr '\n' ';')"; claims "$T" | tee -a "$R"
done
snap ov_end; log "after rounds: status $(dst), d2 chunk avail $(avail ov_end)"
if [ "$(dst)" != 1 ] || [ "$(avail ov_end)" != 1 ]; then toggle 0 >> "$R"; settle; toggle 1 >> "$R"; settle; score ov_restore; fi

# 4. A6b induced mismatch
stopi() { [ "$(active)" = 0 ] || die "active ingestion tasks before stop"; timeout 90 docker stop -t 60 $ING >/dev/null; log "ingestor stopped, exit $(docker inspect -f '{{.State.ExitCode}}' $ING)"; }
starti() { docker start $ING >/dev/null; log "ingestor started $(now)"; }
backlog() { SQL "SELECT CONCAT(LEFT(doc_id,6),':',event_type) FROM knowledge_compile_docs_backlog WHERE dataset_id='$KB_W' ORDER BY queue_position" | tail -n +2 | tr '\n' ' '; }
setst() { SQL "UPDATE document SET status='$1' WHERE id='$DOC_D2'; SELECT ROW_COUNT();" | tail -1; }
# 4.1 winner doc_disabled, status 1: U5 merges, the event-type rule would strip
stopi; T=$(now); toggle 0 | tee -a "$R"
rc=$(setst 1); log "4.1 SQL status=1 row_count=$rc; status $(dst); backlog: $(backlog)"
[ "$rc" = 1 ] && [ "$(backlog)" = "263233:doc_disabled " ] || { starti; die "4.1 gate failed"; }
starti; settle; score a6b1; claims "$T" | tee -a "$R"
# 4.2 winner doc_enabled, status 0: U5 retracts, the event-type rule would merge
stopi; T=$(now); toggle 0 | tee -a "$R"; toggle 1 | tee -a "$R"
rc=$(setst 0); log "4.2 SQL status=0 row_count=$rc; status $(dst); backlog: $(backlog)"
[ "$rc" = 1 ] && [ "$(backlog)" = "263233:doc_disabled 263233:doc_enabled " ] || { starti; die "4.2 gate failed"; }
starti; settle; score a6b2; claims "$T" | tee -a "$R"
# 4.3 restore through the API
T=$(now); toggle 1 | tee -a "$R"; settle; score a6b3; claims "$T" | tee -a "$R"

# 5. scan and end
STUB end rc649a6 > "$P/stub_end.json"; log "stub: $(cat "$P/stub_end.json")"
log "final row: $(row); d2 status $(dst)"
for c in $ING $API ragflow-go-app-admin-1; do
  log "$c since T0: errlvl=$(timeout 30 docker logs --since "$T0" $c 2>&1 | grep -ac $'\terror\t') panic/traceback/drift=$(timeout 30 docker logs --since "$T0" $c 2>&1 | grep -aciE 'panic|traceback|byte drift') inflight_not_empty=$(timeout 30 docker logs --since "$T0" $c 2>&1 | grep -ac 'inflight not empty after ack')"
done
timeout 30 docker logs --since "$T0" $ING > "$P/ingestor_log.txt" 2>&1
timeout 30 docker logs --since "$T0" $API > "$P/api_log.txt" 2>&1
log "a6 end $(now)"
