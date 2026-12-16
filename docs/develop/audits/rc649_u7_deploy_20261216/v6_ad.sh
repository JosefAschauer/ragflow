#!/usr/bin/env bash
# A-D (plan V6): upload a throwaway document d6 to W (kestrel_d4.txt text), parse, wait for its doc_completed ack;
# then delete d6 through the API. Claims: when the delete returns, d6's document row is gone and doc_deleted(d6) is
# queued (or already in a claim line); the batch is claimed and acked; after the ack 0 points with doc_id=d6 in W's
# collection and 0 merged rows citing d6 only; W ends completed/0; stub 0 misses; 0 failure markers; the parse and
# delete responses have code 0. "Queued at return" reads the SELECT right after the return, or a claim line no later
# than that SELECT.
set -uo pipefail
NAME=ad; . "$(cd "$(dirname "$0")" && pwd)/v6_lib.sh"
lt() { date -u '+%F %T.%3N'; }
T0=$(now); log "a-d start $T0"
[ "$(active)" = 0 ] || die "active ingestion tasks"
[ "$(queues)" = "0 0" ] || die "queues not empty: $(queues)"
[ "$(row $KB_W)" = "completed 0 0 0" ] || die "W not idle: $(row $KB_W)"
RUN=u7ad$(date -u +%H%M%S); stub_begin $RUN
if [ -n "${D6:-}" ]; then
  # reuse: d6 was uploaded and parsed by an earlier run that started at TS (its own stub run closed with 0 misses)
  TS=${TS:?TS (start of the run that parsed d6) is required with D6}; log "reusing d6 $D6 parsed since $TS"
else
  TS=$T0
  { _tok; cat "$D/kestrel_d4.txt"; } | timeout 60 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" -F 'file=@-;filename=kestrel_d6.txt' '$B/datasets/$KB_W/documents'" > "$P/upload.json"
  D6=$(J "$P/upload.json" "d['data'][0]['id']") || die "upload: $(head -c 300 "$P/upload.json")"
  echo "DOC_D6=$D6" > "$P/ids.env"; log "d6 $D6"
  python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$D6" "$P/parse_req.json"
  AJ POST /datasets/$KB_W/chunks "$P/parse_req.json" > "$P/parse_resp.json"; log "parse: $(head -c 200 "$P/parse_resp.json")"
  code0 parse-response-code "$P/parse_resp.json"
fi
S6=${D6:0:6}
# capture first: grep -q closing the pipe early fails the pipeline under pipefail (first run's abort)
ack_c() { local l; l=$(kclines $KB_W "$TS"); grep -aq "acked dataset batch | .*$S6:doc_completed" <<< "$l"; }
waitfor 300 ack_c || die "no doc_completed(d6) ack: $(row $KB_W) doc=$(one "SELECT CONCAT_WS(' ',progress,chunk_num) FROM document WHERE id='$D6'")"
settle $KB_W || die "W did not settle after the d6 compile: $(row $KB_W)"
P0=$(pts $KB_W $D6); M0=$(merged_cites $KB_W $D6); log "before delete: points doc_id=d6 $P0, merged rows citing d6 $M0"
[ "${P0:-0}" -gt 0 ] || die "d6 has no points before the delete"
python3 -I -c "import json,sys;json.dump({'ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$D6" "$P/del_req.json"
a=$(lt); AJ DELETE /datasets/$KB_W/documents "$P/del_req.json" > "$P/del_resp.json"; b=$(lt)
q=$(one "SELECT CONCAT_WS(' ',(SELECT COUNT(*) FROM document WHERE id='$D6'),(SELECT COUNT(*) FROM knowledge_compile_docs_backlog WHERE dataset_id='$KB_W' AND doc_id='$D6' AND event_type='doc_deleted'),(SELECT COUNT(*) FROM knowledge_compile_docs_inflight WHERE dataset_id='$KB_W' AND doc_id='$D6' AND event_type='doc_deleted'))")
c=$(lt)  # after the SELECT: bounds the claim-line fallback of the at-return claim
log "delete: [$a, $b] select-done $c resp=$(head -c 200 "$P/del_resp.json") after-return docrow/backlog/inflight=$q"
settle $KB_W || log "W did not settle after the delete: $(row $KB_W)"
kclines $KB_W "$T0" > "$P/kclines.txt"; cat "$P/kclines.txt" >> "$R"
code0 delete-response-code "$P/del_resp.json"
set -- $q
[ "$1" = 0 ] && claim ok docrow-gone-at-return "rows=$1" || claim no docrow-gone-at-return "rows=$1"
cl=$(grep -ac "claimed dataset batch | .*$S6:doc_deleted" "$P/kclines.txt"); ak=$(grep -ac "acked dataset batch | .*$S6:doc_deleted" "$P/kclines.txt")
cb=$(nbefore "$P/kclines.txt" "claimed dataset batch | .*$S6:doc_deleted" "$c")
pub=$(grep -a "api published backlog entry | $S6:doc_deleted" "$P/kclines.txt" | head -1 | cut -c1-23)
[ $(( $2 + $3 )) -ge 1 ] || [ "$cb" -ge 1 ] && claim ok doc_deleted-queued-or-claimed-at-return "queued=$(( $2 + $3 )) claims_by_select=$cb" \
  || claim no doc_deleted-queued-or-claimed-at-return "queued=$(( $2 + $3 )) claims_by_select=$cb"
[ -n "$pub" ] && [[ ! "$pub" < "$a" ]] && [[ ! "$pub" > "$b" ]] && claim ok publish-inside-request "$pub in [$a,$b]" || claim no publish-inside-request "pub='$pub' window [$a,$b]"
[ "$cl" -ge 1 ] && [ "$ak" -ge 1 ] && claim ok doc_deleted-claimed-and-acked "claims=$cl acks=$ak" || claim no doc_deleted-claimed-and-acked "claims=$cl acks=$ak"
P1=$(pts $KB_W $D6); [ "$P1" = 0 ] && claim ok points-gone "doc_id=d6 points $P1" || claim no points-gone "doc_id=d6 points $P1"
# a failed take must not leave an earlier run's snap_after.json to be read
rm -f "$P/snap_after.json"
if python3 -I "$D/snap.py" take "$QD/collections/chunks_ragflow_${TEN}_$KB_W" "$P/snap_after.json" >/dev/null; then
  only=$(python3 -I -c "import json,sys;r=json.load(open(sys.argv[1]));m=[x for x in r if x['kb_id'] and x['doc_id']==x['kb_id']];print(sum(1 for x in m if x['sources']==[sys.argv[2]]), sum(1 for x in m if sys.argv[2] in x['sources']), len(m))" "$P/snap_after.json" "$D6")
  set -- $only; [ "${1:-}" = 0 ] && claim ok no-merged-row-cites-d6-only "only=$1 any=${2:-} merged=${3:-}" \
    || claim no no-merged-row-cites-d6-only "only=${1:-} any=${2:-} merged=${3:-}"
else claim no no-merged-row-cites-d6-only "snap.py take failed"; fi
[ "$(row $KB_W)" = "completed 0 0 0" ] && claim ok w-final "$(row $KB_W)" || claim no w-final "$(row $KB_W)"
stub_end $RUN
scan "$T0" && claim ok log-scan || claim no log-scan
log "VERDICT a-d: $VERDICT ($(now))"
