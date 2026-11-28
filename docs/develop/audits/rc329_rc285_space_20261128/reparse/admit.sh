#!/usr/bin/env bash
# Admit the 7 music DeepDOC PDFs for the RC-329 reparse through the lab API (run 1, delete true): admit.sh <response file>
set -uo pipefail
BODY='{"doc_ids":["2da6d50f6f558afdc8d579ed4f43da8e","73315c2e0193c15c970ac9397160e55f","945666b1cb86259cf1aa2f980f9914ae","989757ea015828b20789a6569a848ff5","a609de79673ac8d3af2478a27b6ba12b","ab7cd5ee29cf04ab502b10aff8ffb28c","ffd71d1b4004a2587d1f663eaa056081"],"run":1,"delete":true}'
{ timeout 60 docker exec ragflow-go-stack-mysql-go-1 sh -c 'mysql -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" ragflow_go -N -e "SELECT token FROM api_token WHERE tenant_id=\"18ae692a25c011f0b40b0242ac140007\" LIMIT 1" 2>/dev/null'; } \
 | timeout 900 docker exec -i ragflow-go-app-api-1 python3 -c "
import sys, urllib.request
tok = sys.stdin.readline().strip()
req = urllib.request.Request('http://127.0.0.1:9380/api/v1/documents/ingest', data=sys.argv[1].encode(), method='POST',
    headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok})
print(urllib.request.urlopen(req, timeout=880).read().decode())
" "$BODY" > "$1"
cat "$1"
