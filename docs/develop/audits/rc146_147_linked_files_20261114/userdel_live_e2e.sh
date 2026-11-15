#!/usr/bin/env bash
# Live check of "user delete keeps still-mapped Files" (merge cf7697442) on throwaway users and datasets, lab only.
# X uploads two LOCAL Files, links FX into a team dataset, invites Y; Y links FX into Y's own dataset. Admin deletes X:
# FX (row, Y's mapping, object) must survive and Y must still read the bytes; FX2 (unlinked by others) must go.
# Then Y removes its dataset, FX becomes owner-gone; with FX's create_time backdated past the repair's 1 h minimum,
# the repair dry run must list it and --apply must remove the object, the row and the empty folder bucket.
# Prints ids and checks; never a token or password.
set -u
API=http://172.31.250.11:9380/api/v1
ADM=http://172.31.250.11:9381/api/v1/admin
SP=/tmp/claude-1000/-home-jo-rf-ragflow-go/d17595e5-cd67-4759-9ae0-88f880357782/scratchpad
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
umask 077
. /home/jo/rf/ragflow_go/docs/develop/audits/vision_critical_path_20261018/p5_u2_admission_runs/scripts/lib.sh
j() { python3 -I -c "import sys,json; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }
check() { if [ "$2" = "$3" ]; then echo "PASS $1 ($2)"; else echo "FAIL $1: got '$2' want '$3'"; FAILS=$((FAILS+1)); fi; }
FAILS=0
need() { for v in "$@"; do [ -n "${!v}" ] || { echo "ABORT setup: $v empty"; exit 2; }; done; }
TAG=ude$(date +%H%M%S)
XE="${TAG}x@lab.invalid"; YE="${TAG}y@lab.invalid"
PW=$(python3 -I -c "import secrets; print('Ud' + secrets.token_hex(10) + '!')")

# Admin session: the bootstrap superuser's hash is of base64(password), as upstream init_superuser stores it. Token goes to a header file only.
python3 -I -c "import json,sys,base64; print(json.dumps({'email':'admin@ragflow.io','password':base64.b64encode(sys.argv[1].encode()).decode()}))" \
  "$(sed -n 's/^ADMIN_DEFAULT_PASSWORD=//p' /home/jo/rf/config_go/secrets/admin-bootstrap.env)" > "$W/al.json"
curl -s -m 30 -D "$W/ah" -o "$W/alr" -H 'Content-Type: application/json' -d @"$W/al.json" $ADM/login
echo "admin login code: $(j "d.get('code')" < "$W/alr")"
printf 'Authorization: %s\n' "$(sed -n 's/^[Aa]uthorization: *//p' "$W/ah" | tr -d '\r')" > "$W/ahdr"
acall() { curl -s -m 120 -H @"$W/ahdr" "$@"; }

mkuser() { # $1 email, $2 header-file name
  echo "create $1: $(acall -H 'Content-Type: application/json' -d "{\"username\":\"$1\",\"password\":\"$PW\"}" $ADM/users | j "d.get('code')")"
  curl -s -m 30 -D "$W/$2.h" -o "$W/$2.r" -H 'Content-Type: application/json' -d "{\"email\":\"$1\",\"password\":\"$PW\"}" $API/auth/login
  echo "login $1: $(j "d.get('code')" < "$W/$2.r")"
  printf 'Authorization: %s\n' "$(sed -n 's/^[Aa]uthorization: *//p' "$W/$2.h" | tr -d '\r')" > "$W/$2"
}
mkuser "$XE" xh; mkuser "$YE" yh
xcall() { curl -s -m 60 -H @"$W/xh" "$@"; }
ycall() { curl -s -m 60 -H @"$W/yh" "$@"; }
XID=$(SQL "select id from user where email='$XE'"); YID=$(SQL "select id from user where email='$YE'")
echo "XID=$XID YID=$YID"
need XID YID

printf 'USERDEL KEEP %s\n' "$TAG" > "$W/fx.txt"; printf 'USERDEL GONE %s\n' "$TAG" > "$W/fx2.txt"
xcall -F "file=@$W/fx.txt;filename=${TAG}_fx.txt" $API/files > "$W/u1"; xcall -F "file=@$W/fx2.txt;filename=${TAG}_fx2.txt" $API/files > "$W/u2"
FX=$(SQL "select id from file where name='${TAG}_fx.txt'"); FX2=$(SQL "select id from file where name='${TAG}_fx2.txt'")
echo "FX=$FX FX2=$FX2 (upload codes $(j "d.get('code')" < "$W/u1") $(j "d.get('code')" < "$W/u2"))"
FXP=$(SQL "select parent_id from file where id='$FX'"); FXL=$(SQL "select location from file where id='$FX'")
FX2P=$(SQL "select parent_id from file where id='$FX2'"); FX2L=$(SQL "select location from file where id='$FX2'")
need FX FX2 FXP FXL FX2P FX2L
echo "FX at ($FXP, $FXL) type=$(SQL "select concat(tenant_id='$XID',created_by='$XID',source_type) from file where id='$FX'")"

DX=$(xcall -H 'Content-Type: application/json' -d "{\"name\":\"${TAG}_X\"}" $API/datasets | j "d['data']['id']")
echo "DX=$DX team: $(xcall -X PUT -H 'Content-Type: application/json' -d '{"permission":"team"}' $API/datasets/$DX | j "d.get('code')") perm=$(SQL "select permission from knowledgebase where id='$DX'")"
echo "link FX->DX: $(xcall -H 'Content-Type: application/json' -d "{\"file_ids\":[\"$FX\"],\"kb_ids\":[\"$DX\"]}" "$API/files/link-to-datasets?mode=add" | j "d.get('code')")"
echo "invite Y: $(xcall -H 'Content-Type: application/json' -d "{\"email\":\"$YE\"}" $API/tenants/$XID/users | j "d.get('code')")"
echo "Y accepts: $(ycall -X PATCH $API/tenants/$XID | j "d.get('code')") role=$(SQL "select role from user_tenant where user_id='$YID' and tenant_id='$XID'")"
DY=$(ycall -H 'Content-Type: application/json' -d "{\"name\":\"${TAG}_Y\"}" $API/datasets | j "d['data']['id']")
echo "DY=$DY"
need DX DY
echo "Y links FX->DY: $(ycall -H 'Content-Type: application/json' -d "{\"file_ids\":[\"$FX\"],\"kb_ids\":[\"$DY\"]}" "$API/files/link-to-datasets?mode=add" | j "(d.get('code'), d.get('message'))")"
sleep 3
DYD=$(SQL "select id from document where kb_id='$DY'")
need DYD
echo "DYD=$DYD maps=$(SQL "select file_id from file2document where document_id='$DYD'") FX mappings=$(SQL "select count(*) from file2document where file_id='$FX'")"
ycall -o "$W/before" $API/datasets/$DY/documents/$DYD
check "Y reads the bytes before" "$(cat "$W/before")" "$(cat "$W/fx.txt")"

echo "--- admin deletes X"
echo "deactivate X: $(acall -X PUT -H 'Content-Type: application/json' -d '{"activate_status":"off"}' $ADM/users/$XE/activate | j "d.get('code')")"
acall -X DELETE $ADM/users/$XE > "$W/del"; j "d.get('code')" < "$W/del"; j "d.get('message')" < "$W/del"
check "kept line" "$(grep -c 'Kept 1 files still linked' "$W/del")" 1
check "X user row gone" "$(SQL "select count(*) from user where id='$XID'")" 0
check "DX gone" "$(SQL "select count(*) from document where kb_id='$DX'")" 0
check "FX row kept" "$(SQL "select count(*) from file where id='$FX'")" 1
check "Y's mapping kept" "$(SQL "select file_id from file2document where document_id='$DYD'")" "$FX"
check "FX mappings = Y's only" "$(SQL "select count(*) from file2document where file_id='$FX'")" 1
ycall -o "$W/after" $API/datasets/$DY/documents/$DYD
check "Y reads the bytes after" "$(cat "$W/after")" "$(cat "$W/fx.txt")"
check "FX2 row gone (control)" "$(SQL "select count(*) from file where id='$FX2'")" 0
mstat() { docker exec -e MC_HOST_l="http://$(cat /home/jo/rf/config_go/secrets/infra/minio-user):$(cat /home/jo/rf/config_go/secrets/infra/minio-password)@127.0.0.1:9000" ragflow-go-stack-minio-go-1 mc stat "l/ragflow-go/$1/$2" >/dev/null 2>&1 && echo present || echo absent; }
check "FX object kept" "$(mstat "$FXP" "$FXL")" present
check "FX2 object gone (control)" "$(mstat "$FX2P" "$FX2L")" absent

echo "--- Y deletes DY; FX becomes owner-gone"
echo "delete DY: $(ycall -X DELETE -H 'Content-Type: application/json' -d "{\"ids\":[\"$DY\"]}" $API/datasets | j "d.get('code')")"
sleep 3
check "FX unmapped" "$(SQL "select count(*) from file2document where file_id='$FX'")" 0
SQL "update file set create_time=create_time-7200000 where id='$FX'" >/dev/null   # throwaway row: past the 1 h minimum
echo "FXP=$FXP FX=$FX FXL=$FXL" > "$SP/userdel_live_ids.txt"
echo "FAILS=$FAILS (repair phase follows separately)"
