#!/usr/bin/env bash
# U13 F10 (U12 smoke): a throwaway ?dataset_kind=upstream dataset with one document. Its Qdrant points must carry
# lexical_spec_kwd = u7-lexical-2-fnv1a32, and one text retrieval must hit. qdrant-go by container IP, never
# localhost:6333 (that is prod). Real Jina encode (allowed in the lab). The dataset is deleted at the end.
set -uo pipefail
D=$(cd "$(dirname "$0")" && pwd); O=$D/res; mkdir -p "$O"
QIP=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' qdrant-go)
case "$QIP" in 172.*) ;; *) echo "unexpected qdrant-go IP '$QIP'"; exit 1;; esac
B=http://127.0.0.1:9380/api/v1
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
AJ() { local m=$1 p=$2 f=${3:-/dev/null}; { _tok; cat "$f"; } | timeout 120 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 100 -X $m -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B$p'"; }
J() { python3 -I -c "import json,sys;d=json.load(open(sys.argv[1]));print(eval(sys.argv[2]))" "$@"; }
: > "$O/ids.env"

echo '{"name":"u13-f10-upstream-20261210","embedding_model":"jinaai/jina-embeddings-v4@default@HuggingFace","parse_type":1,"parser_id":"naive"}' > "$O/dataset_req.json"
AJ POST "/datasets?dataset_kind=upstream" "$O/dataset_req.json" > "$O/dataset_resp.json"
KB=$(J "$O/dataset_resp.json" "d['data']['id']"); echo "KB=$KB" >> "$O/ids.env"; echo "dataset $KB fork_parser_config=$(J "$O/dataset_resp.json" "'fork_parser_config' in d['data']")"
cat > "$O/f10_doc.txt" <<'EOF'
Varnholm Observatory sits on a granite ridge above the Saltmere fjord.
Its main instrument is the Orsk reflector, a 2.4 metre telescope finished in 1931.
The observatory measures the brightness of variable stars every clear night.
EOF
{ _tok; cat "$O/f10_doc.txt"; } | timeout 60 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" -F 'file=@-;filename=f10_doc.txt' '$B/datasets/$KB/documents'" > "$O/upload_resp.json"
DOC=$(J "$O/upload_resp.json" "d['data'][0]['id']"); echo "DOC=$DOC" >> "$O/ids.env"; echo "doc $DOC"
python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$DOC" "$O/parse_req.json"
AJ POST /datasets/$KB/chunks "$O/parse_req.json" > "$O/parse_resp.json"; cat "$O/parse_resp.json"; echo
for i in $(seq 1 72); do
  AJ GET "/datasets/$KB/documents?id=$DOC" > "$O/doc_status.json"
  st=$(J "$O/doc_status.json" "[(x.get('ingestion_status') or x.get('run'),x.get('progress'),x.get('chunk_count')) for x in (d.get('data') or {}).get('docs',[])]" 2>/dev/null)
  echo "$i $st"; case "$st" in *DONE*|*COMPLETED*|*FAIL*|*CANCEL*) break;; esac; sleep 5
done

# Qdrant: every point of this dataset, its lexical stamp
python3 -I - "$QIP" "$KB" "$DOC" > "$O/qdrant_points.txt" <<'EOF'
import json,sys,urllib.request
ip,kb,doc=sys.argv[1:]; base=f"http://{ip}:6333"
def post(p,b):
    r=urllib.request.Request(base+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST")
    return json.load(urllib.request.urlopen(r,timeout=30))
cols=[c["name"] for c in json.load(urllib.request.urlopen(base+"/collections",timeout=30))["result"]["collections"]]
for c in sorted(cols):
    res=post(f"/collections/{c}/points/scroll",{"limit":200,"with_payload":True,"with_vector":False,"filter":{"must":[{"key":"kb_id","match":{"value":kb}}]}})["result"]["points"]
    if not res: continue
    stamps={}
    for p in res:
        v=(p.get("payload") or {}).get("lexical_spec_kwd"); stamps[str(v)]=stamps.get(str(v),0)+1
    print(c,"points",len(res),"doc_ids",sorted({(p.get('payload') or {}).get('doc_id') for p in res}),"lexical_spec_kwd",stamps)
EOF
cat "$O/qdrant_points.txt"
echo '{"question":"Which telescope does Varnholm Observatory use?","dataset_ids":["'"$KB"'"],"similarity_threshold":0.2}' > "$O/retrieval_req.json"
AJ POST /retrieval "$O/retrieval_req.json" > "$O/retrieval_resp.json"
J "$O/retrieval_resp.json" "(d.get('code'), len((d.get('data') or {}).get('chunks',[])), [(c.get('document_id') or c.get('doc_id'), 'Orsk' in (c.get('content') or '')) for c in (d.get('data') or {}).get('chunks',[])][:3])"
