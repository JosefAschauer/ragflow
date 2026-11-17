# Shared helpers for the unit 7 P1 acceptance (lab only). Never prints the token.
API=http://172.31.250.11:9380/api/v1
W=${W:-$(mktemp -d)}
umask 077
printf 'Authorization: Bearer %s\n' "$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token)" > "$W/h"
. /home/jo/rf/ragflow_go/docs/develop/audits/vision_critical_path_20261018/p5_u2_admission_runs/scripts/lib.sh
j() { python3 -I -c "import sys,json; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }
call() { curl -s -m 120 -H @"$W/h" "$@"; }
jpost() { call -H 'Content-Type: application/json' -X "${3:-POST}" -d "$2" "$1"; }
FAILS=0
check() { if [ "$2" = "$3" ]; then echo "PASS $1 ($2)"; else echo "FAIL $1: got '$2' want '$3'"; FAILS=$((FAILS+1)); fi; }
