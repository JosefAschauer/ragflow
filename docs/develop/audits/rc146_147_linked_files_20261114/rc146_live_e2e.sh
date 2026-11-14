#!/usr/bin/env bash
# Live e2e of the RC-146/147 fix on throwaway datasets (lab only). Prints ids, states and checks; never the token.
set -u
API=http://172.31.250.11:9380/api/v1
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
umask 077
printf 'Authorization: Bearer %s\n' "$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token)" > "$W/h"
. /home/jo/rf/ragflow_go/docs/develop/audits/vision_critical_path_20261018/p5_u2_admission_runs/scripts/lib.sh
j() { python3 -I -c "import sys,json; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }
call() { curl -s -m 60 -H @"$W/h" "$@"; }
check() { if [ "$2" = "$3" ]; then echo "PASS $1 ($2)"; else echo "FAIL $1: got '$2' want '$3'"; FAILS=$((FAILS+1)); fi; }
FAILS=0
TAG=rc146e2e$(date +%H%M%S)
printf 'SOURCE BYTES from A\n' > "$W/a.txt"; printf 'TARGET OWN BYTES in B\n' > "$W/b.txt"

A=$(call -H 'Content-Type: application/json' -d "{\"name\":\"${TAG}_A\"}" $API/datasets | j "d['data']['id']")
B=$(call -H 'Content-Type: application/json' -d "{\"name\":\"${TAG}_B\"}" $API/datasets | j "d['data']['id']")
echo "A=$A B=$B"
# B first gets its own x.txt (key x.txt in bucket B): the collision shape of r1 F1.
DB=$(call -F "file=@$W/b.txt;filename=x.txt" $API/datasets/$B/documents | j "d['data'][0]['id']")
DA=$(call -F "file=@$W/a.txt;filename=x.txt" $API/datasets/$A/documents | j "d['data'][0]['id']")
echo "DA=$DA DB=$DB"
F=$(SQL "select file_id from file2document where document_id='$DA'")
echo "F=$F $(SQL "select source_type,location from file where id='$F'")"
echo "link: $(call -H 'Content-Type: application/json' -d "{\"file_ids\":[\"$F\"],\"kb_ids\":[\"$B\"]}" "$API/files/link-to-datasets?mode=add")"
sleep 5
DL=$(SQL "select id from document where kb_id='$B' and id<>'$DB'")
echo "linked doc DL=$DL row: $(SQL "select name,location,source_type from document where id='$DL'")"
FL=$(SQL "select file_id from file2document where document_id='$DL'")
check "own File row" "$([ -n "$FL" ] && [ "$FL" != "$F" ] && echo yes)" yes
check "source File keeps one mapping" "$(SQL "select count(*) from file2document where file_id='$F'")" 1
check "linked location differs from x.txt" "$([ "$(SQL "select location from document where id='$DL'")" != x.txt ] && echo yes)" yes
check "linked download = A bytes" "$(call $API/datasets/$B/documents/$DL)" "SOURCE BYTES from A"
check "B own download unchanged" "$(call $API/datasets/$B/documents/$DB)" "TARGET OWN BYTES in B"
echo "delete A: $(call -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$A\"]}" $API/datasets)"
sleep 3
check "linked download after A delete" "$(call $API/datasets/$B/documents/$DL)" "SOURCE BYTES from A"
check "linked File row after A delete" "$(SQL "select count(*) from file where id='$FL'")" 1
echo "delete linked doc: $(call -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$DL\"]}" $API/datasets/$B/documents)"
sleep 2
check "B own download after linked delete" "$(call $API/datasets/$B/documents/$DB)" "TARGET OWN BYTES in B"
echo "delete B: $(call -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$B\"]}" $API/datasets)"
sleep 3
check "no rows left" "$(SQL "select count(*) from document where kb_id in ('$A','$B')")" 0
check "no knowledgebase File rows left for the docs" "$(SQL "select count(*) from file where id in ('$F','$FL')")" 0
echo "FAILS=$FAILS"
