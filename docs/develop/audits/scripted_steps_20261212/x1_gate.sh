#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-650 X1a (rc650_fix_design_20261213.md, X1 page, as corrected by
# rc650_x1a_implementer_brief.md). Unit tier only (X1b adds the Qdrant pins). Adapted from x4_gate.sh: several
# packages. Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path;
# on success it prints `ok` lines only.
#
#   x1_gate.sh go        gofmt on touched Go files; the unit tier of every package in PKGS, one run each; then the pins
#                        -v per pin package (a unit-tier STOP lists the FAIL lines)
#   x1_gate.sh mutants   every $MUT/*.patch: apply, run the pins of the package its prefix names, restore; table
#                        KILLED / SURVIVED / INVALID. Prefix en- = internal/engine pins, tk- = internal/ingestion/task pins
#
# Pin naming (binding on the implementer): every pin is a test function named TestRC650X1<id>_<Words>; cells may be
# t.Run subtests. The gate requires one `--- PASS: TestRC650X1<id>_` line per id of the package.
#
# Env: WT (worktree), BASE (X1 diff base), EV (evidence dir), MUT (mutant patch dir).
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc650x1}
BASE=${BASE:-1d9d22631e}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc650x1-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
PKGS=(engine ingestion/task ingestion/service ingestion service/nlp service/datasetartifact)
EN_PINS=(P1 P2 P5) # internal/engine, unit
TK_PINS=(P4)       # internal/ingestion/task, unit
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the X1 worktree"

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
# build.sh may run further suites after the named package; the verdict reads only that package's block (<log>.blk).
pkg_block() { awk -v n="$2" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <pkg> <ids...>: 0 only if the block ends in ok, has no FAIL line, and every id has a PASS line
  local log=$1 pkg=$2 missing=() st=missing id; shift 2
  pkg_block "$log" "$pkg"
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=FAIL
  [ "$CHECK_NAMES" = 1 ] && for id in "$@"; do grep -q -- "^--- PASS: TestRC650X1${id}_" "$blk" || missing+=("$id"); done
  if grep -q -- '--- FAIL: ' "$blk" || [ ${#missing[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") skip=$(grep -c -- '^--- SKIP: ' "$blk")"; return 1
  fi
}
pins_re() { local ids=() id; for id in "$@"; do ids+=("TestRC650X1${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }
en_pins_run() { WT=$WT bash "$RUN" test -v -run "$(pins_re "${EN_PINS[@]}")" ./internal/engine/ > "$1" 2>&1; pins_check "$1" ragflow/internal/engine "${EN_PINS[@]}"; }
tk_pins_run() { WT=$WT bash "$RUN" test -v -run "$(pins_re "${TK_PINS[@]}")" ./internal/ingestion/task/ > "$1" 2>&1; pins_check "$1" ragflow/internal/ingestion/task "${TK_PINS[@]}"; }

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
unit_step() { # one package per run (the unit tier takes one package path)
  local p log name
  for p in "${PKGS[@]}"; do
    name=${p//\//_}; log="$EV/unit_$name.log"
    WT=$WT bash "$RUN" test "./internal/$p/" > "$log" 2>&1
    CHECK_NAMES=0 pins_check "$log" "ragflow/internal/$p" > /dev/null || stop "unit-$name" "$(CHECK_NAMES=0 pins_check "$log" "ragflow/internal/$p"); FAIL lines: $(grep -o -- '--- FAIL: [A-Za-z0-9_/]*' "$log.blk" | sed 's/--- FAIL: //' | tr '\n' ' '); log $log"
    echo "ok   step=unit-$name"
  done
}

case "${1:-}" in
go)
  gofmt_step; go_mounts; unit_step
  why=$(en_pins_run "$EV/en_pins.log") || stop en-pins "$why; log $EV/en_pins.log"
  echo "ok   step=en-pins ${#EN_PINS[@]}/${#EN_PINS[@]} PASS (log $EV/en_pins.log)"
  why=$(tk_pins_run "$EV/tk_pins.log") || stop tk-pins "$why; log $EV/tk_pins.log"
  echo "ok   step=tk-pins ${#TK_PINS[@]}/${#TK_PINS[@]} PASS (log $EV/tk_pins.log)"
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT (en-<id> or tk-<id>.patch)"
  go_mounts; bad=0; : > "$EV/mutants.tsv"
  # An interrupt after `git apply` must not leave a mutant in the tree (Terra r1 F2).
  trap 'git -C "$WT" checkout -q -- .' EXIT
  trap 'git -C "$WT" checkout -q -- .; exit 130' INT TERM
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; rc=0; failed=0
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    case "$id" in
      en-*) en_pins_run "$log" > /dev/null; rc=$? ;;
      tk-*) tk_pins_run "$log" > /dev/null; rc=$? ;;
      *) echo -e "$id\tINVALID (prefix is not en- or tk-)" | tee -a "$EV/mutants.tsv"; bad=1 ;;
    esac
    git -C "$WT" checkout -q -- . && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    case "$id" in en-*|tk-*) ;; *) continue ;; esac
    failed=$(grep -c -- '--- FAIL: ' "$log.blk" 2>/dev/null || true); failed=${failed:-0}
    if [ $rc -ne 0 ] && [ "$failed" -gt 0 ]; then v="KILLED ($failed failing: $(grep -o -- '--- FAIL: [A-Za-z0-9_/]*' "$log.blk" | sed 's/.*--- FAIL: //' | sort -u | tr '\n' ' '))"; elif [ $rc -ne 0 ]; then v="INVALID (no failing test: build error?)"; bad=1; else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived or is invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed"
  ;;
*) echo "usage: x1_gate.sh go|mutants" >&2; exit 2 ;;
esac
