#!/usr/bin/env bash
# RC-649 §4 acceptance fixture (lab only, throwaway), from the RC-644 recipe (rc644_acceptance_20261211/build.sh):
#   W  wiki canvas pinned to one wiki template id; documents d1, d2, d3 (kestrel_d{1,2,3}.txt)
#   S  group [knowledge_graph] canvas; one document (doc_struct.txt): the A3 same-tenant control
# Every model call goes to the chat stub (script mode, run rc649acc, no default: a miss is loud). Ids in res/ids.env.
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/lib.sh"
mkdir -p "$O"; : > "$O/ids.env"
SW=/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/smoke_wiki
RUN=rc649acc
EMB='jinaai/jina-embeddings-v4@default@HuggingFace'
LLM='lab-chat-stub@chat-stub@OpenAI-API-Compatible'
save() { echo "$1=$2" >> "$O/ids.env"; eval "$1=$2"; }

STUB begin $RUN "$(cat "$D/stub_script.json")" > "$O/stub_begin.txt" 2>&1; cat "$O/stub_begin.txt"

AJ GET /compilation-templates/builtins > "$O/builtins.json"
python3 -I - "$O" "$LLM" "$EMB" "$SW/group_put.json" <<'EOF'
import json,sys
o,llm,emb,wiki=sys.argv[1:5]
d=json.load(open(o+'/builtins.json'))['data']
ts=d if isinstance(d,list) else d.get('templates',d)
by={t['kind']:t for t in ts}
c=dict(by['knowledge_graph']['config']); c['llm_id']=llm; c['embedding_model']=emb
json.dump({'name':'rc649acc-struct-20261212','description':'throwaway RC-649 acceptance',
  'templates':[{'name':'rc649acc-graph','kind':'knowledge_graph','config':c}]},open(o+'/group_S_req.json','w'))
g=json.load(open(wiki)); g['name']='rc649acc-wiki-20261212'; g['description']='throwaway RC-649 acceptance'
for t in g['templates']: t.pop('id',None); t['name']='rc649acc-wiki'
json.dump(g,open(o+'/group_W_req.json','w'))
EOF
for X in W S; do
  AJ POST /compilation-template-groups "$O/group_${X}_req.json" > "$O/group_${X}_resp.json"
  save GROUP_$X "$(J "$O/group_${X}_resp.json" "d['data']['id']")"
done
save TMPL_W "$(J "$O/group_W_resp.json" "d['data']['templates'][0]['id']")"

echo '{}' > "$O/empty.json"
for X in W S; do
  python3 -I - "$SW/canvas.json" "$O/canvas_${X}_req.json" "$X" "$TMPL_W" "$(eval echo \$GROUP_$X)" <<'EOF'
import json,sys
src,dst,x,tmpl,group=sys.argv[1:6]
c=json.load(open(src)); c['title']='rc649acc-pipeline-'+x+'-20261212'; c['description']='throwaway RC-649 acceptance'
for v in c['dsl']['components'].values():
    if v['obj']['component_name']=='Compiler':
        p=v['obj']['params']; p.pop('compilation_template_id',None); p.pop('compilation_template_group_id',None)
        if x=='W': p['compilation_template_id']=tmpl
        else: p['compilation_template_group_id']=group
json.dump(c,open(dst,'w'))
EOF
  AJ POST /agents "$O/canvas_${X}_req.json" > "$O/canvas_${X}_resp.json"; save CANVAS_$X "$(J "$O/canvas_${X}_resp.json" "d['data']['id']")"
  AJ POST /agents/$(eval echo \$CANVAS_$X)/publish "$O/empty.json" > "$O/publish_${X}_resp.json"
  save VERSION_$X "$(J "$O/publish_${X}_resp.json" "d['data']['id']")"
done

for X in W S; do
  python3 -I -c "import json,sys;json.dump({'name':'rc649acc-'+sys.argv[4]+'-20261212','embedding_model':sys.argv[5],'parse_type':2,'pipeline_id':sys.argv[1],'pipeline_version_id':sys.argv[2],'language':'English'},open(sys.argv[3],'w'))" \
    "$(eval echo \$CANVAS_$X)" "$(eval echo \$VERSION_$X)" "$O/dataset_${X}_req.json" "$X" "$EMB"
  AJ POST "/datasets?dataset_kind=upstream" "$O/dataset_${X}_req.json" > "$O/dataset_${X}_resp.json"; save KB_$X "$(J "$O/dataset_${X}_resp.json" "d['data']['id']")"
done

up() { local kb=$1 f=$2 name=$3 out=$4; { _tok; cat "$f"; } | timeout 60 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" -F 'file=@-;filename=$name' '$B/datasets/$kb/documents'" > "$out"; }
for n in 1 2 3; do up "$KB_W" "$D/kestrel_d$n.txt" kestrel_d$n.txt "$O/upload_d$n.json"; save DOC_D$n "$(J "$O/upload_d$n.json" "d['data'][0]['id']")"; done
up "$KB_S" "$D/doc_struct.txt" orvanta.txt "$O/upload_S.json"; save DOC_S "$(J "$O/upload_S.json" "d['data'][0]['id']")"
python3 -I -c "import json,sys;json.dump({'document_ids':sys.argv[2:]},open(sys.argv[1],'w'))" "$O/parse_W_req.json" "$DOC_D1" "$DOC_D2" "$DOC_D3"
python3 -I -c "import json,sys;json.dump({'document_ids':sys.argv[2:]},open(sys.argv[1],'w'))" "$O/parse_S_req.json" "$DOC_S"
AJ POST /datasets/$KB_W/chunks "$O/parse_W_req.json" > "$O/parse_W_resp.json"; echo "parse W: $(cat "$O/parse_W_resp.json")"
AJ POST /datasets/$KB_S/chunks "$O/parse_S_req.json" > "$O/parse_S_resp.json"; echo "parse S: $(cat "$O/parse_S_resp.json")"
cat "$O/ids.env"
