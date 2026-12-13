#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-650 X2b (rc650_x2b_cell_table.md, brief
# rc650_x2b_implementer_brief.md). Adapted from x2_gate.sh: two unit packages (internal/service/datasetartifact for
# GetWikiAlteration's fork path, internal/forkprofile for ReadCompileBindings), and a regression re-run of X2's MySQL
# pin P5 (ReadCompileBinding becomes the one-document call of ReadCompileBindings, so its query forms change on real
# MySQL). Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on
# success it prints `ok` lines only.
#
#   x2b_gate.sh go        gofmt on touched Go files; the unit tier of both packages; then the X2b unit pins with -v
#   x2b_gate.sh mysql     X2's P5 (TestRC650X2P5_) in the forkprofile integration tier on a throwaway lab MySQL
#                         database; it must print `--- PASS` (a SKIP fails)
#   x2b_gate.sh mutants   every $MUT/*.patch: apply, run the tier its prefix names, restore. Prefix da- =
#                         datasetartifact X2b pins, fp- = forkprofile X2b pins plus X2's P1/P6 unit pins
#
# Pin naming (binding on the implementer): every pin is a test function named TestRC650X2b<id>_<Words>. Cells may be
# t.Run subtests. The gate requires one `--- PASS: TestRC650X2b<id>_` line per id.
#
# Env: WT (worktree), BASE (X2b diff base), EV (evidence dir), MUT (mutant patch dir).
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc650x2b}
BASE=${BASE:-0a4a70f30c}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc650x2b-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
DA=./internal/service/datasetartifact/
FP=./internal/forkprofile/
DA_PINS=(P1 P1i P1r P2 P2m P2k P3 P4 P5a P5b P6t P6s P7 P8p P8b P8u P9 P9f)  # unit, sqlite
FP_PINS=(P10)                                                                # unit, sqlite
X2_FP_PINS=(P1 P6)                                                           # X2's unit pins, regression
MY_PINS=(P5)                                                                 # X2's MySQL pin, regression
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
pkg_name() { case "$1" in "$DA") echo ragflow/internal/service/datasetartifact ;; "$FP") echo ragflow/internal/forkprofile ;; esac; }
pkg_block() { local name; name=$(pkg_name "$2"); awk -v n="$name" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <pkg> <prefix> <ids...>
  local log=$1 pkg=$2 pre=$3 missing=() st=missing name id; shift 3
  pkg_block "$log" "$pkg"; name=$(pkg_name "$pkg")
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$name([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$name([[:space:]]|\$)" "$blk" && st=FAIL
  [ "$CHECK_NAMES" = 1 ] && for id in "$@"; do grep -q -- "^--- PASS: ${pre}${id}_" "$blk" || missing+=("$id"); done
  if grep -q -- '--- FAIL: ' "$blk" || [ ${#missing[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") skip=$(grep -c -- '^--- SKIP: ' "$blk")"; return 1
  fi
}
pins_re() { local pre=$1 ids=() id; shift; for id in "$@"; do ids+=("${pre}${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }
da_pins_run() { WT=$WT bash "$RUN" test -v -run "$(pins_re TestRC650X2b "${DA_PINS[@]}")" "$DA" > "$1" 2>&1; pins_check "$1" "$DA" TestRC650X2b "${DA_PINS[@]}"; }
fp_pins_run() { # X2b's P10 and X2's P1/P6 in one run
  local re1 re2; re1=$(pins_re TestRC650X2b "${FP_PINS[@]}"); re2=$(pins_re TestRC650X2 "${X2_FP_PINS[@]}")
  WT=$WT bash "$RUN" test -v -run "${re1%)\$}|${re2#^(}" "$FP" > "$1" 2>&1
  pins_check "$1" "$FP" TestRC650X2b "${FP_PINS[@]}" && pins_check "$1" "$FP" TestRC650X2 "${X2_FP_PINS[@]}"
}
my_pins_run() { WT=$WT bash "$RUN" mysql -v -run "$(pins_re TestRC650X2 "${MY_PINS[@]}")" "$FP" > "$1" 2>&1; pins_check "$1" "$FP" TestRC650X2 "${MY_PINS[@]}"; }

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
  CHECK_NAMES=0 pins_check "$EV/unit_$tag.log" "$p" x > /dev/null || stop "unit-$tag" "$(CHECK_NAMES=0 pins_check "$EV/unit_$tag.log" "$p" x); FAIL lines: $(grep -o -- '--- FAIL: [A-Za-z0-9_/]*' "$EV/unit_$tag.log.blk" | sed 's/--- FAIL: //' | tr '\n' ' '); log $EV/unit_$tag.log"
  echo "ok   step=unit-$tag"
}

case "${1:-}" in
go)
  gofmt_step; go_mounts
  for p in "$DA" "$FP"; do unit_step "$p"; done
  why=$(da_pins_run "$EV/da_pins.log") || stop da-pins "$why; log $EV/da_pins.log"
  echo "ok   step=da-pins ${#DA_PINS[@]}/${#DA_PINS[@]} PASS (log $EV/da_pins.log)"
  why=$(fp_pins_run "$EV/fp_pins.log") || stop fp-pins "$why; log $EV/fp_pins.log"
  echo "ok   step=fp-pins X2b ${#FP_PINS[@]}/${#FP_PINS[@]} + X2 ${#X2_FP_PINS[@]}/${#X2_FP_PINS[@]} PASS (log $EV/fp_pins.log)"
  ;;
mysql)
  go_mounts
  why=$(my_pins_run "$EV/mysql.log") || stop mysql "$why; log $EV/mysql.log"
  echo "ok   step=mysql X2 ${#MY_PINS[@]}/${#MY_PINS[@]} PASS, $(grep -c -- '^--- SKIP: ' "$EV/mysql.log.blk") SKIP (log $EV/mysql.log)"
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT (da-<id> or fp-<id>.patch)"
  go_mounts; bad=0; : > "$EV/mutants.tsv"
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; rc=0; failed=0
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    case "$id" in
      da-*) da_pins_run "$log" > /dev/null; rc=$? ;;
      fp-*) fp_pins_run "$log" > /dev/null; rc=$? ;;
      *) echo -e "$id\tINVALID (prefix is not da- or fp-)" | tee -a "$EV/mutants.tsv"; bad=1 ;;
    esac
    git -C "$WT" checkout -q -- . && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    case "$id" in da-*|fp-*) ;; *) continue ;; esac
    failed=$(grep -c -- '--- FAIL: ' "$log.blk" 2>/dev/null || true); failed=${failed:-0}
    if [ $rc -ne 0 ] && [ "$failed" -gt 0 ]; then v="KILLED ($failed failing: $(grep -o -- '--- FAIL: [A-Za-z0-9_/]*' "$log.blk" | sed 's/.*--- FAIL: //' | sort -u | tr '\n' ' '))"; elif [ $rc -ne 0 ]; then v="INVALID (no failing test: build error?)"; bad=1; else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived or is invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed"
  ;;
*) echo "usage: x2b_gate.sh go|mysql|mutants" >&2; exit 2 ;;
esac
