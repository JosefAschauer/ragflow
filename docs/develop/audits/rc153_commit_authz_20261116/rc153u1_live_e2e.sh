#!/usr/bin/env bash
# Live e2e of RC-153 unit 1 (commit guard) on throwaway rows (lab only). Prints ids, codes and checks; never the token.
set -u
API=http://172.31.250.11:9380/api/v1
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
umask 077
printf 'Authorization: Bearer %s\n' "$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token)" > "$W/h"
. /home/jo/rf/ragflow_go/docs/develop/audits/vision_critical_path_20261018/p5_u2_admission_runs/scripts/lib.sh
j() { python3 -I -c "import sys,json; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }
call() { curl -s -m 60 -H @"$W/h" "$@"; }
jpost() { call -H 'Content-Type: application/json' -d "$2" "$1"; }
check() { if [ "$2" = "$3" ]; then echo "PASS $1 ($2)"; else echo "FAIL $1: got '$2' want '$3'"; FAILS=$((FAILS+1)); fi; }
commit() { jpost "$API/folders/$1/commits" "{\"message\":\"rc153 e2e\",\"files\":[$2]}"; }
FAILS=0
TAG=rc153e2e$(date +%H%M%S)

# A LOCAL folder F with a subfolder S and a file x.txt.
F=$(jpost $API/files "{\"name\":\"${TAG}_F\",\"type\":\"folder\"}" | j "d['data']['id']")
S=$(jpost $API/files "{\"name\":\"sub\",\"type\":\"folder\",\"parent_id\":\"$F\"}" | j "d['data']['id']")
printf 'ORIGINAL\n' > "$W/x.txt"
X=$(call -F "parent_id=$F" -F "file=@$W/x.txt;filename=x.txt" $API/files | j "d['data'][0]['id']")
echo "F=$F S=$S X=$X"

# 1. Owner modifies a LOCAL file in the folder: accepted, and the live read returns the new bytes.
R=$(commit "$F" "{\"file_id\":\"$X\",\"file_name\":\"x.txt\",\"operation\":\"modify\",\"content\":\"COMMITTED\"}")
check "owner modify accepted" "$(echo "$R" | j "d['code']")" 0
check "live read after commit" "$(call $API/files/$X)" "COMMITTED"

# 2. A folder row as target (G4): BadRequest, nothing written.
R=$(commit "$F" "{\"file_id\":\"$S\",\"file_name\":\"sub\",\"operation\":\"modify\",\"content\":\"Z\"}")
check "folder target refused 400" "$(echo "$R" | j "d['code']")" 400
check "folder target message" "$(echo "$R" | j "d['message'].split(': ')[0]")" "commit target is not a file"

# 3. A knowledgebase File (G5) through its own parent folder: BadRequest; its location is unchanged.
D=$(jpost $API/datasets "{\"name\":\"${TAG}_D\"}" | j "d['data']['id']")
printf 'DOC BYTES\n' > "$W/d.txt"
DD=$(call -F "file=@$W/d.txt;filename=d.txt" $API/datasets/$D/documents | j "d['data'][0]['id']")
K=$(SQL "select file_id from file2document where document_id='$DD'")
KP=$(SQL "select parent_id from file where id='$K'")
KLOC=$(SQL "select location from file where id='$K'")
echo "D=$D DD=$DD K=$K KP=$KP src=$(SQL "select source_type from file where id='$K'")"
R=$(commit "$KP" "{\"file_id\":\"$K\",\"file_name\":\"d.txt\",\"operation\":\"modify\",\"content\":\"EVIL\"}")
check "knowledgebase target refused 400" "$(echo "$R" | j "d['code']")" 400
check "knowledgebase target message" "$(echo "$R" | j "d['message'].split(': ')[0]")" "commit target is not a local file"
check "knowledgebase location unchanged" "$(SQL "select location from file where id='$K'")" "$KLOC"

# 4. A File outside the commit folder's tree: hidden refusal (not 0, not 500); its location is unchanged.
R=$(commit "$F" "{\"file_id\":\"$K\",\"file_name\":\"d.txt\",\"operation\":\"modify\",\"content\":\"EVIL\"}")
code=$(echo "$R" | j "d['code']")
check "outside-tree target refused" "$([ "$code" != 0 ] && [ "$code" != 500 ] && echo yes)" yes
echo "  outside-tree answer: code=$code message=$(echo "$R" | j "d['message']")"
check "outside-tree location unchanged" "$(SQL "select location from file where id='$K'")" "$KLOC"

# 5. Rename collision with a sibling (G6): BadRequest.
printf 'Y\n' > "$W/y.txt"
Y=$(call -F "parent_id=$F" -F "file=@$W/y.txt;filename=y.txt" $API/files | j "d['data'][0]['id']")
R=$(commit "$F" "{\"file_id\":\"$Y\",\"file_name\":\"y.txt\",\"operation\":\"rename\",\"old_name\":\"y.txt\",\"new_name\":\"X.TXT\"}")
check "rename collision refused 400" "$(echo "$R" | j "d['code']")" 400

# Cleanup.
call -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$D\"]}" $API/datasets >/dev/null
call -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$F\"]}" $API/files >/dev/null
sleep 3
check "no File rows left under F" "$(SQL "select count(*) from file where id in ('$F','$S','$X','$Y')")" 0
check "no documents left in D" "$(SQL "select count(*) from document where kb_id='$D'")" 0
echo "commit rows on F (history kept by design): $(SQL "select count(*) from file_commit where folder_id='$F'")"
echo "FAILS=$FAILS"
