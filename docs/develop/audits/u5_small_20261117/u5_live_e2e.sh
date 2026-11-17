#!/usr/bin/env bash
# Live e2e of unit 5 (lab only, throwaway dataset): RC-170 fork rename renames the dataset folder. Never prints the token.
set -u
API=http://172.31.250.11:9380/api/v1
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
umask 077
printf 'Authorization: Bearer %s\n' "$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token)" > "$W/h"
. /home/jo/rf/ragflow_go/docs/develop/audits/vision_critical_path_20261018/p5_u2_admission_runs/scripts/lib.sh
j() { python3 -I -c "import sys,json; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }
call() { curl -s -m 60 -H @"$W/h" "$@"; }
check() { if [ "$2" = "$3" ]; then echo "PASS $1 ($2)"; else echo "FAIL $1: got '$2' want '$3'"; FAILS=$((FAILS+1)); fi; }
FAILS=0; TAG=u5e2e$(date +%H%M%S)
D=$(call -H 'Content-Type: application/json' -d "{\"name\":\"${TAG}_old\",\"embedding_model\":\"jinaai/jina-embeddings-v4@default@HuggingFace\"}" $API/datasets | j "d['data']['id']")
printf 'one\n' > "$W/a.txt"; call -F "file=@$W/a.txt;filename=a.txt" $API/datasets/$D/documents >/dev/null
OLDF=$(SQL "select id from file where name='${TAG}_old' and type='folder'")
echo "D=$D folder=$OLDF"
R=$(call -X PUT -H 'Content-Type: application/json' -d "{\"name\":\"${TAG}_new\"}" $API/datasets/$D)
check "rename accepted" "$(echo "$R" | j "d['code']")" 0
check "folder renamed in place (RC-170)" "$(SQL "select name from file where id='$OLDF'")" "${TAG}_new"
printf 'two\n' > "$W/b.txt"; call -F "file=@$W/b.txt;filename=b.txt" $API/datasets/$D/documents >/dev/null
check "no second dataset folder" "$(SQL "select count(*) from file where type='folder' and name in ('${TAG}_old','${TAG}_new')")" 1
check "both docs' Files in the one folder" "$(SQL "select count(*) from file where parent_id='$OLDF'")" 2
call -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$D\"]}" $API/datasets >/dev/null; sleep 3
check "no rows left" "$(SQL "select count(*) from document where kb_id='$D'")" 0
echo "FAILS=$FAILS"
