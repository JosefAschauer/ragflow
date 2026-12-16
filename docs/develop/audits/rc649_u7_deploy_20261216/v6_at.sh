#!/usr/bin/env bash
# A-T (plan V6): disable then enable W's d3 through the API. Claims: each status commit and its doc_disabled /
# doc_enabled publish land inside the toggle request, and the status is committed when the request returns; both
# batches claimed and acked; merged rows citing d3: N > 0 before, 0 after the disable's ack, N after the enable's ack;
# W ends completed/0; stub 0 misses; 0 failure markers; each toggle response has code 0. "Queued at return" reads
# the entry in the SELECT right after the return, or a claim line no later than that SELECT.
set -uo pipefail
NAME=at; . "$(cd "$(dirname "$0")" && pwd)/v6_lib.sh"
dst() { one "SELECT status FROM document WHERE id='$DOC_D3'"; }
lt() { date -u '+%F %T.%3N'; }
T0=$(now); log "a-t start $T0"
[ "$(active)" = 0 ] || die "active ingestion tasks"
[ "$(queues)" = "0 0" ] || die "queues not empty: $(queues)"
[ "$(row $KB_W)" = "completed 0 0 0" ] || die "W not idle: $(row $KB_W)"
[ "$(dst)" = 1 ] || die "d3 not enabled"
RUN=u7at$(date -u +%H%M%S); stub_begin $RUN
N0=$(merged_cites $KB_W $DOC_D3) || die "snapshot"; log "before: merged rows citing d3 $N0"
[ "${N0%%/*}" -gt 0 ] 2>/dev/null || die "d3 not cited before ($N0)"
# toggle <status> <event>: send, then read the status and d3's queue entries in one SELECT right after the return
toggle() { python3 -I -c "import json,sys;json.dump({'doc_ids':[sys.argv[1]],'status':int(sys.argv[2])},open(sys.argv[3],'w'))" "$DOC_D3" "$1" "$P/req_$1.json"
  local a b q; a=$(lt); AJ POST /datasets/$KB_W/documents/batch-update-status "$P/req_$1.json" > "$P/resp_$1.json"; b=$(lt)
  q=$(one "SELECT CONCAT_WS(' ',(SELECT status FROM document WHERE id='$DOC_D3'),(SELECT COUNT(*) FROM knowledge_compile_docs_backlog WHERE dataset_id='$KB_W' AND doc_id='$DOC_D3' AND event_type='$2'),(SELECT COUNT(*) FROM knowledge_compile_docs_inflight WHERE dataset_id='$KB_W' AND doc_id='$DOC_D3' AND event_type='$2'))")
  local c; c=$(lt)  # after the SELECT: bounds the claim-line fallback of the at-return claim
  log "toggle $1: [$a, $b] select-done $c resp=$(head -c 200 "$P/resp_$1.json") after-return status/backlog/inflight=$q"
  echo "$a|$b|$c|$q" > "$P/win_$1.txt"; }
toggle 0 doc_disabled; settle $KB_W || die "W did not settle after disable: $(row $KB_W)"
N1=$(merged_cites $KB_W $DOC_D3); log "after disable ack: merged rows citing d3 $N1"
toggle 1 doc_enabled; settle $KB_W || die "W did not settle after enable: $(row $KB_W)"
N2=$(merged_cites $KB_W $DOC_D3); log "after enable ack: merged rows citing d3 $N2"
kclines $KB_W "$T0" > "$P/kclines.txt"; cat "$P/kclines.txt" >> "$R"
D6=${DOC_D3:0:6}
for s in 0 1; do
  ev=doc_disabled; [ $s = 1 ] && ev=doc_enabled
  IFS='|' read -r a b c q < "$P/win_$s.txt"; set -- $q
  code0 "$ev-response-code" "$P/resp_$s.json"
  [ "$1" = $s ] && claim ok "status-$ev-committed-at-return" "status=$1" || claim no "status-$ev-committed-at-return" "status=$1"
  pub=$(grep -a "api published backlog entry | $D6:$ev" "$P/kclines.txt" | head -1 | cut -c1-23)
  [ -n "$pub" ] && [[ ! "$pub" < "$a" ]] && [[ ! "$pub" > "$b" ]] && claim ok "publish-$ev-inside-request" "$pub in [$a,$b]" \
    || claim no "publish-$ev-inside-request" "pub='$pub' window [$a,$b]"
  q2=$(( $2 + $3 )); cl=$(grep -ac "claimed dataset batch | .*$D6:$ev" "$P/kclines.txt")
  cb=$(nbefore "$P/kclines.txt" "claimed dataset batch | .*$D6:$ev" "$c")
  [ "$q2" -ge 1 ] || [ "$cb" -ge 1 ] && claim ok "$ev-queued-or-claimed-at-return" "queued=$q2 claim_lines_by_select=$cb" \
    || claim no "$ev-queued-or-claimed-at-return" "queued=$q2 claim_lines_by_select=$cb"
  ak=$(grep -ac "acked dataset batch | .*$D6:$ev" "$P/kclines.txt")
  [ "$cl" -ge 1 ] && [ "$ak" -ge 1 ] && claim ok "$ev-claimed-and-acked" "claims=$cl acks=$ak" || claim no "$ev-claimed-and-acked" "claims=$cl acks=$ak"
done
case "$N1" in 0/*) claim ok retraction "$N1";; *) claim no retraction "$N1";; esac
[ "${N2%%/*}" = "${N0%%/*}" ] && claim ok re-merge "before $N0 after $N2" || claim no re-merge "before $N0 after $N2"
[ "$(row $KB_W)" = "completed 0 0 0" ] && claim ok w-final "$(row $KB_W)" || claim no w-final "$(row $KB_W)"
stub_end $RUN
scan "$T0" && claim ok log-scan || claim no log-scan
log "VERDICT a-t: $VERDICT ($(now))"
