#!/usr/bin/env bash
# RC-644 §4 acceptance fixture (lab only, throwaway). Three upstream-kind datasets on pipeline canvases:
#   W  wiki (F9 recipe, template id, kestrel.txt)            -> step 2 (P0 runtime: delete its only doc)
#   S  English, group [knowledge_graph, timeline], doc_struct -> steps 1, 3 and the keyword cases
#   C  Chinese, group [knowledge_graph], doc_zh               -> the non-English keyword cell
# All model calls go to the chat stub (script mode, run rc644acc, no default: a miss is loud). Ids in res/ids.env.
set -uo pipefail
D=$(cd "$(dirname "$0")" && pwd); O=$D/res; mkdir -p "$O"
S=/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/smoke_wiki
RUN=rc644acc
EMB='jinaai/jina-embeddings-v4@default@HuggingFace'
LLM='lab-chat-stub@chat-stub@OpenAI-API-Compatible'
B=http://127.0.0.1:9380/api/v1
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
AJ() { local m=$1 p=$2 f=${3:-/dev/null}; { _tok; cat "$f"; } | timeout 120 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 100 -X $m -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B$p'"; }
J() { python3 -I -c "import json,sys;d=json.load(open(sys.argv[1]));print(eval(sys.argv[2]))" "$@"; }
save() { echo "$1=$2" >> "$O/ids.env"; eval "$1=$2"; }
: > "$O/ids.env"

# 1. stub run
timeout 30 docker exec -i ragflow-go-chat-stub-chat-stub-1 /lab-python/bin/python -B /stub/chat_stub.py ctl begin $RUN "$(cat "$D/stub_script.json")" > "$O/stub_begin.txt" 2>&1; cat "$O/stub_begin.txt"

# 2. builtin structure configs (served by the live binary), with llm_id and the datasets' embedding model added
AJ GET /compilation-templates/builtins > "$O/builtins.json"
python3 -I - "$O" "$LLM" "$EMB" "$S/group_put.json" <<'EOF'
import json,sys
o,llm,emb,wiki=sys.argv[1:5]
d=json.load(open(o+'/builtins.json'))['data']
ts=d if isinstance(d,list) else d.get('templates',d)
by={t['kind']:t for t in ts}
def tmpl(kind,name):
    c=dict(by[kind]['config']); c['llm_id']=llm; c['embedding_model']=emb
    return {'name':name,'kind':kind,'config':c}
json.dump({'name':'rc644acc-struct-20261211','description':'throwaway RC-644 acceptance',
  'templates':[tmpl('knowledge_graph','rc644acc-graph'),tmpl('timeline','rc644acc-timeline')]},open(o+'/group_S_req.json','w'))
json.dump({'name':'rc644acc-zh-20261211','description':'throwaway RC-644 acceptance',
  'templates':[tmpl('knowledge_graph','rc644acc-graph-zh')]},open(o+'/group_C_req.json','w'))
g=json.load(open(wiki)); g['name']='rc644acc-wiki-20261211'; g['description']='throwaway RC-644 acceptance'
for t in g['templates']: t.pop('id',None); t['name']='rc644acc-wiki'
json.dump(g,open(o+'/group_W_req.json','w'))
print('builtin kinds',sorted(by))
EOF
for X in W S C; do
  AJ POST /compilation-template-groups "$O/group_${X}_req.json" > "$O/group_${X}_resp.json"
  save GROUP_$X "$(J "$O/group_${X}_resp.json" "d['data']['id']")"
done
save TMPL_W "$(J "$O/group_W_resp.json" "d['data']['templates'][0]['id']")"
echo "groups W=$GROUP_W S=$GROUP_S C=$GROUP_C wiki template $TMPL_W"

# 3. pipeline canvases: W pinned to the wiki template id; S and C on their group (no template id)
for X in W S C; do
  python3 -I - "$S/canvas.json" "$O/canvas_${X}_req.json" "$X" "$TMPL_W" "$(eval echo \$GROUP_$X)" <<'EOF'
import json,sys
src,dst,x,tmpl,group=sys.argv[1:6]
c=json.load(open(src)); c['title']='rc644acc-pipeline-'+x+'-20261211'; c['description']='throwaway RC-644 acceptance'
for v in c['dsl']['components'].values():
    if v['obj']['component_name']=='Compiler':
        p=v['obj']['params']; p.pop('compilation_template_id',None); p.pop('compilation_template_group_id',None)
        if x=='W': p['compilation_template_id']=tmpl
        else: p['compilation_template_group_id']=group
json.dump(c,open(dst,'w'))
EOF
  AJ POST /agents "$O/canvas_${X}_req.json" > "$O/canvas_${X}_resp.json"; save CANVAS_$X "$(J "$O/canvas_${X}_resp.json" "d['data']['id']")"
  echo '{}' > "$O/empty.json"
  AJ POST /agents/$(eval echo \$CANVAS_$X)/publish "$O/empty.json" > "$O/publish_${X}_resp.json"
  save VERSION_$X "$(J "$O/publish_${X}_resp.json" "d['data']['id']")"
done

# 4. datasets
for X in W S C; do
  LANG_X=English; [ $X = C ] && LANG_X=Chinese
  python3 -I -c "import json,sys;json.dump({'name':'rc644acc-'+sys.argv[4]+'-20261211','embedding_model':sys.argv[5],'parse_type':2,'pipeline_id':sys.argv[1],'pipeline_version_id':sys.argv[2],'language':sys.argv[6]},open(sys.argv[3],'w'))" \
    "$(eval echo \$CANVAS_$X)" "$(eval echo \$VERSION_$X)" "$O/dataset_${X}_req.json" "$X" "$EMB" "$LANG_X"
  AJ POST "/datasets?dataset_kind=upstream" "$O/dataset_${X}_req.json" > "$O/dataset_${X}_resp.json"; save KB_$X "$(J "$O/dataset_${X}_resp.json" "d['data']['id']")"
done
echo "datasets W=$KB_W S=$KB_S C=$KB_C"

# 5. upload and parse
up() { local kb=$1 f=$2 name=$3 out=$4; { _tok; cat "$f"; } | timeout 60 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" -F 'file=@-;filename=$name' '$B/datasets/$kb/documents'" > "$out"; }
up "$KB_W" "$S/kestrel.txt" kestrel.txt "$O/upload_W.json"; save DOC_W "$(J "$O/upload_W.json" "d['data'][0]['id']")"
up "$KB_S" "$D/doc_struct.txt" orvanta.txt "$O/upload_S.json"; save DOC_S "$(J "$O/upload_S.json" "d['data'][0]['id']")"
up "$KB_C" "$D/doc_zh.txt" qingsong.txt "$O/upload_C.json"; save DOC_C "$(J "$O/upload_C.json" "d['data'][0]['id']")"
for X in W S C; do
  python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$(eval echo \$DOC_$X)" "$O/parse_${X}_req.json"
  AJ POST /datasets/$(eval echo \$KB_$X)/chunks "$O/parse_${X}_req.json" > "$O/parse_${X}_resp.json"; echo "parse $X: $(cat "$O/parse_${X}_resp.json")"
done
cat "$O/ids.env"
