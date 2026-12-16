#!/usr/bin/env bash
# RC-649 U7 deploy plan V2 (tip run of every touched package, unit then mysql tier) and V3 (T6 on qdrant-go).
# Usage: v2v3.sh v3 | v2unit | v2it [pkg...]   WT defaults to the -u7 worktree; EV is the evidence dir.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-u7}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/u7deploy-evidence}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
UNIT_PKGS=(admin dao dao/locktest entity ingestion/knowledge_compile ingestion/service ingestion/task service service/document)
IT_PKGS=(dao ingestion/knowledge_compile ingestion/service ingestion/task service service/document admin)
QNET=ragflow-go-lab_qdrant-go-private
qcurl() { docker run --rm --network "$QNET" --read-only --cap-drop ALL curlimages/curl:8.10.1 -sS -m 20 "$@"; }
QSWEEP=()
qsweep() {
  local rc=$? p c left
  set +e
  for p in "${QSWEEP[@]}"; do
    left=$(qcurl "$QEP/collections" | grep -o "\"name\":\"[A-Za-z0-9_-]*\"" | cut -d'"' -f4)
    for c in $left; do
      case "$c" in "ragflow_u7it${p}"*|"chunks_ragflow_u7it${p}"*|"ragflow_conformance_${p}"*|*"_u7it${p}"*)
        echo "lab qdrant: deleting leftover $c"; qcurl -X DELETE "$QEP/collections/$c" > /dev/null ;; esac
    done
  done
  exit "$rc"
}
qd_init() {
  [ "$(docker network inspect -f '{{.Internal}}' "$QNET" 2>/dev/null)" = true ] || { echo "STOP $QNET not internal"; exit 1; }
  local ip; ip=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$QNET\").IPAddress}}" qdrant-go 2>/dev/null)
  [[ "$ip" =~ ^(10|172|192)\.[0-9.]+$ ]] || { echo "STOP qdrant-go has no private address ($ip)"; exit 1; }
  QEP="http://$ip:6333"; trap qsweep EXIT
}
qd_newrun() {
  QRUN="r$(date -u +%d%H%M%S)$((RANDOM % 10))"
  QCONF="c$(date -u +%m%d%H%M%S)$$$RANDOM"; QCONF=${QCONF:0:24}
  QSWEEP+=("$QRUN" "$QCONF")
}
summ() { # <log>
  printf "%s run=%s pass=%s fail=%s skip=%s pkg_ok=%s pkg_fail=%s\n" "$(basename "$1")" \
    "$(grep -c -- '^=== RUN' "$1")" "$(grep -c -- '--- PASS' "$1")" "$(grep -c -- '--- FAIL' "$1")" \
    "$(grep -c -- '--- SKIP' "$1")" "$(grep -cE '^ok[[:space:]]' "$1")" "$(grep -cE '^FAIL[[:space:]]' "$1")"
}
mkdir -p "$EV/v2" "$EV/v3"
echo "tip $(git -C "$WT" rev-parse --short HEAD) start $(date -u +%FT%TZ)"
case "${1:-}" in
v3)
  qd_init; qd_newrun
  # the mysql runner (tag integration) is the u7d gate's proven route to qdrant-go (it_run)
  BUILDER_EXTRA="-e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_$QCONF" \
    WT=$WT bash "$RUN" mysql -v -run '^TestRC653S8_StatusEventsReconcileOnQdrant$' ./internal/ingestion/knowledge_compile/ > "$EV/v3/t6.log" 2>&1
  echo "RUNNER-EXIT=$?" >> "$EV/v3/t6.log"; summ "$EV/v3/t6.log"
  grep -E -- '^(=== RUN|--- (PASS|FAIL|SKIP)|[[:space:]]+--- (PASS|FAIL|SKIP))' "$EV/v3/t6.log"
  ;;
v2unit)
  shift; pk=("${@:-${UNIT_PKGS[@]}}")
  for p in "${pk[@]}"; do
    l="$EV/v2/unit_${p//\//_}.log"
    WT=$WT bash "$RUN" test -v "./internal/$p/" > "$l" 2>&1; echo "RUNNER-EXIT=$?" >> "$l"; summ "$l"
  done
  ;;
v2it)
  shift; pk=("${@:-${IT_PKGS[@]}}"); qd_init
  for p in "${pk[@]}"; do
    qd_newrun; l="$EV/v2/it_${p//\//_}.log"
    BUILDER_EXTRA="-e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_$QCONF" \
      WT=$WT bash "$RUN" mysql -v "./internal/$p/" > "$l" 2>&1; echo "RUNNER-EXIT=$?" >> "$l"; summ "$l"
  done
  ;;
*) echo "usage: v2v3.sh v3|v2unit|v2it [pkg...]"; exit 2 ;;
esac
echo "end $(date -u +%FT%TZ)"
