# source lib.sh — helpers for U2 measurement M (lab only)
M=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/u2m
TEN=18ae692a25c011f0b40b0242ac140007
SQL() { timeout 60 docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go -N' <<< "$1"; }
TOK=$(SQL "select token from api_token where tenant_id='$TEN' and user_id is not null limit 1")
API() { timeout 300 docker exec -i ragflow-go-app-api-1 curl -sS -m 280 -H "Authorization: Bearer $TOK" "$@"; }
J() { API -H 'Content-Type: application/json' "$@"; }
B=http://127.0.0.1:9380/api/v1
[ -f $M/state.env ] && . $M/state.env
save() { echo "$1=$2" >> $M/state.env; eval "$1=$2"; }
