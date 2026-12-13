#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-650 X4 (rc650_fix_design_20261213.md, X4 page, as corrected by
# rc650_x4_implementer_brief.md). Adapted from u5_gate.sh: one package, internal/ingestion/task, with unit pins and
# one Qdrant integration pin. Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>`
# plus the log path; on success it prints `ok` lines only.
#
#   x4_gate.sh go        gofmt on touched Go files; the unit tier of internal/ingestion/task; then the unit pins -v
#                        (a unit-tier STOP lists the FAIL lines: on base the RED pins fail there)
#   x4_gate.sh qdrant    the package's integration tier, -run limited to the P1 pin, on qdrant-go; it must print
#                        `--- PASS` (a SKIP fails)
#   x4_gate.sh mutants   every $MUT/*.patch: apply, run the tier its prefix names, restore; table KILLED / SURVIVED /
#                        INVALID. Prefix tk- = unit pins, qd- = the P1 Qdrant pin
#
# Pin naming (binding on the implementer): every pin is a test function named TestRC650X4<id>_<Words>, e.g.
# TestRC650X4P2_SortKeys. Cells may be t.Run subtests. The gate requires one `--- PASS: TestRC650X4<id>_` line per id.
#
# Env: WT (worktree), BASE (X4 diff base), EV (evidence dir), MUT (mutant patch dir).
# qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which
# is production's Qdrant). The pin's tenant collection is ragflow_u7it<run>; an EXIT trap deletes leftovers of this
# run only (collections starting with ragflow_u7it<run> or chunks_ragflow_u7it<run>).
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc650x4}
BASE=${BASE:-9190d45342}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc650x4-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
TK=./internal/ingestion/task/
TK_PINS=(P2 P3 P4 P5) # unit, no tag
QD_PINS=(P1)          # integration tag, real Qdrant on qdrant-go + sqlite
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
PKG=ragflow/internal/ingestion/task
# build.sh may run further suites after the named package; the verdict reads only that package's block (<log>.blk).
pkg_block() { awk -v n="$PKG" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <ids...>: 0 only if the block ends in ok, has no FAIL line, and every id has a PASS line
  local log=$1 missing=() st=missing id; shift
  pkg_block "$log"
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$PKG([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$PKG([[:space:]]|\$)" "$blk" && st=FAIL
  [ "$CHECK_NAMES" = 1 ] && for id in "$@"; do grep -q -- "^--- PASS: TestRC650X4${id}_" "$blk" || missing+=("$id"); done
  if grep -q -- '--- FAIL: ' "$blk" || [ ${#missing[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") skip=$(grep -c -- '^--- SKIP: ' "$blk")"; return 1
  fi
}
pins_re() { local ids=() id; for id in "$@"; do ids+=("TestRC650X4${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }
tk_pins_run() { WT=$WT bash "$RUN" test -v -run "$(pins_re "${TK_PINS[@]}")" "$TK" > "$1" 2>&1; pins_check "$1" "${TK_PINS[@]}"; }

QNET=ragflow-go-lab_qdrant-go-private
QCURL_IMG=${U7IT_CURL_IMAGE:-curlimages/curl:8.10.1}
qcurl() { docker run --rm --network "$QNET" --read-only --cap-drop ALL "$QCURL_IMG" -sS -m 20 "$@"; }
QSWEEP=()
qsweep() {
  local rc=$? p c left
  set +e
  for p in "${QSWEEP[@]}"; do
    left=$(qcurl "$QEP/collections" | grep -o "\"name\":\"[A-Za-z0-9_-]*\"" | cut -d'"' -f4)
    for c in $left; do
      case "$c" in "ragflow_u7it${p}"*|"chunks_ragflow_u7it${p}"*) echo "lab qdrant: deleting leftover $c"; qcurl -X DELETE "$QEP/collections/$c" > /dev/null ;; esac
    done
  done
  exit "$rc"
}
qd_init() {
  [ "$(docker network inspect -f '{{.Internal}}' "$QNET" 2>/dev/null)" = true ] || stop qdrant-net "$QNET is not an internal network"
  local ip; ip=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$QNET\").IPAddress}}" qdrant-go 2>/dev/null)
  [[ "$ip" =~ ^(10|172|192)\.[0-9.]+$ ]] || stop qdrant-net "qdrant-go has no private address on $QNET ($ip)"
  QEP="http://$ip:6333"
  trap qsweep EXIT
}
qd_newrun() { QRUN="r$(date -u +%m%d%H%M%S)$$$RANDOM"; QRUN=${QRUN:0:24}; QSWEEP+=("$QRUN"); }
qd_pins_run() {
  GO_LAB_TEST_NETWORK=$QNET BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration -e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN" \
    WT=$WT bash "$RUN" test -v -run "$(pins_re "${QD_PINS[@]}")" "$TK" > "$1" 2>&1
  pins_check "$1" "${QD_PINS[@]}"
}

gofmt_step() {
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- '*.go'; git -C "$WT" ls-files --others --exclude-standard -- '*.go')
  if [ ${#touched[@]} -gt 0 ]; then
    bad=$(cd "$WT" && gofmt -l "${touched[@]}" 2>&1)
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
    echo "ok   step=gofmt ${#touched[@]} files"
  else
    [ "$CHECK_NAMES" = 0 ] || stop touched "no touched Go files since $BASE"
  fi
}
unit_step() {
  WT=$WT bash "$RUN" test "$TK" > "$EV/unit_task.log" 2>&1
  CHECK_NAMES=0 pins_check "$EV/unit_task.log" > /dev/null || stop "unit-task" "$(CHECK_NAMES=0 pins_check "$EV/unit_task.log"); FAIL lines: $(grep -o -- '--- FAIL: [A-Za-z0-9_/]*' "$EV/unit_task.log.blk" | sed 's/--- FAIL: //' | tr '\n' ' '); log $EV/unit_task.log"
  echo "ok   step=unit-task"
}

case "${1:-}" in
go)
  gofmt_step; go_mounts; unit_step
  why=$(tk_pins_run "$EV/tk_pins.log") || stop tk-pins "$why; log $EV/tk_pins.log"
  echo "ok   step=tk-pins ${#TK_PINS[@]}/${#TK_PINS[@]} PASS (log $EV/tk_pins.log)"
  ;;
qdrant)
  go_mounts; qd_init; qd_newrun
  why=$(qd_pins_run "$EV/qdrant.log") || stop qdrant "$why; log $EV/qdrant.log"
  echo "ok   step=qdrant ${#QD_PINS[@]}/${#QD_PINS[@]} PASS, $(grep -c -- '^--- SKIP: ' "$EV/qdrant.log.blk") SKIP (log $EV/qdrant.log)"
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT (tk-<id> or qd-<id>.patch)"
  go_mounts; bad=0; qinit=0; : > "$EV/mutants.tsv"
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; rc=0; failed=0
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    case "$id" in
      tk-*) tk_pins_run "$log" > /dev/null; rc=$? ;;
      qd-*) [ $qinit = 1 ] || { qd_init; qinit=1; }; qd_newrun; qd_pins_run "$log" > /dev/null; rc=$? ;;
      *) echo -e "$id\tINVALID (prefix is not tk- or qd-)" | tee -a "$EV/mutants.tsv"; bad=1 ;;
    esac
    git -C "$WT" checkout -q -- . && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    case "$id" in tk-*|qd-*) ;; *) continue ;; esac
    failed=$(grep -c -- '--- FAIL: ' "$log.blk" 2>/dev/null || true); failed=${failed:-0}
    if [ $rc -ne 0 ] && [ "$failed" -gt 0 ]; then v="KILLED ($failed failing: $(grep -o -- '--- FAIL: [A-Za-z0-9_/]*' "$log.blk" | sed 's/.*--- FAIL: //' | sort -u | tr '\n' ' '))"; elif [ $rc -ne 0 ]; then v="INVALID (no failing test: build error?)"; bad=1; else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived or is invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed"
  ;;
*) echo "usage: x4_gate.sh go|qdrant|mutants" >&2; exit 2 ;;
esac
