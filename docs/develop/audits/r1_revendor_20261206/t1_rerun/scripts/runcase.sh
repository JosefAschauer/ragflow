#!/bin/bash
# runcase.sh <label> <ctx> <id|name> <lab spec> <oracle spec>: tenant defaults, lab parse, oracle, compare (one case)
set -u
N=/tmp/claude-1000/s/857855589244/scratchpad; T=108f079994f84930bcc669dcbeb3fd7d; M1=ecb6d2a3e809439dae203f2e6a487c36
L=$1; CTX=$2; MODE=$3; LSPEC=$4; OSPEC=$5
q(){ docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go -N -e "$0"' "$1"; }
if [ "$MODE" = id ]; then
  q "UPDATE user_tenant SET llm_id='t1-vlm@vlm-o1@OpenRouter', tenant_llm_id='$M1', img2txt_id='t1-vlm@vlm-o1@OpenRouter', tenant_img2txt_id='$M1' WHERE tenant_id='$T' AND role='owner'"; INST=vlm-o1
else
  q "UPDATE user_tenant SET llm_id='t1-vlm@vlm-o1@OpenRouter', tenant_llm_id='$M1', img2txt_id='t1-vlm2@vlm-o2@OpenAI-API-Compatible', tenant_img2txt_id=NULL WHERE tenant_id='$T' AND role='owner'"; INST=vlm-o2
fi
echo "== $L $(date -u +%T) ctx=$CTX mode=$MODE"
$N/labcase.sh $L $CTX "$LSPEC" || { echo "labcase failed"; exit 1; }
[ "$OSPEC" = none ] && exit 0
$N/oraclecase.sh $L $INST "$OSPEC"
