# wp9acc lib (lab only), adapted from wp3_acceptance/scripts/lib.sh. Token from the identity file, passed on stdin,
# never printed or saved. Scripts run from the scratchpad copy ($W); state ids live in $W/state.env.
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp9acc
TEN=18ae692a25c011f0b40b0242ac140007
B=http://127.0.0.1:9380/api/v1
STUB=http://chat-stub:18090
SQL() { timeout 60 docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go -N' <<< "$1"; }
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
# AJ METHOD PATH [json-body-file]: JSON call with the regular API token
AJ() { local m=$1 p=$2 f=${3:-/dev/null}; { _tok; cat "$f"; } | timeout 600 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 580 -X $m -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B$p'"; }
AG() { _tok | timeout 120 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 100 -H \"Authorization: \$T\" '$B$1'"; }
# ST ARGS...: a chat-stub control call from inside the api container (the stub has no host port)
ST() { timeout 40 docker exec ragflow-go-app-api-1 curl -sS -m 30 "$@"; }
# stub_begin RUN BODY-FILE: refuses when another run is active; stub_end RUN: ends it and prints the summary
stub_begin() { local a; a=$(ST $STUB/_run); case "$a" in *'"active": null'*) ;; *) echo "stub busy: $a" >&2; return 1;; esac
  docker exec -i ragflow-go-app-api-1 sh -c "curl -sS -m 30 -X PUT -H 'Content-Type: application/json' --data-binary @- $STUB/_run/$1" < "$2"; }
stub_end() { ST -X DELETE $STUB/_run/$1; }
TRANSCRIPTS=/home/jo/rf/ragflow_go/.runtime/chat-stub/transcripts
[ -f $W/state.env ] && . $W/state.env
save() { echo "$1=$2" >> $W/state.env; eval "$1=$2"; }
