#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-649 U5 / RC-653 (rc649_fix_design_20261211.md §2.5 r3 as
# amended by rc649_u5_delta_20261213.md). Adapted from u4b_gate.sh: two unit packages (knowledge_compile for the
# consumer pins, service/document for the revert pins) plus the knowledge_compile Qdrant tier for S8. Each
# subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success it
# prints `ok` lines only.
#
#   u5_gate.sh ds        gofmt on touched Go files; the service/document unit tier; then the ds pins with -v
#   u5_gate.sh go        gofmt on touched Go files; the unit tier of both packages; then the kc and ds pins with -v
#                        (a unit-tier STOP lists the FAIL lines: on base the RED pins fail there, not at *-pins)
#   u5_gate.sh qdrant    the knowledge_compile integration tier, -run limited to the S8 pin, on qdrant-go; it must
#                        print `--- PASS` (a SKIP fails)
#   u5_gate.sh mutants   every $MUT/*.patch: apply, run the tier its prefix names, restore; table KILLED / SURVIVED /
#                        INVALID. Prefix kc- = consumer unit pins, ds- = docsvc unit pins, qd- = S8 Qdrant pin
#
# Pin naming (binding on the implementer): every pin is a test function named TestRC653S<id>_<Words>, e.g.
# TestRC653S1_EnabledWinnerReadsDisabled, TestRC653S10c_EngineFailsAfterCommit. Cells may be t.Run subtests. The
# gate requires one `--- PASS: TestRC653S<id>_` line per id below.
#
# Env: WT (worktree), BASE (U5 diff base), EV (evidence dir), MUT (mutant patch dir).
# qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which
# is production's Qdrant). Collections are chunks_ragflow_u7it<run>_*; an EXIT trap deletes leftovers of this run only.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc649}
BASE=${BASE:-75a9a9654e}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc649u5-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
KC=./internal/ingestion/knowledge_compile/
DS=./internal/service/document/
KC_PINS=(S1 S2 S3 S4 S5 S6 S7 S9 S10b S12 S13 S14) # consumer + fake + sqlite document table (unit, no tag)
DS_PINS=(S10 S10c S10d S10e S10f S10g)             # docsvc unit, engine double, sqlite scheduler
QD_PINS=(S8)                                      # integration tag, real Qdrant on qdrant-go + sqlite
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
pkg_name() { case "$1" in "$KC") echo ragflow/internal/ingestion/knowledge_compile ;; "$DS") echo ragflow/internal/service/document ;; esac; }
# build.sh may run further suites after the named package; the verdict reads only that package's block (<log>.blk).
pkg_block() { local name; name=$(pkg_name "$2"); awk -v n="$name" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <pkg> <ids...>: 0 only if the block ends in ok, has no FAIL line, and every id has a PASS line
  local log=$1 pkg=$2 missing=() st=missing name id; shift 2
  pkg_block "$log" "$pkg"; name=$(pkg_name "$pkg")
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$name([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$name([[:space:]]|\$)" "$blk" && st=FAIL
  [ "$CHECK_NAMES" = 1 ] && for id in "$@"; do grep -q -- "^--- PASS: TestRC653${id}_" "$blk" || missing+=("$id"); done
  if grep -q -- '--- FAIL: ' "$blk" || [ ${#missing[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") skip=$(grep -c -- '^--- SKIP: ' "$blk")"; return 1
  fi
}
pins_re() { local ids=() id; for id in "$@"; do ids+=("TestRC653${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }
kc_pins_run() { WT=$WT bash "$RUN" test -v -run "$(pins_re "${KC_PINS[@]}")" "$KC" > "$1" 2>&1; pins_check "$1" "$KC" "${KC_PINS[@]}"; }
ds_pins_run() { WT=$WT bash "$RUN" test -v -run "$(pins_re "${DS_PINS[@]}")" "$DS" > "$1" 2>&1; pins_check "$1" "$DS" "${DS_PINS[@]}"; }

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
qd_newrun() { QRUN="r$(date -u +%m%d%H%M%S)$$$RANDOM"; QRUN=${QRUN:0:24}; QSWEEP+=("chunks_ragflow_u7it${QRUN}_"); }
qd_pins_run() {
  GO_LAB_TEST_NETWORK=$QNET BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration -e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN" \
    WT=$WT bash "$RUN" test -v -run "$(pins_re "${QD_PINS[@]}")" "$KC" > "$1" 2>&1
  pins_check "$1" "$KC" "${QD_PINS[@]}"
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
unit_step() { # <pkg>
  local p=$1 tag; tag=$(basename "$p"); WT=$WT bash "$RUN" test "$p" > "$EV/unit_$tag.log" 2>&1
  CHECK_NAMES=0 pins_check "$EV/unit_$tag.log" "$p" > /dev/null || stop "unit-$tag" "$(CHECK_NAMES=0 pins_check "$EV/unit_$tag.log" "$p"); FAIL lines: $(grep -o -- '--- FAIL: [A-Za-z0-9_/]*' "$EV/unit_$tag.log.blk" | sed 's/--- FAIL: //' | tr '\n' ' '); log $EV/unit_$tag.log"
  echo "ok   step=unit-$tag"
}

case "${1:-}" in
ds)
  gofmt_step; go_mounts; unit_step "$DS"
  why=$(ds_pins_run "$EV/ds_pins.log") || stop ds-pins "$why; log $EV/ds_pins.log"
  echo "ok   step=ds-pins ${#DS_PINS[@]}/${#DS_PINS[@]} PASS (log $EV/ds_pins.log)"
  ;;
go)
  gofmt_step; go_mounts
  for p in "$KC" "$DS"; do
    unit_step "$p"
  done
  why=$(kc_pins_run "$EV/kc_pins.log") || stop kc-pins "$why; log $EV/kc_pins.log"
  echo "ok   step=kc-pins ${#KC_PINS[@]}/${#KC_PINS[@]} PASS (log $EV/kc_pins.log)"
  why=$(ds_pins_run "$EV/ds_pins.log") || stop ds-pins "$why; log $EV/ds_pins.log"
  echo "ok   step=ds-pins ${#DS_PINS[@]}/${#DS_PINS[@]} PASS (log $EV/ds_pins.log)"
  ;;
qdrant)
  go_mounts; qd_init; qd_newrun
  why=$(qd_pins_run "$EV/qdrant.log") || stop qdrant "$why; log $EV/qdrant.log"
  echo "ok   step=qdrant ${#QD_PINS[@]}/${#QD_PINS[@]} PASS, $(grep -c -- '^--- SKIP: ' "$EV/qdrant.log.blk") SKIP (log $EV/qdrant.log)"
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT (kc-<id>, ds-<id> or qd-<id>.patch)"
  go_mounts; bad=0; qinit=0; : > "$EV/mutants.tsv"
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; rc=0; failed=0
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    case "$id" in
      kc-*) kc_pins_run "$log" > /dev/null; rc=$? ;;
      ds-*) ds_pins_run "$log" > /dev/null; rc=$? ;;
      qd-*) [ $qinit = 1 ] || { qd_init; qinit=1; }; qd_newrun; qd_pins_run "$log" > /dev/null; rc=$? ;;
      *) echo -e "$id\tINVALID (prefix is not kc-, ds- or qd-)" | tee -a "$EV/mutants.tsv"; bad=1 ;;
    esac
    git -C "$WT" checkout -q -- . && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    case "$id" in kc-*|ds-*|qd-*) ;; *) continue ;; esac
    failed=$(grep -c -- '--- FAIL: ' "$log.blk" 2>/dev/null || true); failed=${failed:-0}
    if [ $rc -ne 0 ] && [ "$failed" -gt 0 ]; then v="KILLED ($failed failing: $(grep -o -- '--- FAIL: [A-Za-z0-9_/]*' "$log.blk" | sed 's/.*--- FAIL: //' | sort -u | tr '\n' ' '))"; elif [ $rc -ne 0 ]; then v="INVALID (no failing test: build error?)"; bad=1; else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived or is invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed"
  ;;
*) echo "usage: u5_gate.sh ds|go|qdrant|mutants" >&2; exit 2 ;;
esac
