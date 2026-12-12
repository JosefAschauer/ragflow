#!/usr/bin/env bash
# RC-672 lab acceptance on S (U4b design §4 item 5). Scenario and gates: r672_scenario.md (steps 0-7).
# Hold: one failing completion batch (doc_enabled(s2) under a broken tenant default chat model) keeps a live lease;
# the model is restored at once, and doc_deleted(s) + doc_completed(s) are queued inside the lease window, so the
# next claim takes all three. One stub run (r672v) throughout: the Orvanta replies drop Tartu and located_in.
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/lib.sh"
P=$O/r672; mkdir -p "$P"
QIP=172.20.0.2; C=chunks_ragflow_18ae692a25c011f0b40b0242ac140007_$KB_S
TEN=18ae692a25c011f0b40b0242ac140007; GOOD='lab-chat-stub@chat-stub@OpenAI-API-Compatible'
BAD='rc649acc-missing-model@chat-stub@OpenAI-API-Compatible'
RUN=r672v; BROKEN=0
now() { date -u +%Y-%m-%dT%H:%M:%S.%3NZ; }
log() { echo "$*" | tee -a "$P/result.txt"; }
restore_model() { SQL "UPDATE user_tenant SET llm_id='$GOOD' WHERE tenant_id='$TEN' AND user_id='$TEN' AND llm_id='$BAD'; SELECT ROW_COUNT();" | tail -1; }
die() { log "ABORT $(now): $*"; [ "$BROKEN" = 1 ] && log "abort restore rows=$(restore_model)"
  log "row=[$(row)]"; queues | tee -a "$P/result.txt"; slines "$T0" | tail -20 >> "$P/result.txt"
  STUB end $RUN > "$P/stub_end_$RUN.json" 2>&1; exit 1; }
# S's claim/ack/fail lines: time, message, claim_attempts, batch entries
slines() { ilog "$1" | grep -a "$KB_S" | python3 -I -c '
import sys,json,re
for l in sys.stdin:
    m=re.search(r"\{.*",l); j=json.loads(m.group(0)) if m else {}
    msg=l.split("\t")[3].split("{")[0].strip() if l.count("\t")>=3 else l[24:90]
    print(l[11:23], msg[:60], "att=%s"%j.get("claim_attempts"), [(e["doc_id"][:6],e["event_type"]) for e in j.get("batch",[])])'; }
nline() { ilog "$1" | grep -a "$KB_S" | grep -ac "$2"; }
row() { SQL "SELECT state,claim_attempts,LEFT(claim_token,8),DATE_FORMAT(claim_expires_at,'%Y-%m-%d %H:%i:%s'),(SELECT COUNT(*) FROM knowledge_compile_docs_inflight i WHERE i.dataset_id=d.dataset_id),(SELECT COUNT(*) FROM knowledge_compile_docs_backlog b WHERE b.dataset_id=d.dataset_id) FROM knowledge_compile_docs d WHERE dataset_id='$KB_S'" | tail -1; }
queues() { SQL "SELECT 'inflight',queue_position,LEFT(doc_id,6),event_type FROM knowledge_compile_docs_inflight WHERE dataset_id='$KB_S' ORDER BY queue_position; SELECT 'backlog',queue_position,LEFT(doc_id,6),event_type FROM knowledge_compile_docs_backlog WHERE dataset_id='$KB_S' ORDER BY queue_position;" | grep -v queue_position; }
# the queued entries in claim order (inflight first, then backlog), as "doc6:event" words
qorder() { queues | awk -F'\t' '{print $3":"$4}' | tr '\n' ' '; }
docst() { SQL "SELECT CONCAT(LEFT(id,6),' status=',status,' progress=',progress,' chunk_num=',chunk_num) FROM document WHERE kb_id='$KB_S'"  | grep -v CONCAT | tr '\n' ' '; }
toggle() { python3 -I -c "import json,sys;json.dump({'doc_ids':[sys.argv[1]],'status':int(sys.argv[2])},open(sys.argv[3],'w'))" "$1" "$2" "$P/toggle_$3_req.json"
  AJ POST /datasets/$KB_S/documents/batch-update-status "$P/toggle_$3_req.json" > "$P/toggle_$3_resp.json"; log "toggle $3: $(cat "$P/toggle_$3_resp.json")"; }
parse() { python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$1" "$P/parse_$2_req.json"
  AJ POST /datasets/$KB_S/chunks "$P/parse_$2_req.json" > "$P/parse_$2_resp.json"; log "parse $2: $(cat "$P/parse_$2_resp.json")"; }
# wait for an S ack since $1 whose batch holds doc $2 with event $3
acked() { ilog "$1" | grep -a "$KB_S" | grep -a "acked dataset batch" | grep -aq "$2\",\"event_type\":\"$3"; }
idle() { [ "$(row | awk -F'\t' '{print $1,$5,$6}')" = "completed 0 0" ]; }
# dataset-level structure rows and markers of S: one line per row (kind, type, name or from->to:type, sorted sources)
snap() { timeout 20 curl -s -X POST http://$QIP:6333/collections/$C/points/scroll -H 'Content-Type: application/json' \
  -d '{"limit":1000,"with_payload":true,"with_vector":false}' > "$P/rows_$1.json"
  python3 -I - "$P/rows_$1.json" "$DOC_S" "$DOC_S2" <<'EOF' | tee "$P/rows_$1.txt"
import json,sys
pts=json.load(open(sys.argv[1]))['result']['points']; s,s2=sys.argv[2],sys.argv[3]
nm=lambda i: {s:'s',s2:'s2'}.get(i,i[:6])
out=[]
for p in pts:
    q=p['payload']; t=q.get('type_kwd') or q.get('knowledge_graph_kwd')
    if t=='kg_build_meta' or q.get('knowledge_graph_kwd')=='kg_build_meta':
        out.append('marker %s avail=%s'%(q.get('compile_kwd'),q.get('available_int'))); continue
    if t not in ('entity','relation'): continue
    if t=='entity': key=q.get('name_kwd')
    else:
        try: rt=json.loads(q.get('content_with_weight') or '{}').get('type')
        except Exception: rt='?'
        key='%s->%s:%s'%(q.get('from_entity_kwd'),q.get('to_entity_kwd'),rt)
    src=sorted(nm(x) for x in (q.get('source_doc_ids') or []))
    out.append('%s %s %s %s doc=%s src=%s'%(q.get('scope_kwd'),q.get('compile_kwd'),t,key,nm(q.get('doc_id') or '-'),src))
for l in sorted(out): print(l)
EOF
}
spec() { python3 -I - "$D/stub_script_v2.json" <<'EOF'
import json,sys
d=json.load(open(sys.argv[1]))
for r in d['replies']:
    c=r['contains'] if isinstance(r['contains'],list) else [r['contains']]
    if 'Orvanta' in c and 'robust graph entity extractor' in c:
        j=json.loads(r['text']); j['items']=[i for i in j['items'] if i['name']!='Tartu']; r['text']=json.dumps(j,ensure_ascii=False)
    if 'Orvanta' in c and 'semantic relations' in c:
        j=json.loads(r['text']); j['items']=[i for i in j['items'] if i['type']!='located_in']; r['text']=json.dumps(j,ensure_ascii=False)
print(json.dumps(d,ensure_ascii=False))
EOF
}

# (0) preflight
T0=$(now); echo "r672 start $T0" > "$P/result.txt"; echo "$T0" > "$P/t0.txt"
[ "$(docker inspect -f '{{.State.Running}}' ragflow-go-app-ingestor-1)" = true ] || die "ingestor not running"
idle || die "S not idle: $(row)"
A=$(SQL "SELECT COUNT(*) FROM ingestion_task WHERE status IN ('PENDING','RUNNING','QUEUED')" | tail -1); log "active ingestion_task=$A"
[ "$A" = 0 ] || die "active ingestion tasks"
[ "$(SQL "SELECT llm_id FROM user_tenant WHERE tenant_id='$TEN' AND user_id='$TEN'" | tail -1)" = "$GOOD" ] || die "default model not $GOOD"
spec > "$P/stub_spec.json"
python3 -I -c "
import json,sys;d=json.load(open(sys.argv[1]))
print('spec check', [r['text'].count('Tartu') for r in d['replies'] if 'Orvanta' in (r['contains'] if isinstance(r['contains'],list) else [])])" "$P/stub_spec.json" | tee -a "$P/result.txt"
STUB begin $RUN "$(cat "$P/stub_spec.json")" >> "$P/result.txt"
log "docs: $(docst)"; snap pre >/dev/null

# (1) setup
if [ -z "${DOC_S2:-}" ]; then
  { _tok; cat /home/jo/rf/ragflow_go/docs/develop/audits/rc644_acceptance_20261211/doc_zh.txt; } | timeout 60 docker exec -i ragflow-go-app-api-1 sh -c \
    "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" -F 'file=@-;filename=qingsong.txt' '$B/datasets/$KB_S/documents'" > "$P/upload_s2.json"
  DOC_S2=$(J "$P/upload_s2.json" "d['data'][0]['id']") || die "upload s2: $(cat "$P/upload_s2.json")"
  echo "DOC_S2=$DOC_S2" >> "$O/ids.env"; log "s2 uploaded $DOC_S2"
fi
T1=$(now); parse "$DOC_S2" s2
w_() { acked "$T1" "$DOC_S2" doc_completed && idle; }; waitfor 300 w_ || die "1.1: s2 completion not acked"
log "1.1 ok: $(docst)"
T1=$(now); toggle "$DOC_S" 1 s_enable
w_() { acked "$T1" "$DOC_S" doc_enabled && idle; }; waitfor 180 w_ || die "1.2: doc_enabled(s) not acked"
T1=$(now); toggle "$DOC_S2" 0 s2_disable
w_() { acked "$T1" "$DOC_S2" doc_disabled && idle; }; waitfor 180 w_ || die "1.3: doc_disabled(s2) not acked"
snap before > /dev/null; log "1.4 before:"; sed 's/^/  /' "$P/rows_before.txt" >> "$P/result.txt"
grep -q "^dataset graph entity tartu .*src=\['s'\]$" "$P/rows_before.txt" || die "1.4 control: no dataset Tartu [s]"
grep -q "^dataset graph relation .*:located_in .*src=\['s'\]$" "$P/rows_before.txt" || die "1.4 control: no dataset located_in [s]"
grep -q "src=.*s2" "$P/rows_before.txt" && die "1.4 control: s2 rows present"
log "1.4 control PASS"

# (2) hold
T2=$(now)
R=$(SQL "UPDATE user_tenant SET llm_id='$BAD' WHERE tenant_id='$TEN' AND user_id='$TEN' AND llm_id='$GOOD'; SELECT ROW_COUNT();" | tail -1)
BROKEN=1; log "2.1 break rows=$R"; [ "$R" = 1 ] || die "2.1 break did not hit one row"
toggle "$DOC_S2" 1 s2_enable_hold
f_() { [ "$(nline "$T2" "batch processing failed")" -ge 1 ]; }; waitfor 60 f_ || die "2.2 no failure line"
R=$(restore_model); BROKEN=0; log "2.3 restore rows=$R at $(now)"; [ "$R" = 1 ] || die "2.3 restore did not hit one row"
AJ GET /models/default > "$P/default_after_restore.json"; log "2.3 default: $(cat "$P/default_after_restore.json" | head -c 300)"
slines "$T2" | tee -a "$P/result.txt"
RW=$(row); log "2.4 row=[$RW]"
TOK=$(echo "$RW" | awk -F'\t' '{print $3}'); EXP=$(echo "$RW" | awk -F'\t' '{print $4}')
[ -n "$TOK" ] && [ "$TOK" != NULL ] || die "2.4 lease not live (no token)"
WEND=$(date -u -d "$EXP UTC" +%s) || die "2.4 bad claim_expires_at $EXP"
[ "$WEND" -gt "$(( $(date -u +%s) + 30 ))" ] || die "2.4 window too short: expires $EXP"
log "2.4 window end $EXP UTC ($(( WEND - $(date -u +%s) )) s left)"
# MySQL DATETIME is stored in UTC here only if the session is UTC; cross-check against the claim line time
log "2.4 claim line: $(slines "$T2" | grep 'claimed dataset batch' | tail -1)"

# (3) re-parse inside the window
T3=$(now); parse "$DOC_S" s_reparse
q_() { [ "$(SQL "SELECT progress FROM document WHERE id='$DOC_S'" | tail -1)" = 1 ] && \
  [ "$(qorder)" = "${DOC_S2:0:6}:doc_enabled ${DOC_S:0:6}:doc_deleted ${DOC_S:0:6}:doc_completed " ]; }
waitfor $(( WEND - 5 - $(date -u +%s) )) q_ || die "3.2 queues not [E(s2) D(s) C(s)] before the window end: $(qorder) $(docst)"
log "3.2 queued at $(now): $(qorder) | $(docst)"
NC=$(nline "$T3" "claimed dataset batch"); log "3.3 S claim lines since re-parse: $NC"; [ "$NC" = 0 ] || die "3.3 a claim happened inside the window"

# (4) release
T4=$(now)
a_() { acked "$T3" "$DOC_S" doc_completed && idle; }; waitfor 300 a_ || die "4: no ack of the D,C batch"
slines "$T2" > "$P/slines_hold.txt"; log "4 lines since 2:"; sed 's/^/  /' "$P/slines_hold.txt" >> "$P/result.txt"
CL=$(slines "$T3" | grep "claimed dataset batch")
log "4.2 claims since re-parse: $(echo "$CL" | grep -c .)"
echo "$CL" | grep -q "att=2 \[('${DOC_S2:0:6}', 'doc_enabled'), ('${DOC_S:0:6}', 'doc_deleted'), ('${DOC_S:0:6}', 'doc_completed')\]" \
  && [ "$(echo "$CL" | grep -c .)" = 1 ] && log "4.2 PASS one claim, att=2, [E(s2) D(s) C(s)]" || log "4.2 FAIL: $CL"
log "4.2 fold lines since re-parse: $(ilog "$T3" | grep -a "$KB_S" | grep -a "claim folded unacked inflight entries" | sed -E 's/.*("folded_entries"[^}]*).*/\1/' | tr '\n' ' ')"
BAD_CL=$(slines "$T0" | grep "claimed dataset batch" | grep "'${DOC_S:0:6}', 'doc_deleted'" | grep -v "'${DOC_S:0:6}', 'doc_completed'" | grep -c .)
log "4.3 claims with D(s) and no C(s) since T0: $BAD_CL"

# (5) after
snap after > /dev/null; log "5 after:"; sed 's/^/  /' "$P/rows_after.txt" >> "$P/result.txt"
log "5 Tartu|located_in rows: $(grep -ciE 'tartu|located_in' "$P/rows_after.txt")"
python3 -I - "$P/rows_after.txt" <<'EOF' | tee -a "$P/result.txt"
import sys
L=[l.strip() for l in open(sys.argv[1])]
ds=sorted(l.split(' doc=')[0]+' '+l.split(' ')[-1] for l in L if l.startswith('dataset '))
exp=sorted(["dataset graph entity orvanta foundry src=['s']","dataset graph entity lumen pump src=['s']",
 "dataset graph entity 青松研究所 src=['s2']","dataset graph entity 云帆水泵 src=['s2']",
 "dataset graph relation Orvanta Foundry->Lumen Pump:owns src=['s']","dataset graph relation 青松研究所->云帆水泵:owns src=['s2']"])
print('5 dataset rows', 'MATCH' if ds==exp else 'DIFF', 'got=%s'%ds if ds!=exp else '')
doc=[l for l in L if l.startswith('doc ') and ' doc=s ' in l]
print('5 s doc rows', len(doc), sorted(l.split(' doc=')[0] for l in doc))
print('5 markers', [l for l in L if l.startswith('marker')])
EOF

# (6) scans
timeout 30 docker logs --since "$T0" ragflow-go-app-ingestor-1 > "$P/ingestor_log.txt" 2>&1
log "6 panic|traceback|byte drift: $(grep -aciE 'panic|traceback|byte drift' "$P/ingestor_log.txt")"
log "6 S error-level lines: $(grep -a "$KB_S" "$P/ingestor_log.txt" | awk -F'\t' '$2=="error"' | grep -c .)"
log "6 inflight not empty after ack: $(grep -ac 'inflight not empty after ack' "$P/ingestor_log.txt")"

# (7) restore: s2 disabled again
T7=$(now); toggle "$DOC_S2" 0 r_disable_s2
w_() { acked "$T7" "$DOC_S2" doc_disabled && idle; }; waitfor 180 w_; log "7 restore wait=$? row=[$(row)] $(docst)"
STUB end $RUN > "$P/stub_end_$RUN.json"; log "stub: $(head -c 400 "$P/stub_end_$RUN.json")"
log "r672 end $(now)"
