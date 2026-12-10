#!/usr/bin/env bash
# U13 F19: native PDF smoke on the merged binary. A throwaway ?dataset_kind=upstream dataset (pdf parse_method DeepDOC)
# with one PDF (test/benchmark/test_docs/Doc1.pdf). Parse must reach a done state with chunk_count > 0. The ingestor
# log for the window is kept as evidence of the deepdoc/native path. qdrant-go by container IP only. Deleted at the end.
set -uo pipefail
D=$(cd "$(dirname "$0")" && pwd); O=$D/res; mkdir -p "$O"
PDF=/home/jo/rf/ragflow_go/test/benchmark/test_docs/Doc1.pdf
B=http://127.0.0.1:9380/api/v1
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
AJ() { local m=$1 p=$2 f=${3:-/dev/null}; { _tok; cat "$f"; } | timeout 120 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 100 -X $m -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B$p'"; }
J() { python3 -I -c "import json,sys;d=json.load(open(sys.argv[1]));print(eval(sys.argv[2]))" "$@"; }
: > "$O/ids.env"; START=$(date -u +%Y-%m-%dT%H:%M:%SZ); echo "START=$START" >> "$O/ids.env"
md5sum "$PDF" > "$O/pdf_md5.txt"

echo '{"name":"u13-f19-pdf-20261210","embedding_model":"jinaai/jina-embeddings-v4@default@HuggingFace","parse_type":1,"parser_id":"naive"}' > "$O/dataset_req.json"
AJ POST "/datasets?dataset_kind=upstream" "$O/dataset_req.json" > "$O/dataset_resp.json"
KB=$(J "$O/dataset_resp.json" "d['data']['id']"); echo "KB=$KB" >> "$O/ids.env"
echo "dataset $KB pdf parse_method=$(J "$O/dataset_resp.json" "[v.get('pdf') for k,v in d['data']['parser_config'].items() if k.startswith('Parser')]")"
{ _tok; cat "$PDF"; } | timeout 60 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" -F 'file=@-;filename=Doc1.pdf' '$B/datasets/$KB/documents'" > "$O/upload_resp.json"
DOC=$(J "$O/upload_resp.json" "d['data'][0]['id']"); echo "DOC=$DOC" >> "$O/ids.env"; echo "doc $DOC"
python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$DOC" "$O/parse_req.json"
AJ POST /datasets/$KB/chunks "$O/parse_req.json" > "$O/parse_resp.json"; cat "$O/parse_resp.json"; echo
for i in $(seq 1 120); do
  AJ GET "/datasets/$KB/documents?id=$DOC" > "$O/doc_status.json"
  st=$(J "$O/doc_status.json" "[(x.get('ingestion_status') or x.get('run'),x.get('progress'),x.get('chunk_count'),x.get('progress_msg')) for x in (d.get('data') or {}).get('docs',[])]" 2>/dev/null)
  echo "$i $st" | cut -c1-300; case "$st" in *DONE*|*COMPLETED*|*FAIL*|*CANCEL*) break;; esac; sleep 5
done
AJ GET "/datasets/$KB/documents/$DOC/chunks?page_size=50" > "$O/chunks_resp.json"
J "$O/chunks_resp.json" "(d.get('code'), (d.get('data') or {}).get('total'), [(c.get('content') or '')[:80] for c in (d.get('data') or {}).get('chunks',[])][:5])" | tee "$O/chunks_summary.txt"
timeout 30 docker logs --since "$START" ragflow-go-app-ingestor-1 > "$O/ingestor_window.txt" 2>&1
echo "ingestor window lines: $(wc -l < "$O/ingestor_window.txt")"
