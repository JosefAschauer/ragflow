#!/bin/bash
# labcase.sh <label> <image_context_size> <stub spec json>: lab dataset, upload, parse under a stub run
set -u
S=/tmp/claude-1000/-home-jo-rf-ragflow-go/b53be991-fd56-429b-9c47-573cf0cd3725/scratchpad
L=$1; CTX=$2; SPEC=$3; T=108f079994f84930bcc669dcbeb3fd7d
q(){ docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go -N -e "$0"' "$1"; }
running=$(q "SELECT COUNT(*) FROM ingestion_task WHERE status='RUNNING'"); echo "preflight running=$running open-task=$(q "SELECT task_type, COUNT(*) FROM task WHERE progress<1 GROUP BY task_type" | tr '\n\t' ' :')"
[ "$running" = 0 ] || { echo refused; exit 3; }
$S/t1lab.sh dataset $L > $S/t1w/$L.dataset.out || exit 1
KB=$(python3 -c "import json;print(json.load(open('$S/t1w/t1-state.json'))['datasets']['$L'])")
q "UPDATE fork_dataset_profile SET parser_config = JSON_SET(parser_config, '$.image_context_size', $CTX) WHERE kb_id='$KB'"
$S/t1lab.sh upload $L /in/t1-figures.pdf t1-figures.pdf || exit 1
DOC=$(python3 -c "import json;print(json.load(open('$S/t1w/t1-state.json'))['documents']['$L'])")
echo "case $L kb=$KB doc=$DOC defaults=$(q "SELECT llm_id, IFNULL(tenant_llm_id,'-'), img2txt_id, IFNULL(tenant_img2txt_id,'-') FROM user_tenant WHERE tenant_id='$T'" | tr '\t' ' ')"
RUN=t1-$L-lab
trap "$S/stubctl.sh DELETE $RUN > $S/t1w/$RUN.end.json 2>&1" EXIT
$S/stubctl.sh PUT $RUN "$SPEC" > /dev/null
$S/t1lab.sh parse-wait $L $DOC | tee $S/t1w/$L.parse.out
$S/stubctl.sh DELETE $RUN > $S/t1w/$RUN.end.json 2>&1; trap - EXIT
python3 -c "import json;d=json.load(open('$S/t1w/$RUN.end.json'));print('lab stub', {k:d[k] for k in ('requests','hits','misses','statuses','multiset_sha256')})"
