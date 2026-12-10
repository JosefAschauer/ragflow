#!/usr/bin/env bash
# U13 F12 (RC-619 smoke): a throwaway fork-profile dataset (plain create, no dataset_kind) with one document, parsed
# so its chunk collection exists. Then on the deployed merged binary:
#   (a) POST /documents/ingest {run:1, delete:true}: succeeds and starts a run (the re-parse clear reads the chunk
#       groups through the router, document_parse.go:510);
#   (b) batch-update-status to the opposite status and back: succeeds, and the API window has no WARN
#       "failed to resolve knowledge compile variants" for the document (knowledge_compile_status.go:38-41);
#   (c) DELETE the document: succeeds, no document row, no point of it left.
# qdrant-go by container IP, never localhost:6333 (prod). Real Jina encode (allowed in the lab). The dataset is
# deleted at the end.
set -uo pipefail
D=$(cd "$(dirname "$0")" && pwd); O=$D/res; mkdir -p "$O"
QIP=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' qdrant-go)
case "$QIP" in 172.*) ;; *) echo "unexpected qdrant-go IP '$QIP'"; exit 1;; esac
B=http://127.0.0.1:9380/api/v1
API=ragflow-go-app-api-1
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
AJ() { local m=$1 p=$2 f=${3:-/dev/null}; { _tok; cat "$f"; } | timeout 120 docker exec -i $API sh -c "read -r T; curl -sS -m 100 -X $m -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B$p'"; }
J() { python3 -I -c "import json,sys;d=json.load(open(sys.argv[1]));print(eval(sys.argv[2]))" "$@"; }
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
SQL() { timeout 30 docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -N -ugolab ragflow_go' <<< "$1"; }
points() { # $1 label: every point of this dataset per collection
  python3 -I - "$QIP" "$KB" "$1" >> "$O/qdrant_points.txt" <<'EOF'
import json,sys,urllib.request
ip,kb,label=sys.argv[1:]; base=f"http://{ip}:6333"
def post(p,b):
    r=urllib.request.Request(base+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST")
    return json.load(urllib.request.urlopen(r,timeout=30))
cols=[c["name"] for c in json.load(urllib.request.urlopen(base+"/collections",timeout=30))["result"]["collections"]]
out=[]
for c in sorted(cols):
    try: res=post(f"/collections/{c}/points/scroll",{"limit":500,"with_payload":["doc_id","available_int"],"with_vector":False,"filter":{"must":[{"key":"kb_id","match":{"value":kb}}]}})["result"]["points"]
    except Exception as e: continue
    if res: out.append((c,len(res),sorted({str((p.get('payload') or {}).get('doc_id')) for p in res}),sorted({str((p.get('payload') or {}).get('available_int')) for p in res})))
print(label, "collections with this dataset:", out if out else "none", "| collections named for kb:", [c for c in cols if kb in c])
EOF
}
status() { AJ GET "/datasets/$KB/documents?id=$DOC" > "$O/doc_status_$1.json"; J "$O/doc_status_$1.json" "[(x.get('ingestion_status') or x.get('run'),x.get('progress'),x.get('chunk_count'),x.get('status')) for x in (d.get('data') or {}).get('docs',[])]"; }
wait_done() { for i in $(seq 1 90); do st=$(status "$1" 2>/dev/null); echo "$1 $i $st"; case "$st" in *DONE*|*COMPLETED*|*FAIL*|*CANCEL*) return 0;; esac; sleep 5; done; return 1; }
# RESUME_KB/RESUME_DOC: continue at step (a) on a dataset whose first parse completed.
if [ -n "${RESUME_KB:-}" ]; then KB=$RESUME_KB; DOC=$RESUME_DOC; echo "resume KB=$KB DOC=$DOC" | tee -a "$O/steps.txt"; else
: > "$O/ids.env"; : > "$O/qdrant_points.txt"; : > "$O/steps.txt"
T0=$(now); echo "T0=$T0" >> "$O/ids.env"

echo '{"name":"u13-f12-fork-20261210","embedding_model":"jinaai/jina-embeddings-v4@default@HuggingFace"}' > "$O/dataset_req.json"
AJ POST "/datasets" "$O/dataset_req.json" > "$O/dataset_resp.json"
KB=$(J "$O/dataset_resp.json" "d['data']['id']" 2>/dev/null); echo "KB=$KB" >> "$O/ids.env"
[ -n "$KB" ] || { echo "dataset create failed: $(cat "$O/dataset_resp.json")" | tee -a "$O/steps.txt"; exit 1; }
echo "dataset $KB fork_parser_config present: $(J "$O/dataset_resp.json" "'fork_parser_config' in d['data']")" | tee -a "$O/steps.txt"
# The fork profile admits only a naive/general PDF (or EPUB) with a local layout parser (canonical_plan.py:395-403);
# a .txt is refused "parser:general/DeepDOC". A one-page repo fixture:
PDF=/home/jo/rf/ragflow_go/test/benchmark/test_docs/Doc1.pdf; md5sum "$PDF" | tee -a "$O/steps.txt"
{ _tok; cat "$PDF"; } | timeout 60 docker exec -i $API sh -c "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" -F 'file=@-;filename=f12_doc.pdf' '$B/datasets/$KB/documents'" > "$O/upload_resp.json"
DOC=$(J "$O/upload_resp.json" "d['data'][0]['id']" 2>/dev/null); echo "DOC=$DOC" >> "$O/ids.env"; [ -n "$DOC" ] || { echo "upload failed: $(cat "$O/upload_resp.json")" | tee -a "$O/steps.txt"; exit 1; }; echo "doc $DOC" | tee -a "$O/steps.txt"
python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$DOC" "$O/parse_req.json"
AJ POST /datasets/$KB/chunks "$O/parse_req.json" > "$O/parse_resp.json"; echo "first parse: $(cat "$O/parse_resp.json")" | tee -a "$O/steps.txt"
wait_done parse1 | tail -1 | tee -a "$O/steps.txt"
case "$(status parse1b)" in *DONE*|*COMPLETED*) ;; *) echo "first parse not done; stopping (dataset $KB left for inspection)" | tee -a "$O/steps.txt"; exit 1;; esac
fi
echo "parse1 final: $(status parse1c)" | tee -a "$O/steps.txt"
points before_a

# (a) re-parse with delete true
TA=$(now); echo "TA=$TA" >> "$O/ids.env"
python3 -I -c "import json,sys;json.dump({'doc_ids':[sys.argv[1]],'run':1,'delete':True},open(sys.argv[2],'w'))" "$DOC" "$O/a_req.json"
AJ POST /documents/ingest "$O/a_req.json" > "$O/a_resp.json"; echo "(a) ingest run=1 delete=true: $(cat "$O/a_resp.json")" | tee -a "$O/steps.txt"
echo "(a) status right after: $(status a0)" | tee -a "$O/steps.txt"
echo "(a) task rows for doc: $(SQL "select count(*), max(create_time) from task where doc_id='$DOC'")" | tee -a "$O/steps.txt"
wait_done a | tail -1 | tee -a "$O/steps.txt"
points after_a

# (b) opposite status and back
TB=$(now); echo "TB=$TB" >> "$O/ids.env"
for s in 0 1; do
  python3 -I -c "import json,sys;json.dump({'doc_ids':[sys.argv[1]],'status':sys.argv[2]},open(sys.argv[3],'w'))" "$DOC" "$s" "$O/b_req_$s.json"
  AJ POST /datasets/$KB/documents/batch-update-status "$O/b_req_$s.json" > "$O/b_resp_$s.json"
  echo "(b) status -> $s: $(cat "$O/b_resp_$s.json") | row: $(status b$s)" | tee -a "$O/steps.txt"
  points "after_b_$s"
done
sleep 2
timeout 30 docker logs --since "$TB" $API > "$O/api_window_b.txt" 2>&1
echo "(b) WARN resolve-variants lines for doc: $(grep -c "failed to resolve knowledge compile variants.*$DOC\|$DOC.*failed to resolve knowledge compile variants" "$O/api_window_b.txt"); any resolve-variants line: $(grep -c 'failed to resolve knowledge compile variants' "$O/api_window_b.txt")" | tee -a "$O/steps.txt"

# (c) delete
TC=$(now); echo "TC=$TC" >> "$O/ids.env"
python3 -I -c "import json,sys;json.dump({'ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$DOC" "$O/c_req.json"
AJ DELETE /datasets/$KB/documents "$O/c_req.json" > "$O/c_resp.json"; echo "(c) delete: $(cat "$O/c_resp.json")" | tee -a "$O/steps.txt"
echo "(c) document rows left: $(SQL "select count(*) from document where id='$DOC'")" | tee -a "$O/steps.txt"
points after_c

# window scan, then cleanup
timeout 30 docker logs --since "$TA" $API > "$O/api_window.txt" 2>&1
echo "api window error|panic|traceback|byte drift lines: $(grep -ciE 'error|panic|traceback|byte drift' "$O/api_window.txt")" | tee -a "$O/steps.txt"
python3 -I -c "import json,sys;json.dump({'ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$KB" "$O/kb_del_req.json"
AJ DELETE /datasets "$O/kb_del_req.json" > "$O/kb_del_resp.json"; echo "dataset delete: $(cat "$O/kb_del_resp.json")" | tee -a "$O/steps.txt"
points after_dataset_delete
cat "$O/qdrant_points.txt"
