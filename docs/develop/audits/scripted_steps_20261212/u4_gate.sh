#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-649 U4 (rc649_fix_design_20261211.md §2.4, the fence on
# commitWikiContributions). Go only. Adapted from u3cf1_gate.sh: the web, bundle and fmt steps are dropped, a MySQL
# tier is added, and mutants are routed by prefix. Each subcommand stops at its first failed step and prints
# `STOP step=<name>: <reason>` plus the log path; on success it prints `ok` lines only. The implementer reads the
# summary and opens a log only after a STOP.
#
#   u4_gate.sh go        gofmt on touched Go files, the knowledge_compile unit tier, then the fake-tier pins with -v
#   u4_gate.sh mysql     the knowledge_compile integration tier on a throwaway lab MySQL database, with -v; every
#                        MySQL pin must print `--- PASS` (a SKIP fails the step)
#   u4_gate.sh mutants   every $MUT/*.patch: apply, run the tier its prefix names, restore; table KILLED / SURVIVED /
#                        INVALID. Prefix go- = fake-tier pins, my- = MySQL pins, gm- = both tiers
#
# Env: WT (worktree), BASE (U4 diff base), EV (evidence dir), MUT (mutant patch dir).
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc649}
BASE=${BASE:-0ae737558e}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc649u4-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
PKG=./internal/ingestion/knowledge_compile/
GO_PINS=( # fake tier (unit, no tag)
  TestRC649K1CommitAfterTakeoverIsFenced
  TestRC649K2DeleteOnlyCommitAfterTakeoverIsFenced
  TestRC649K3CommitsWithoutTakeover
  TestRC649K4TerminalMidBatchFencesCommit
)
MY_PINS=( # integration tier, real mysqlScheduler
  TestRC649K4TerminalMidBatchFencesCommitOnMySQL
  TestRC649K5aTakeoverBeforeCommitOnMySQL
  TestRC649K5bClaimWaitsForCommitOnMySQL
  TestRC649K5cClaimWaitsForCompletionCommitOnMySQL # added after the Astra r1 review (gap at the :1294 commit)
  TestRC649T4ConcurrentTryClaimCountsOnceOnMySQL
  TestRC649T10FailedDatasetDoesNotStarveOnMySQL
)
mkdir -p "$EV" "$MUT"
# CHECK_NAMES=0 skips the anchored-name presence check. Lead dry runs of the gate only; never in a gate run.
CHECK_NAMES=${CHECK_NAMES:-1}
stop() { echo "STOP step=$1: $2"; exit 1; }

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
# The runner (build.sh) runs the deepdoc native suites as separate `go test` calls after the named package; under
# the integration tag they fail in the throwaway runner for reasons unrelated to this unit (lead dry run on the
# base, 13 FAIL lines, all in internal/deepdoc/native). So the verdict reads only the knowledge_compile block: the
# log up to that package's own `ok` or `FAIL` line, written to <log>.kc. The runner's exit status is not used.
kc_block() { awk '{print} /^(ok|FAIL)[[:space:]]+ragflow\/internal\/ingestion\/knowledge_compile([[:space:]]|$)/{exit}' "$1" > "$1.kc"; }
# pins_check <log> <names...>: 0 only if the kc block ends in `ok`, has no FAIL line, and every name has a PASS line
pins_check() {
  local log=$1 missing=(); shift
  kc_block "$log"
  local kc="$log.kc" pkg="missing"
  grep -qE '^ok[[:space:]]+ragflow/internal/ingestion/knowledge_compile([[:space:]]|$)' "$kc" && pkg=ok
  grep -qE '^FAIL[[:space:]]+ragflow/internal/ingestion/knowledge_compile([[:space:]]|$)' "$kc" && pkg=FAIL
  [ "$CHECK_NAMES" = 1 ] && for n in "$@"; do grep -q -- "^--- PASS: $n " "$kc" || missing+=("$n"); done
  if grep -q -- '--- FAIL: ' "$kc" || [ ${#missing[@]} -gt 0 ] || [ "$pkg" != ok ]; then
    echo "package=$pkg missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$kc") skip=$(grep -c -- '^--- SKIP: ' "$kc")"; return 1
  fi
}
go_pins_run() { # $1 = log
  local re; re="^($(IFS='|'; echo "${GO_PINS[*]}"))\$"
  WT=$WT bash "$RUN" test -v -run "$re" "$PKG" > "$1" 2>&1
  pins_check "$1" "${GO_PINS[@]}"
}
my_run() { # $1 = log, $2 = -run regex or empty for the whole tier
  local args=(-v); [ -n "${2:-}" ] && args+=(-run "$2")
  WT=$WT bash "$RUN" mysql "${args[@]}" "$PKG" > "$1" 2>&1
}
my_pins_run() { # $1 = log; only the MySQL pins
  local re; re="^($(IFS='|'; echo "${MY_PINS[*]}"))\$"
  my_run "$1" "$re"
  pins_check "$1" "${MY_PINS[@]}"
}

case "${1:-}" in
go)
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- '*.go'; git -C "$WT" ls-files --others --exclude-standard -- '*.go')
  if [ ${#touched[@]} -gt 0 ]; then
    bad=$(cd "$WT" && gofmt -l "${touched[@]}" 2>&1)
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
    echo "ok   step=gofmt ${#touched[@]} files"
  else
    [ "$CHECK_NAMES" = 0 ] || stop touched "no touched Go files since $BASE"
  fi
  go_mounts
  WT=$WT bash "$RUN" test "$PKG" > "$EV/go_unit.log" 2>&1
  CHECK_NAMES=0 pins_check "$EV/go_unit.log" > /dev/null || stop go-unit "$(CHECK_NAMES=0 pins_check "$EV/go_unit.log"); log $EV/go_unit.log"
  echo "ok   step=go-unit (knowledge_compile ok)"
  why=$(go_pins_run "$EV/go_pins.log") || stop go-pins "$why; log $EV/go_pins.log"
  echo "ok   step=go-pins ${#GO_PINS[@]}/${#GO_PINS[@]} PASS (log $EV/go_pins.log)"
  ;;
mysql)
  go_mounts
  my_run "$EV/mysql.log" ""
  why=$(pins_check "$EV/mysql.log" "${MY_PINS[@]}") || stop mysql "$why; log $EV/mysql.log"
  echo "ok   step=mysql knowledge_compile ok, ${#MY_PINS[@]}/${#MY_PINS[@]} MySQL pins PASS, $(grep -c -- '^--- PASS: ' "$EV/mysql.log.kc") PASS, $(grep -c -- '^--- SKIP: ' "$EV/mysql.log.kc") SKIP (log $EV/mysql.log)"
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT (go-<id>, my-<id> or gm-<id>.patch)"
  go_mounts; bad=0; : > "$EV/mutants.tsv"
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; rc=0; failed=0
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    case "$id" in
      go-*) go_pins_run "$log" > /dev/null; rc=$?; failed=$(grep -c -- '--- FAIL: ' "$log.kc") ;;
      my-*) my_pins_run "$log" > /dev/null; rc=$?; failed=$(grep -c -- '--- FAIL: ' "$log.kc") ;;
      gm-*) go_pins_run "$log.go" > /dev/null; r1=$?; my_pins_run "$log.my" > /dev/null; r2=$?
            cat "$log.go.kc" "$log.my.kc" > "$log"; rc=$((r1 | r2)); failed=$(grep -c -- '--- FAIL: ' "$log") ;;
      *) echo -e "$id\tINVALID (prefix is not go-, my- or gm-)" | tee -a "$EV/mutants.tsv"; bad=1 ;;
    esac
    git -C "$WT" checkout -q -- . && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    case "$id" in go-*|my-*|gm-*) ;; *) continue ;; esac
    if [ $rc -ne 0 ] && [ "$failed" -gt 0 ]; then v="KILLED ($failed failing)"; elif [ $rc -ne 0 ]; then v="INVALID (no failing test: build error?)"; bad=1; else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived or is invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed"
  ;;
*) echo "usage: u4_gate.sh go|mysql|mutants" >&2; exit 2 ;;
esac
