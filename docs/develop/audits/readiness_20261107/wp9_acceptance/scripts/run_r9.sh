#!/usr/bin/env bash
# run_r9.sh OUT — A-r9: one stub-answered chat turn over the throwaway (script run), the stored session, then R9
# `correct` on citation 0 of the assistant message, and the journal line it appended.
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp9acc; . $W/lib.sh
O=$1; mkdir -p $O; RUN=wp9-a-r9-$(date -u +%H%M%S)
cat > $O/stub_begin_req.json <<EOF
{"mode":"script","replies":[{"contains":"fifty-three grey herons","text":"WP9-STUB-ANSWER-A-R9: the keeper counted fifty-three grey herons [ID:0]."}],"default":"WP9-STUB-DEFAULT-NO-CHUNK"}
EOF
stub_begin $RUN $O/stub_begin_req.json > $O/stub_begin.json || exit 1
SINCE=$(date -u +%FT%T.%NZ); echo "$SINCE" > $O/window_since.txt
echo "{\"chat_id\":\"$CHAT\",\"question\":\"How many grey herons did the lighthouse keeper of Brennholt count?\",\"stream\":true}" > $O/chat_req.json
AJ POST /chat/completions $O/chat_req.json > $O/chat_sse.txt
sleep 1; stub_end $RUN > $O/stub_end_summary.json
cp $TRANSCRIPTS/$RUN.jsonl $O/stub_transcript.jsonl; cp $TRANSCRIPTS/$RUN.bodies.jsonl $O/stub_bodies.jsonl
SID=$(python3 -I -c "
import json
for l in open('$O/chat_sse.txt'):
  if l.startswith('data:'):
    d=json.loads(l[5:]).get('data')
    if isinstance(d,dict) and d.get('session_id'): print(d['session_id']); break")
echo "$SID" > $O/session_id.txt; save R9SID $SID
AG "/chats/$CHAT/sessions/$SID" > $O/session_get.json
MID=$(python3 -I -c "
import json
d=json.load(open('$O/session_get.json'))['data']; ms=d.get('messages') or []
a=[m for m in ms if m.get('role')=='assistant' and m.get('id')]
print(a[-1]['id'])")
echo "$MID" > $O/message_id.txt
timeout 20 docker exec ragflow-go-app-api-1 sh -c 'wc -l < /ragflow-go/eval-store/eval_citation_feedback.jsonl' > $O/journal_lines_before.txt
echo '{"verdict":"correct","citation_index":0,"note":"wp9 acceptance A-r9"}' > $O/r9_req.json
AJ POST "/chats/$CHAT/sessions/$SID/messages/$MID/citation_feedback" $O/r9_req.json > $O/r9_resp.json
timeout 20 docker exec ragflow-go-app-api-1 sh -c 'wc -l < /ragflow-go/eval-store/eval_citation_feedback.jsonl; tail -n 1 /ragflow-go/eval-store/eval_citation_feedback.jsonl' > $O/journal_after.txt
UNTIL=$(date -u +%FT%T.%NZ); echo "$UNTIL" > $O/window_until.txt
timeout 60 rtk proxy docker logs --since $SINCE --until $UNTIL ragflow-go-app-api-1 > $O/api_window.txt 2>&1
cat $O/stub_end_summary.json; echo; cat $O/r9_resp.json; echo; cat $O/journal_lines_before.txt $O/journal_after.txt
python3 -I -c "
import json
d=json.load(open('$O/session_get.json'))['data']
for m in d.get('messages') or []: print(m.get('role'), m.get('id'), (m.get('content') or '')[:120].replace(chr(10),' '))
refs=d.get('reference') or []; print('session reference entries',len(refs))
for r in refs: print(' chunks',[(c.get('id') or c.get('chunk_id'), c.get('document_id') or c.get('doc_id'), c.get('document_name') or c.get('docnm_kwd')) for c in (r or {}).get('chunks',[])][:3])"
grep -v '"HTTP request"' $O/api_window.txt | cut -c1-500
