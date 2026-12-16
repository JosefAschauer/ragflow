#!/usr/bin/env bash
# A-F (plan V6, rescoped by R2-F1): re-parse the fork smoke document through the API (RerunWithDelete clears its
# compiled rows first, so the stale-repair pair is NOT reachable here; it stays pin-only). Claims: the clear publishes
# doc_deleted inside the request; the re-parse response and the ingestion_task end COMPLETED with code 0; no ordering
# violation between doc_completed and COMPLETED at 200 ms sampling resolution (one-SELECT samples: no sample shows
# doc_completed queued before COMPLETED, and the first COMPLETED sample shows it queued unless its ack already preceded
# that sample). That the two land in one transaction rests on the pins, not on this sampler. Both batches claimed and
# acked; 8 points with doc_id=doc after; stub 0 misses; 0 failure markers (COMPLETE-ENQUEUE-FAILED, STALE-*, ...).
set -uo pipefail
NAME=af; . "$(cd "$(dirname "$0")" && pwd)/v6_lib.sh"
KBF=887ed732603b479d827e9e64c7d89eec; DOCF=ad5027e393a14a8e9acbc083cb65ce27; SF=${DOCF:0:6}
lt() { date -u '+%F %T.%3N'; }
T0=$(now); T0MS=$(date +%s%3N); log "a-f start $T0"
[ "$(active)" = 0 ] || die "active ingestion tasks"
[ "$(queues)" = "0 0" ] || die "queues not empty: $(queues)"
[ "$(row $KBF)" = "completed 0 0 0" ] || die "fork smoke dataset not idle: $(row $KBF)"
C0=$(pts $KBF $DOCF); log "before: compile rows of the document $C0"
RUN=u7af$(date -u +%H%M%S); stub_begin $RUN
Q="SELECT NOW(3), IFNULL((SELECT status FROM ingestion_task WHERE document_id='$DOCF' AND create_time>=$T0MS ORDER BY create_time DESC LIMIT 1),'-'), IFNULL((SELECT GROUP_CONCAT(event_type) FROM knowledge_compile_docs_backlog WHERE dataset_id='$KBF' AND doc_id='$DOCF'),'-'), IFNULL((SELECT GROUP_CONCAT(event_type) FROM knowledge_compile_docs_inflight WHERE dataset_id='$KBF' AND doc_id='$DOCF'),'-');"
rm -f "$P/stop"
( end=$(( $(date +%s) + 420 )); while [ ! -f "$P/stop" ] && [ "$(date +%s)" -lt "$end" ]; do echo "$Q"; sleep 0.2; done ) \
  | timeout -k 5 480 docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go -N -B' > "$P/samples.tsv" 2> "$P/samples.err" &
SP=$!
python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$DOCF" "$P/parse_req.json"
a=$(lt); AJ POST /datasets/$KBF/chunks "$P/parse_req.json" > "$P/parse_resp.json"; b=$(lt)
log "re-parse: [$a, $b] resp=$(head -c 200 "$P/parse_resp.json")"
code0 re-parse-response-code "$P/parse_resp.json"
done_() { case "$(one "SELECT status FROM ingestion_task WHERE document_id='$DOCF' AND create_time>=$T0MS ORDER BY create_time DESC LIMIT 1")" in COMPLETED|FAILED|CANCELED|CANCELLED) return 0;; esac; return 1; }
waitfor 360 done_ || log "ingestion_task not terminal after 360 s"
ack_c() { local l; l=$(kclines $KBF "$T0"); grep -aq "acked dataset batch | .*$SF:doc_completed" <<< "$l"; }
waitfor 120 ack_c || log "no doc_completed ack within 120 s"
settle $KBF 120 || log "dataset did not settle: $(row $KBF)"
touch "$P/stop"; wait $SP; log "sampler: $(wc -l < "$P/samples.tsv") samples, err=$(head -c 200 "$P/samples.err")"
kclines $KBF "$T0" > "$P/kclines.txt"; cat "$P/kclines.txt" >> "$R"
TS_=$(one "SELECT CONCAT_WS(' ',id,status) FROM ingestion_task WHERE document_id='$DOCF' AND create_time>=$T0MS ORDER BY create_time DESC LIMIT 1")
log "ingestion_task: $TS_"
[ "${TS_##* }" = COMPLETED ] && claim ok task-completed "$TS_" || claim no task-completed "task='$TS_'"
pub=$(grep -a "published backlog entry | $SF:doc_deleted" "$P/kclines.txt" | head -1 | cut -c1-23)
[ -n "$pub" ] && [[ ! "$pub" < "$a" ]] && [[ ! "$pub" > "$b" ]] && claim ok clear-publishes-doc_deleted-inside-request "$pub in [$a,$b]" \
  || claim no clear-publishes-doc_deleted-inside-request "pub='$pub' window [$a,$b]"
for ev in doc_deleted doc_completed; do
  cl=$(grep -ac "claimed dataset batch | .*$SF:$ev" "$P/kclines.txt"); ak=$(grep -ac "acked dataset batch | .*$SF:$ev" "$P/kclines.txt")
  [ "$cl" -ge 1 ] && [ "$ak" -ge 1 ] && claim ok "$ev-claimed-and-acked" "claims=$cl acks=$ak" || claim no "$ev-claimed-and-acked" "claims=$cl acks=$ak"
done
ACK=$(grep -a "acked dataset batch | .*$SF:doc_completed" "$P/kclines.txt" | head -1 | cut -c1-23)
v=$(python3 -I - "$P/samples.tsv" "$ACK" <<'EOF'
import sys
rows=[l.rstrip("\n").split("\t") for l in open(sys.argv[1]) if l.count("\t")==3]
ack=sys.argv[2]
def q(r): return "doc_completed" in r[2] or "doc_completed" in r[3]
early=[r for r in rows if q(r) and r[1]!="COMPLETED"]
first=next((r for r in rows if r[1]=="COMPLETED"), None)
seen=[r for r in rows if r[1]=="COMPLETED" and q(r)]
if early: print("FAIL doc_completed queued while status=%s at %s" % (early[0][1], early[0][0]))
elif first is None: print("FAIL no COMPLETED sample (%d samples)" % len(rows))
elif q(first): print("PASS first COMPLETED sample %s shows doc_completed queued (%s|%s); %d samples, %d COMPLETED+queued" % (first[0], first[2], first[3], len(rows), len(seen)))
elif ack and ack <= first[0]: print("INCONCLUSIVE ack %s preceded the first COMPLETED sample %s; %d samples" % (ack, first[0], len(rows)))
else: print("FAIL first COMPLETED sample %s shows no doc_completed queued and no earlier ack; %d samples" % (first[0], len(rows)))
EOF
)
L=no-completion-order-violation-at-200ms
case "$v" in PASS*) claim ok $L "$v";; INCONCLUSIVE*) log "CLAIM $L: $v"; [ "$VERDICT" = PASS ] && VERDICT=INCONCLUSIVE;; *) claim no $L "$v";; esac
C1=$(pts $KBF $DOCF); [ "$C1" = 8 ] && claim ok compile-rows-after "$C1 (before $C0)" || claim no compile-rows-after "$C1 (before $C0)"
[ "$(row $KBF)" = "completed 0 0 0" ] && claim ok dataset-final "$(row $KBF)" || claim no dataset-final "$(row $KBF)"
stub_end $RUN
scan "$T0" && claim ok log-scan || claim no log-scan
log "VERDICT a-f: $VERDICT ($(now))"
