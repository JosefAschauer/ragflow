#!/usr/bin/env bash
# Live e2e of RC-153 unit 3 on throwaway folders (lab only). Prints ids, codes and checks; never the token.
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
commit() { jpost "$API/folders/$1/commits" "{\"message\":\"u7 e2e\",\"files\":[$2]}"; }
up() { printf '%s\n' "$3" > "$W/$2"; call -F "parent_id=$1" -F "file=@$W/$2;filename=$2" $API/files | j "d['data'][0]['id']"; }
mod() { printf '{"file_id":"%s","file_name":"%s","operation":"modify","content":"%s"}' "$1" "$2" "$3"; }
FAILS=0
TAG=u7e2e$(date +%H%M%S)

F=$(jpost $API/files "{\"name\":\"${TAG}_F\",\"type\":\"folder\"}" | j "d['data']['id']")
B=$(jpost $API/files "{\"name\":\"sub\",\"type\":\"folder\",\"parent_id\":\"$F\"}" | j "d['data']['id']")
G=$(jpost $API/files "{\"name\":\"${TAG}_G\",\"type\":\"folder\"}" | j "d['data']['id']")
A1=$(up "$F" a1.txt ORIG1); A2=$(up "$F" a2.txt ORIG2); S1=$(up "$B" s1.txt ORIGS)
echo "F=$F B=$B G=$G A1=$A1 A2=$A2 S1=$S1"

# 1. Item 1: a File in a subfolder, committed through F, reads its committed bytes.
R=$(commit "$F" "$(mod $S1 s1.txt SUBCOMMITTED)")
check "subfolder commit accepted" "$(echo "$R" | j "d['code']")" 0
check "subfolder live read (item 1)" "$(call $API/files/$S1)" "SUBCOMMITTED"
check "subfolder object in its parent's bucket" "$(SQL "select new_bucket from file_commit_item where file_id='$S1'")" "$B"

# 2. Two root Files committed with the same content share one object.
R=$(commit "$F" "$(mod $A1 a1.txt SHARED),$(mod $A2 a2.txt SHARED)")
C2=$(echo "$R" | j "d['data']['id']")
check "shared commit accepted" "$(echo "$R" | j "d['code']")" 0
check "A1 and A2 name one key" "$(SQL "select count(distinct location) from file where id in ('$A1','$A2')")" 1

# 3. Item 3: move A1 to G; A2 still reads, A1 reads at G, history of A1 still reads.
R=$(jpost $API/files/move "{\"src_file_ids\":[\"$A1\"],\"dest_file_id\":\"$G\"}")
check "move accepted" "$(echo "$R" | j "d['code']")" 0
check "sibling A2 reads after move (item 3)" "$(call $API/files/$A2)" "SHARED"
check "moved A1 reads at G" "$(call $API/files/$A1)" "SHARED"
check "history of A1 reads after move" "$(call $API/folders/$F/commits/$C2/files/$A1/content | j "d['data']['content']")" "SHARED"

# 4. D1: delete A2; the object stays while history names it.
R=$(call -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$A2\"]}" $API/files)
check "delete A2 accepted" "$(echo "$R" | j "d['code']")" 0
check "history of A2 reads after its delete (D1)" "$(call $API/folders/$F/commits/$C2/files/$A2/content | j "d['data']['content']")" "SHARED"

# 5. D5: a folder move keeps the folder id and its commit history.
R=$(jpost $API/files/move "{\"src_file_ids\":[\"$B\"],\"dest_file_id\":\"$G\"}")
check "folder move accepted" "$(echo "$R" | j "d['code']")" 0
check "moved folder keeps its id (D5)" "$(SQL "select parent_id from file where id='$B'")" "$G"
check "S1 reads after its folder moved" "$(call $API/files/$S1)" "SUBCOMMITTED"

# 6. RC-163: two changes on one File are refused before any Put.
R=$(commit "$G" "$(mod $A1 a1.txt X1),$(mod $A1 a1.txt X2)")
check "duplicate file id refused 400" "$(echo "$R" | j "d['code']")" 400

# Cleanup: folder delete removes rows, then releases objects no row names.
for X in "$F" "$G"; do call -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$X\"]}" $API/files >/dev/null; done
sleep 3
check "no File rows left" "$(SQL "select count(*) from file where id in ('$F','$B','$G','$A1','$A2','$S1')")" 0
check "no commit rows left on F, B and G" "$(SQL "select count(*) from file_commit where folder_id in ('$F','$B','$G')")" 0
echo "FAILS=$FAILS"
echo "BUCKETS $F $B $G"
