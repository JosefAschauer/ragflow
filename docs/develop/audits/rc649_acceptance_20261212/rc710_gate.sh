#!/usr/bin/env bash
# Scripted-steps: the fixed command list of the RC-710 fix unit (rc710_fix_design.md D1/D2 with the r1, r2 and E folds;
# verification list from rc710_churn_enumeration.md). Adapted from scripted_steps_20261212/u5_gate.sh. Each subcommand
# stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success `ok` lines only.
#
#   rc710_gate.sh go       gofmt on touched Go files; the knowledge_compile unit tier in full; then the pins with -v
#   rc710_gate.sh qdrant   knowledge_compile integration tier on qdrant-go, -run limited to the S8 and RC-672 B cells;
#                          every named test must print `--- PASS` (a SKIP fails)
#   rc710_gate.sh mysql    P0a-c (knowledge_compile) and F1c (service/document) on the mysql runner plus qdrant-go, one
#                          package per call, each with a fresh run id; every named test must print `--- PASS`
#   rc710_gate.sh mutants  every $MUT/kc-*.patch: apply, run the unit pins, restore; table KILLED / SURVIVED / INVALID
#
# Pin naming (binding on the implementer): every pin is a test function named TestRC710P<id>_<Words>, e.g.
# TestRC710P5_CompletionAtStatusZeroIsDisabled. Cells may be t.Run subtests. The gate requires one
# `--- PASS: TestRC710P<id>_` line per id below.
#
# Env: WT (worktree), BASE (diff base), EV (evidence dir), MUT (mutant patch dir).
# qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which is
# production's Qdrant). Collections are chunks_ragflow_u7it<run>_*; an EXIT trap deletes leftovers of this run only.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc710}
BASE=${BASE:-4922fafa18}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc710-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
KC=./internal/ingestion/knowledge_compile/
DS=./internal/service/document/
KC_NAME=ragflow/internal/ingestion/knowledge_compile
DS_NAME=ragflow/internal/service/document
PINS=(P1 P2 P3 P4 P5 P6 P7 P8 P9 P10 P11 P12 P13)
QD_TESTS=('TestRC653S8_StatusEventsReconcileOnQdrant' 'TestRC672B[0-9]+[A-Za-z0-9_]*')
P0_TESTS=(TestRC649P0aStaleInflightRetriedFirstInOrder TestRC649P0bReplayedDeleteKeepsFreshRows TestRC649P0cRetriedDeleteCompletesAndKeepsFreshRows)
F1C_TESTS=(TestRC649F1cDocumentDeleteFenceOnTheRealConsumer)
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
# build.sh may run further suites after the named package; the verdict reads only that package's block (<log>.blk).
pkg_block() { awk -v n="$2" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
block_ok() { # <log> <pkgname>: 0 only if the block ends in ok and has no --- FAIL line
  pkg_block "$1" "$2"
  grep -qE "^ok[[:space:]]+$2([[:space:]]|\$)" "$1.blk" && ! grep -q -- '--- FAIL: ' "$1.blk"
}
summary() { echo "fail=$(grep -c -- '--- FAIL: ' "$1.blk") skip=$(grep -c -- '^--- SKIP: ' "$1.blk") FAIL lines: $(grep -o -- '--- FAIL: [A-Za-z0-9_/]*' "$1.blk" | sed 's/--- FAIL: //' | tr '\n' ' ')"; }
pins_run() { # <log>: the unit pins with -v; every id needs a top-level PASS line
  local ids=() id missing=()
  for id in "${PINS[@]}"; do ids+=("TestRC710${id}_[A-Za-z0-9_]*"); done
  WT=$WT bash "$RUN" test -v -run "^($(IFS='|'; echo "${ids[*]}"))\$" "$KC" > "$1" 2>&1
  block_ok "$1" "$KC_NAME"; local st=$?
  for id in "${PINS[@]}"; do grep -q -- "^--- PASS: TestRC710${id}_" "$1.blk" || missing+=("$id"); done
  [ $st -eq 0 ] && [ ${#missing[@]} -eq 0 ] || { echo "missing=${missing[*]:-none} $(summary "$1")"; return 1; }
}
named_pass() { # <log> <test names or patterns...>: every pattern needs at least one top-level PASS line and no SKIP
  local log=$1 p bad=(); shift
  for p in "$@"; do grep -qE -- "^--- PASS: ${p}( |\$)" "$log.blk" || bad+=("$p"); done
  grep -q -- '^--- SKIP: ' "$log.blk" && bad+=("SKIP-present")
  [ ${#bad[@]} -eq 0 ] || { echo "no PASS for: ${bad[*]} $(summary "$log")"; return 1; }
}

QNET=ragflow-go-lab_qdrant-go-private
QCURL_IMG=${U7IT_CURL_IMAGE:-curlimages/curl:8.10.1}
qcurl() { docker run --rm --network "$QNET" --read-only --cap-drop ALL "$QCURL_IMG" -sS -m 20 "$@"; }
QSWEEP=()
qsweep() {
  local rc=$? p c left
  set +e
  for p in "${QSWEEP[@]}"; do
    left=$(qcurl "$QEP/collections" | grep -o "\"name\":\"${p}[A-Za-z0-9_-]*\"" | cut -d'"' -f4)
    for c in $left; do [[ "$c" == "$p"* ]] && { echo "lab qdrant: deleting leftover $c"; qcurl -X DELETE "$QEP/collections/$c" > /dev/null; }; done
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
# <len> (default 24, min 8): F1c needs <= 21, because its user_tenant id is "user-1_u7it<run>" in a 32-char column
# (document_test.go:772 ensureTestTenantOwner).
qd_newrun() { local n=${1:-24}; QRUN="r$(date -u +%H%M%S)$RANDOM$$$RANDOM"; QRUN=${QRUN:0:$n}; QSWEEP+=("chunks_ragflow_u7it${QRUN}_"); }
anchored() { echo "^($(IFS='|'; echo "$*"))\$"; }

gofmt_step() {
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- '*.go'; git -C "$WT" ls-files --others --exclude-standard -- '*.go')
  [ ${#touched[@]} -gt 0 ] || stop touched "no touched Go files since $BASE"
  local f existing=()
  for f in "${touched[@]}"; do [ -e "$WT/$f" ] && existing+=("$f"); done
  if [ ${#existing[@]} -gt 0 ]; then
    bad=$(cd "$WT" && gofmt -l "${existing[@]}" 2>&1)
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  fi
  echo "ok   step=gofmt ${#existing[@]} files"
}

case "${1:-}" in
go)
  gofmt_step; go_mounts
  WT=$WT bash "$RUN" test "$KC" > "$EV/unit_kc.log" 2>&1
  block_ok "$EV/unit_kc.log" "$KC_NAME" || stop unit-kc "$(summary "$EV/unit_kc.log"); log $EV/unit_kc.log"
  echo "ok   step=unit-kc"
  why=$(pins_run "$EV/pins.log") || stop pins "$why; log $EV/pins.log"
  echo "ok   step=pins ${#PINS[@]}/${#PINS[@]} PASS (log $EV/pins.log)"
  ;;
qdrant)
  go_mounts; qd_init; qd_newrun
  GO_LAB_TEST_NETWORK=$QNET BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration -e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN" \
    WT=$WT bash "$RUN" test -v -run "$(anchored "${QD_TESTS[@]}")" "$KC" > "$EV/qdrant.log" 2>&1
  block_ok "$EV/qdrant.log" "$KC_NAME" || stop qdrant "$(summary "$EV/qdrant.log"); log $EV/qdrant.log"
  why=$(named_pass "$EV/qdrant.log" TestRC653S8_StatusEventsReconcileOnQdrant TestRC672B4UnchangedWikiPageKept TestRC672B5WikiOnlyTemplateRetractsStructure) || stop qdrant "$why; log $EV/qdrant.log"
  echo "ok   step=qdrant $(grep -c -- '^--- PASS: ' "$EV/qdrant.log.blk") PASS (log $EV/qdrant.log)"
  ;;
mysql)
  go_mounts; qd_init
  qd_newrun
  BUILDER_EXTRA="-e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN" \
    WT=$WT bash "$RUN" mysql -v -run "$(anchored "${P0_TESTS[@]}")" "$KC" > "$EV/mysql_p0.log" 2>&1
  block_ok "$EV/mysql_p0.log" "$KC_NAME" || stop mysql-p0 "$(summary "$EV/mysql_p0.log"); log $EV/mysql_p0.log"
  why=$(named_pass "$EV/mysql_p0.log" "${P0_TESTS[@]}") || stop mysql-p0 "$why; log $EV/mysql_p0.log"
  echo "ok   step=mysql-p0 ${#P0_TESTS[@]}/${#P0_TESTS[@]} PASS (log $EV/mysql_p0.log)"
  qd_newrun 12
  BUILDER_EXTRA="-e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN" \
    WT=$WT bash "$RUN" mysql -v -run "$(anchored "${F1C_TESTS[@]}")" "$DS" > "$EV/mysql_f1c.log" 2>&1
  block_ok "$EV/mysql_f1c.log" "$DS_NAME" || stop mysql-f1c "$(summary "$EV/mysql_f1c.log"); log $EV/mysql_f1c.log"
  why=$(named_pass "$EV/mysql_f1c.log" "${F1C_TESTS[@]}") || stop mysql-f1c "$why; log $EV/mysql_f1c.log"
  echo "ok   step=mysql-f1c 1/1 PASS (log $EV/mysql_f1c.log)"
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT (kc-M<n>.patch)"
  go_mounts; bad=0; : > "$EV/mutants.tsv"
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; rc=0
    case "$id" in kc-*) ;; *) echo -e "$id\tINVALID (prefix is not kc-)" | tee -a "$EV/mutants.tsv"; bad=1; continue ;; esac
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    pins_run "$log" > /dev/null; rc=$?
    git -C "$WT" checkout -q -- . && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    failed=$(grep -c -- '--- FAIL: ' "$log.blk" 2>/dev/null || true); failed=${failed:-0}
    if [ $rc -ne 0 ] && [ "$failed" -gt 0 ]; then v="KILLED ($failed failing: $(grep -o -- '--- FAIL: [A-Za-z0-9_/]*' "$log.blk" | sed 's/.*--- FAIL: //' | sort -u | tr '\n' ' '))"; elif [ $rc -ne 0 ]; then v="INVALID (no failing test: build error?)"; bad=1; else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived or is invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed"
  ;;
*) echo "usage: rc710_gate.sh go|qdrant|mysql|mutants" >&2; exit 2 ;;
esac
