#!/usr/bin/env bash
# U13 F21 (RC-580 re-check): the F9 wiki fixture with NO embedding_model in the template config, on a tenant with no
# default embedding model: the compile passes only through the dataset-embedding fallback (wp17 component.go:178-179).
# Derived from f9/f9_build.sh. Recipe: build-wp17/u3-work/l7/smoke_wiki/notes.md. All ids are throwaway, saved in res/ids.env.
# Token from the identity file on stdin, never printed. Lab only.
set -uo pipefail
D=$(cd "$(dirname "$0")" && pwd); O=$D/res; mkdir -p "$O"
S=/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/smoke_wiki
RUN=u13f21wiki
B=http://127.0.0.1:9380/api/v1
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
AJ() { local m=$1 p=$2 f=${3:-/dev/null}; { _tok; cat "$f"; } | timeout 120 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 100 -X $m -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B$p'"; }
J() { python3 -I -c "import json,sys;d=json.load(open(sys.argv[1]));print(eval(sys.argv[2]))" "$@"; }
save() { echo "$1=$2" >> "$O/ids.env"; eval "$1=$2"; }
: > "$O/ids.env"

# 1. stub run (script from run 3; no default reply, so any extra model call misses loudly)
timeout 30 docker exec -i ragflow-go-chat-stub-chat-stub-1 /lab-python/bin/python -B /stub/chat_stub.py ctl begin $RUN "$(cat $S/stub_run3.json)" > "$O/stub_begin.txt" 2>&1; cat "$O/stub_begin.txt"

# 2. template group (run-3 body WITHOUT embedding_model; no template id)
python3 -I - "$S/group_put.json" "$O/group_req.json" <<'EOF'
import json,sys
g=json.load(open(sys.argv[1])); g['name']='u13-f21-wiki-20261210'; g['description']='throwaway U13 F21 fixture'
for t in g['templates']: t.pop('id',None); t['name']='u13-f21-wiki'; t['config'].pop('embedding_model')
assert all('embedding_model' not in t['config'] for t in g['templates'])
json.dump(g,open(sys.argv[2],'w'))
EOF
AJ POST /compilation-template-groups "$O/group_req.json" > "$O/group_resp.json"
save GROUP "$(J "$O/group_resp.json" "d['data']['id']")"; save TMPL "$(J "$O/group_resp.json" "d['data']['templates'][0]['id']")"
echo "group $GROUP template $TMPL"

# 3. pipeline canvas pinned to the new template, then publish
python3 -I - "$S/canvas.json" "$O/canvas_req.json" "$TMPL" <<'EOF'
import json,sys
c=json.load(open(sys.argv[1])); c['title']='u13-f21-wiki-pipeline-20261210'; c['description']='throwaway U13 F21 fixture'
for v in c['dsl']['components'].values():
    if v['obj']['component_name']=='Compiler': v['obj']['params']['compilation_template_id']=sys.argv[3]
json.dump(c,open(sys.argv[2],'w'))
EOF
AJ POST /agents "$O/canvas_req.json" > "$O/canvas_resp.json"; save CANVAS "$(J "$O/canvas_resp.json" "d['data']['id']")"
echo '{}' > "$O/empty.json"
AJ POST /agents/$CANVAS/publish "$O/empty.json" > "$O/publish_resp.json"; save VERSION "$(J "$O/publish_resp.json" "d['data']['id']")"
echo "canvas $CANVAS version $VERSION"

# 4. upstream-kind dataset on the pipeline
python3 -I -c "import json,sys;json.dump({'name':'u13-f21-wiki-20261210','embedding_model':'jinaai/jina-embeddings-v4@default@HuggingFace','parse_type':2,'pipeline_id':sys.argv[1],'pipeline_version_id':sys.argv[2]},open(sys.argv[3],'w'))" "$CANVAS" "$VERSION" "$O/dataset_req.json"
AJ POST "/datasets?dataset_kind=upstream" "$O/dataset_req.json" > "$O/dataset_resp.json"; save KB "$(J "$O/dataset_resp.json" "d['data']['id']")"
echo "dataset $KB"

# 5. upload kestrel.txt (multipart from stdin), parse
{ _tok; cat "$S/kestrel.txt"; } | timeout 60 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" -F 'file=@-;filename=kestrel.txt' '$B/datasets/$KB/documents'" > "$O/upload_resp.json"
save DOC "$(J "$O/upload_resp.json" "d['data'][0]['id']")"; echo "doc $DOC"
python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$DOC" "$O/parse_req.json"
AJ POST /datasets/$KB/chunks "$O/parse_req.json" > "$O/parse_resp.json"; cat "$O/parse_resp.json"; echo

# 6. wait for the document (bounded 6 min)
for i in $(seq 1 72); do
  AJ GET "/datasets/$KB/documents?id=$DOC" > "$O/doc_status.json"
  st=$(J "$O/doc_status.json" "[(x.get('run'),x.get('ingestion_status'),x.get('progress'),x.get('chunk_count')) for x in (d.get('data') or {}).get('docs',[])]" 2>/dev/null)
  echo "$i $st"; case "$st" in *DONE*|*COMPLETED*|*FAIL*|*CANCEL*) break;; esac; sleep 5
done
AJ GET "/datasets/$KB/artifacts" > "$O/artifacts.json"; head -c 1500 "$O/artifacts.json"; echo

python3 -I -c "import json,sys;g=json.load(open(sys.argv[1]));print('template config has embedding_model:',any('embedding_model' in (t.get('config') or {}) for t in g['data']['templates']))" "$O/group_resp.json" | tee "$O/template_check.txt"
timeout 20 docker exec ragflow-go-chat-stub-chat-stub-1 /lab-python/bin/python -B /stub/chat_stub.py ctl state > "$O/stub_state_after.txt" 2>&1; cat "$O/stub_state_after.txt"
