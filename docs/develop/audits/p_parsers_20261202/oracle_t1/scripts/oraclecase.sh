#!/bin/bash
# oraclecase.sh <label> <image instance> <stub spec json>: the oracle on the lab case's ids, the lab export, the compare
set -u
S=/tmp/claude-1000/-home-jo-rf-ragflow-go/b53be991-fd56-429b-9c47-573cf0cd3725/scratchpad
L=$1; INST=$2; SPEC=$3; T=108f079994f84930bcc669dcbeb3fd7d
# --raw: JSON values verbatim (batch output escapes backslashes: the delimiter "\n" became a backslash and an n)
qr(){ docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go -N --raw -e "$0"' "$1"; }
KB=$(python3 -c "import json;print(json.load(open('$S/t1w/t1-state.json'))['datasets']['$L'])")
DOC=$(python3 -c "import json;print(json.load(open('$S/t1w/t1-state.json'))['documents']['$L'])")
IN=$S/$L-in; rm -rf $IN $S/$L-oracle $S/$L-lab $S/$L-cmp; mkdir -p $IN; cp $S/t1o/t1-figures.pdf $IN/source.pdf
qr "SELECT parser_config FROM fork_document_config WHERE doc_id='$DOC'" > $IN/doc_config.json
qr "SELECT parser_config FROM fork_dataset_profile WHERE kb_id='$KB'" > $IN/kb_config.json
python3 - "$IN" "$T" "$KB" "$DOC" "$INST" "$SPEC" <<'PY'
import json, sys
indir, T, kb, doc, inst, spec = sys.argv[1:]
assert json.load(open(indir + "/doc_config.json"))["delimiter"] == "\n"
json.dump({"tenant_id": T, "user_id": T, "kb_id": kb, "doc_id": doc, "to_page": 2, "image_instance": inst, "stub": json.loads(spec)},
          open(indir + "/case.json", "w"))
PY
python3 $S/mkoracle.py $IN $L
running=$(docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go -N -e "$0"' "SELECT COUNT(*) FROM ingestion_task WHERE status='RUNNING'"); echo "preflight running=$running"
(cd /home/jo/rf/ragflow_go && timeout 2400 bash vision_sidecar/harness/oracle.sh $IN $S/$L-oracle > $S/$L-oracle.log 2>&1); echo "oracle rc=$?"; grep -E "TASK|CHAT STUB \{" $S/$L-oracle.log | cut -c1-400
$S/labexport.sh $S/$L-oracle $S/$L-lab $T $KB $DOC > $S/$L-labexport.log 2>&1; echo "labexport rc=$?"
$S/cmp.sh $S/$L-oracle $S/$L-lab $S/$L-cmp > $S/$L-cmp.log 2>&1; echo "compare rc=$?"
python3 -c "
import json;r=json.load(open('$S/$L-cmp/compare.json'));t=r['text_points']
print('compare', {'points':(t['points_a'],t['points_b']),'only_a':t['only_a'],'only_b':t['only_b'],'payload_mismatch':t['payload_mismatch_count'],'vectors':(t['vectors']['checked'],len(t['vectors']['mismatch'])),'collections_ok':r['collections']['ok'],'objects':(r['objects']['a'],r['objects']['b'])})"
