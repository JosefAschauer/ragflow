# wp3acc lib (lab only). Token from the identity file, passed on stdin, never printed.
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp3acc
TEN=18ae692a25c011f0b40b0242ac140007
B=http://127.0.0.1:9380/api/v1
SQL() { timeout 60 docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go -N' <<< "$1"; }
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
# AJ METHOD PATH [json-body-file]: JSON call with the regular API token
AJ() { local m=$1 p=$2 f=${3:-/dev/null}; { _tok; cat "$f"; } | timeout 600 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 580 -X $m -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B$p'"; }
AG() { _tok | timeout 120 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 100 -H \"Authorization: \$T\" '$B$1'"; }
[ -f $W/state.env ] && . $W/state.env
save() { echo "$1=$2" >> $W/state.env; eval "$1=$2"; }
