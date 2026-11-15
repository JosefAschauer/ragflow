#!/usr/bin/env bash
# Live check of RC-146 U6 on throwaway datasets (lab only): a dataset-file link carries the source's active
# ocr_override; an inactive one leaves the target's config. Prints ids and checks; never the token.
set -u
API=http://172.31.250.11:9380/api/v1
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
umask 077
printf 'Authorization: Bearer %s\n' "$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token)" > "$W/h"
. /home/jo/rf/ragflow_go/docs/develop/audits/vision_critical_path_20261018/p5_u2_admission_runs/scripts/lib.sh
j() { python3 -I -c "import sys,json; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }
call() { curl -s -m 60 -H @"$W/h" "$@"; }
check() { if [ "$2" = "$3" ]; then echo "PASS $1 ($2)"; else echo "FAIL $1: got '$2' want '$3'"; FAILS=$((FAILS+1)); fi; }
ocr_of() { SQL "select json_extract(parser_config,'\$.ocr_override') from fork_document_config where doc_id='$1'"; }
FAILS=0
TAG=u6e2e$(date +%H%M%S)
printf 'U6 ACTIVE\n' > "$W/a.txt"; printf 'U6 INHERIT\n' > "$W/i.txt"

A=$(call -H 'Content-Type: application/json' -d "{\"name\":\"${TAG}_A\"}" $API/datasets | j "d['data']['id']")
B=$(call -H 'Content-Type: application/json' -d "{\"name\":\"${TAG}_B\"}" $API/datasets | j "d['data']['id']")
echo "A=$A B=$B profiles=$(SQL "select count(*) from fork_dataset_profile where kb_id in ('$A','$B')")"
DA=$(call -F "file=@$W/a.txt;filename=active.txt" $API/datasets/$A/documents | j "d['data'][0]['id']")
DI=$(call -F "file=@$W/i.txt;filename=inherit.txt" $API/datasets/$A/documents | j "d['data'][0]['id']")
echo "DA=$DA DI=$DI"
# Source overrides, written directly on throwaway rows: one active, one inherit.
SQL "update fork_document_config set parser_config=json_set(parser_config,'\$.ocr_override',json_object('mode','explicit','languages',json_array('en'),'scan_policy','auto')) where doc_id='$DA'" >/dev/null
SQL "update fork_document_config set parser_config=json_set(parser_config,'\$.ocr_override',json_object('mode','inherit')) where doc_id='$DI'" >/dev/null
echo "source DA: $(ocr_of $DA)"; echo "source DI: $(ocr_of $DI)"
TARGET_OCR=$(SQL "select coalesce(json_extract(parser_config,'\$.ocr_override'),'NONE') from fork_dataset_profile where kb_id='$B'")
echo "target dataset ocr_override: $TARGET_OCR"
for D in $DA $DI; do
  F=$(SQL "select file_id from file2document where document_id='$D'")
  echo "link $D: $(call -H 'Content-Type: application/json' -d "{\"file_ids\":[\"$F\"],\"kb_ids\":[\"$B\"]}" "$API/files/link-to-datasets?mode=add" | j "d.get('code')")"
done
sleep 5
CA=$(SQL "select d.id from document d where d.kb_id='$B' and d.name like 'active%'")
CI=$(SQL "select d.id from document d where d.kb_id='$B' and d.name like 'inherit%'")
echo "copies CA=$CA CI=$CI"
check "active override carried" "$(ocr_of $CA)" "$(ocr_of $DA)"
WANT_I=$([ "$TARGET_OCR" = NONE ] && echo "NULL" || echo "$TARGET_OCR")  # SQL prints NULL for an absent key
check "inherit override not carried (target's value)" "$(ocr_of $CI)" "$WANT_I"
check "non-OCR key from the target (enrichment)" \
  "$(SQL "select json_extract(parser_config,'\$.enrichment') from fork_document_config where doc_id='$CA'")" \
  "$(SQL "select json_extract(parser_config,'\$.enrichment') from fork_dataset_profile where kb_id='$B'")"
echo "delete: $(call -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$A\",\"$B\"]}" $API/datasets | j "d.get('code')")"
sleep 3
check "no rows left" "$(SQL "select count(*) from document where kb_id in ('$A','$B')")" 0
echo "FAILS=$FAILS"
