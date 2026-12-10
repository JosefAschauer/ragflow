#!/usr/bin/env bash
# U13 F8 (gate row 6a, f1-c): one agent run whose Retrieval tool reads a fork dataset through the deployed API.
# Path exercised: NewAgentServices -> RetrievalAdapter -> wireForkRetrievalEntries. Throwaway canvas, deleted at the end.
# Token from the identity file, passed on stdin, never printed. Lab only (api container, 127.0.0.1:9380).
set -uo pipefail
O=$(cd "$(dirname "$0")" && pwd)/res; mkdir -p "$O"
KB=415b04a62bad11f1b4cf95d41b044d0b   # TCM (fork profile)
Q='Which acupoints treat insomnia?'
TMPL=/home/jo/rf/ragflow_go/docs/develop/audits/readiness_20261107/wp3_acceptance/setup/canvas_create.json
B=http://127.0.0.1:9380/api/v1
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
AJ() { local m=$1 p=$2 f=${3:-/dev/null}; { _tok; cat "$f"; } | timeout 600 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 580 -N -X $m -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B$p'"; }

python3 -I - "$TMPL" "$KB" "$O" "$Q" <<'EOF'
import json,sys
tmpl,kb,o,q=sys.argv[1:]
c=json.load(open(tmpl)); d=c['dsl']
d['components']['Retrieval:Varn']['obj']['params']['kb_ids']=[kb]
d['components']['Retrieval:Varn']['obj']['params']['empty_response']='U13F8-EMPTY-RETRIEVAL'
json.dump({'title':'u13-f8-agent-tool-throwaway','dsl':d,'canvas_category':c.get('canvas_category','agent_canvas'),'permission':'me'},open(o+'/create_req.json','w'),indent=1)
json.dump({'question':q},open(o+'/run_req.json','w'))
json.dump({'question':q,'dataset_ids':[kb],'similarity_threshold':0.2,'top_k':1024},open(o+'/retrieval_req.json','w'))
EOF
AJ POST /agents "$O/create_req.json" > "$O/create_resp.json"
CID=$(python3 -I -c "import json,sys;d=json.load(open(sys.argv[1]));x=d.get('data') or {};print(x.get('id') or x.get('canvas_id') or '')" "$O/create_resp.json")
echo "canvas: ${CID:-<none>}"; [ -n "$CID" ] || { head -c 600 "$O/create_resp.json"; exit 1; }
echo "$CID" > "$O/canvas_id.txt"
AJ POST /retrieval "$O/retrieval_req.json" > "$O/retrieval_resp.json"
sleep 2; SINCE=$(date -u +%FT%T.%NZ)
AJ POST "/agents/$CID/run" "$O/run_req.json" > "$O/run_sse.txt"
sleep 3; UNTIL=$(date -u +%FT%T.%NZ); echo "$SINCE .. $UNTIL" > "$O/window.txt"
timeout 60 rtk proxy docker logs --since "$SINCE" --until "$UNTIL" ragflow-go-app-api-1 > "$O/api_window.txt" 2>&1
AJ DELETE "/agents/$CID" > "$O/delete_resp.json"
python3 -I - "$O" <<'EOF'
import json,sys,re
o=sys.argv[1]
ev=[];refs=[];ans=''
for line in open(o+'/run_sse.txt'):
    if not line.startswith('data:'): continue
    try: d=json.loads(line[5:])
    except Exception: continue
    if not isinstance(d,dict): continue
    ev.append(d.get('event'))
    data=d.get('data') if isinstance(d.get('data'),dict) else {}
    if d.get('event')=='message': ans+=str(data.get('content',''))
    r=data.get('reference')
    if isinstance(r,dict) and r.get('chunks'): refs=r['chunks']
ret=json.load(open(o+'/retrieval_resp.json'))
rids={c.get('id') or c.get('chunk_id') for c in (ret.get('data') or {}).get('chunks',[])}
log=open(o+'/api_window.txt').read()
out={'events':ev,'answer_chars':len(ans),'empty_marker':'U13F8-EMPTY-RETRIEVAL' in ans,
     'reference_chunks':len(refs),
     'reference_ids_in_retrieval':sum(1 for c in refs if (c.get('id') or c.get('chunk_id')) in rids),
     'retrieval_code':ret.get('code'),'retrieval_chunks':len(rids),
     'error_events':sum(1 for e in ev if e and 'error' in e),
     'log_lines':log.count('\n'),
     'log_hits':{p:len(re.findall(p,log,re.I)) for p in ['fork query','fork_retrieval','refus','error','panic','traceback','byte drift']},
     'delete_resp':open(o+'/delete_resp.json').read()[:200]}
json.dump(out,open(o+'/checks.json','w'),indent=1); print(json.dumps(out,indent=1))
EOF
