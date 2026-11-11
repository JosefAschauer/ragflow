#!/usr/bin/env bash
# run_eval.sh OUT — A-eval: one managed gold case (R5 PUT gold_cases), one captured `correct` verdict (R10), then R4,
# R6 POST evaluation and R7 GET until done (15 min bound). Saves requests, responses and the api log window.
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp9acc; . $W/lib.sh
O=$1; mkdir -p $O
SINCE=$(date -u +%FT%T.%NZ); echo "$SINCE" > $O/window_since.txt
cat > $O/gold_put_req.json <<EOF
{"cases":[{"id":"wp9acc-managed-1","question":"How many grey herons did the lighthouse keeper of Brennholt count?","gold_citations":[{"doc":"brennholt_ledger.pdf","page":1}],"negatives":[],"answer_contains":["fifty-three"]}]}
EOF
AJ PUT /datasets/$KB/gold_cases $O/gold_put_req.json > $O/gold_put_resp.json
cat > $O/r10_req.json <<EOF
{"dataset_id":"$KB","question":"What does the harbour pharmacist keep beside the bandages?","verdict":"correct","doc_id":"$DOC","doc_name":"brennholt_ledger.pdf","page":1,"citation_index":0,"answer_excerpt":"a brown bottle of hydrogen peroxide"}
EOF
AJ POST /eval/citation_feedback $O/r10_req.json > $O/r10_resp.json
AG /datasets/$KB/gold_cases > $O/gold_get.json
echo '{"mode":"retrieval"}' > $O/eval_post_req.json
AJ POST /datasets/$KB/evaluation $O/eval_post_req.json > $O/eval_post_resp.json
end=$(( $(date +%s) + 900 ))
while :; do
  AG "/datasets/$KB/evaluation?mode=retrieval" > $O/eval_get.json
  st=$(python3 -I -c "import json;d=json.load(open('$O/eval_get.json'));x=d.get('data') or {};print(x.get('status'),x.get('done'),x.get('total'))")
  echo "$(date -u +%T) $st" >> $O/eval_poll.txt
  case "$st" in running*) ;; *) break;; esac
  [ $(date +%s) -gt $end ] && break; sleep 3
done
UNTIL=$(date -u +%FT%T.%NZ); echo "$UNTIL" > $O/window_until.txt
timeout 60 rtk proxy docker logs --since $SINCE --until $UNTIL ragflow-go-app-api-1 > $O/api_window.txt 2>&1
for f in gold_put_resp r10_resp eval_post_resp; do echo "$f: $(head -c 600 $O/$f.json)"; done; tail -2 $O/eval_poll.txt
python3 -I -c "
import json;d=json.load(open('$O/gold_get.json'));print('R4', d['code'], {k:len(v) for k,v in (d.get('data') or {}).items()})
d=json.load(open('$O/eval_get.json'));x=d['data'];print('R7',d['code'],x.get('status'),x.get('summary'),x.get('note'),x.get('error'))
for c in x.get('cases') or []: print(' case',{k:c.get(k) for k in ('question','recall','page_recall','doc_recall','mrr','false_positives','top_docs','error')})"
grep -v '"HTTP request"' $O/api_window.txt | cut -c1-400
