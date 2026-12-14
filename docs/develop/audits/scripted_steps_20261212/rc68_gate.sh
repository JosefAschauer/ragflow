#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-68 R1 + RC-745 (design audits/rc68_sync_20261214/DESIGN.md).
# Adapted from rc736_gate.sh (whole-package runs, cells, mutant verdicts by cell); no Qdrant.
# Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success
# it prints `ok` lines.
#
#   rc68_gate.sh go             scope (file allowlist), integration build tag, gofmt
#   rc68_gate.sh unit [key]     WHOLE package, unit tier. Keys: cu internal/syncer/connector, su internal/syncer
#   rc68_gate.sh it             WHOLE package internal/service/document, tag integration, through the mysql runner
#   rc68_gate.sh mutants [key]  every $MUT/<key>-<name>.patch (of that key when given): apply, run the listed cells in
#                               its key's tier, restore; KILLED only when every listed cell fails by name
#
# A cell is the part of a test name between `TestRC68` and the first `_` after it (W5r for TestRC68W5r_Real404).
# Every cell of a run key must PASS by name; a SKIP of a TestRC68 test fails. A cited test must show
# `--- PASS: <name> (` and no SKIP, also when CHECK_NAMES=0.
#
# Env: WT, BASE, EV, MUT, CHECK_NAMES (0 = skip RC68 cells; the base dry run).
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc68r1}
BASE=${BASE:-a1b0d83c5c}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc68-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the RC-68 worktree"

# Files RC-68 R1 may touch (glob patterns, matched with bash `case`). Everything else, including
# internal/syncer/stub.go (enterprise stub), internal/storage/, internal/service/document/sync_document.go and
# internal/syncer/connector/fingerprint.go, must stay unchanged: a needed change there is a design change.
ALLOW=(
  internal/syncer/connector/interface.go internal/syncer/connector/webdav.go internal/syncer/connector/gmail.go
  internal/syncer/connector/mock/mock.go internal/syncer/sync_runner.go internal/syncer/README.md
  internal/syncer/connector/webdav_test.go
  'internal/syncer/connector/rc68_*_test.go' 'internal/syncer/rc68_*_test.go'
  'internal/service/document/rc68_*_integration_test.go'
)
declare -A PKGDIR=([cu]=internal/syncer/connector [su]=internal/syncer [di]=internal/service/document)
# Cells per key, from the design's pin table plus the lead's brief additions (W5r, FP).
declare -A CELLS=(
  [cu]="W1 W2 W3 W4 W5 W5r W6 W7 W8 W9 W10 W12 FP G1 G2 G3 G4 G5 G6 G7 G8 G9"
  [su]="R1 R2 R3"
  [di]="IT1 IT2 IT3 IT4")
# Existing tests that must still PASS by name (rewritten or kept; W11 is TestWebDAVConnectorOpenSyncResumeRejectsMissingCheckpoint).
declare -A CITED=(
  [cu]="TestWebDAVConnectorValidate TestWebDAVConnectorValidateConnectorSetting TestWebDAVConnectorOpenSyncFull
        TestWebDAVConnectorOpenSyncIncremental TestWebDAVConnectorMountedUnderNonRootPath
        TestWebDAVConnectorOpenSyncIncludesSizedFileWithoutLastModified TestWebDAVConnectorOpenSyncResumesAfterCheckpoint
        TestWebDAVConnectorOpenSyncResumeRejectsMissingCheckpoint TestWebDAVConnectorOpenPrune
        TestWebDAVConnectorFiltersAndImages TestWebDAVConnectorOpenSyncRejectsExternalHref TestGoogleDriveRateLimitRetries"
  [su]="TestFingerprintSkipsUnchangedDocument TestTransientFetchFailureSavesCompletedBatchCheckpoint"
  [di]="")
# One mutant per clause: <key>-<name> -> the cells that must fail.
declare -A MUT_CELLS=(
  [cu-eager-download]="W1" [cu-no-size-gt0]="W2" [cu-no-min-cap]="W2" [cu-min-as-max]="W3"
  [cu-prune-uses-sync-filter]="W4" [cu-404-not-wrapped]="W5 W5r" [cu-any-error-gone]="W6"
  [cu-empty-body-accepted]="W7" [cu-oversize-gone]="W8" [cu-anchor-over-fetched]="W10"
  [cu-no-body-size-check]="W12" [cu-fingerprint-changed]="FP"
  [cu-empty-case-body]="G1 G2 G4 G5 G6 G7 G8" [cu-any-403-rate-limited]="G3 G9"
  [su-sentinel-not-mapped]="R1 R3" [su-plain-error-skipped]="R2" [su-eq-not-errors-is]="R3"
  [di-hash-skip-bypassed]="IT1" [di-content-hash-changed]="IT1" [di-task-nil-branch-removed]="IT2"
  [di-autoparse-ignored]="IT3" [di-rename-removed]="IT4"
  # Neon r2 fold (2026-12-14): the gone-skip server log, 410 stays a plain error, other errors propagate unchanged.
  [su-gone-warn-removed]="R1" [cu-410-gone]="W6" [cu-fetch-error-replaced]="W6 W8")

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
pkg_block() { awk -v n="$2" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <key>
  local log=$1 key=$2 pkg="ragflow/${PKGDIR[$2]}" missing=() skipped=() st=missing id
  pkg_block "$log" "$pkg"
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=FAIL
  local fails; fails=$(grep -c -- '--- FAIL: ' "$blk")
  if [ "$CHECK_NAMES" = 1 ]; then
    for id in ${CELLS[$key]}; do grep -q -- "^--- PASS: TestRC68${id}_" "$blk" || missing+=("$id"); done
  fi
  for id in ${CITED[$key]}; do
    grep -q -- "^--- PASS: ${id} (" "$blk" || missing+=("$id")
    grep -q -- "^--- SKIP: ${id} (" "$blk" && skipped+=("$id")
  done
  if [ "$fails" != 0 ] || grep -q -- '--- SKIP: TestRC68' "$blk" || [ ${#missing[@]} -gt 0 ] || [ ${#skipped[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} cited_skip=${skipped[*]:-none} fail=$fails rc68skip=$(grep -c -- '--- SKIP: TestRC68' "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
  fi
}
cells_re() { local ids=() id; for id in $1; do ids+=("TestRC68${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }
unit_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  WT=$WT bash "$RUN" test -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
}
it_run() { # <log> [-run regex]
  local log=$1; shift
  WT=$WT bash "$RUN" mysql -v "$@" "./${PKGDIR[di]}/" > "$log" 2>&1
  local rc=$?; echo "RUNNER-EXIT=$rc" >> "$log"; return $rc
}
# A runner exit other than 0 or 1 (1 = a test failed, judged by pins_check) is an environment failure.
runner_ok() { local rc; rc=$(grep -o 'RUNNER-EXIT=[0-9]*' "$1" | tail -1 | cut -d= -f2); [ "${rc:-0}" -le 1 ]; }
allowed() { local a; for a in "${ALLOW[@]}"; do case "$1" in $a) return 0 ;; esac; done; return 1; }

case "${1:-}" in
go)
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- . ':!docs'; git -C "$WT" ls-files --others --exclude-standard -- . ':!docs' ':!.codegraph' ':!.serena')
  if [ ${#touched[@]} -eq 0 ]; then
    [ "$CHECK_NAMES" = 0 ] || stop touched "no touched files since $BASE"
    echo "ok   step=touched none (dry run)"; exit 0
  fi
  gofiles=()
  for f in "${touched[@]}"; do
    allowed "$f" || stop scope "$f is outside the RC-68 allowlist; a needed change elsewhere is a design change: report it"
    case "$f" in *_integration_test.go) [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration" ;; esac
    [[ "$f" == *.go ]] && gofiles+=("$f")
  done
  if [ ${#gofiles[@]} -gt 0 ]; then
    present=(); for f in "${gofiles[@]}"; do [ -e "$WT/$f" ] && present+=("$f"); done
    bad=$( [ ${#present[@]} -eq 0 ] || (cd "$WT" && gofmt -l "${present[@]}" 2>&1))
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  fi
  echo "ok   step=scope+gofmt ${#touched[@]} files"
  ;;
unit)
  go_mounts
  keys=(cu su); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    case "$k" in cu|su) ;; *) stop unit "unknown unit key $k" ;; esac
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, cells PASS: ${CELLS[$k]}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), cited PASS: $(echo ${CITED[$k]} | wc -w) (log $EV/unit_$k.log)"
  done
  ;;
it)
  go_mounts
  it_run "$EV/it_di.log"
  runner_ok "$EV/it_di.log" || stop it-runner "runner exit $(grep -o 'RUNNER-EXIT=[0-9]*' "$EV/it_di.log" | tail -1); log $EV/it_di.log"
  why=$(pins_check "$EV/it_di.log" di) || stop it-di "$why; log $EV/it_di.log"
  echo "ok   step=it-di whole package ok (tag integration, mysql runner), cells PASS: ${CELLS[di]}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), $(grep -c -- '^--- SKIP: ' "$EV/it_di.log.blk") SKIP (log $EV/it_di.log)"
  ;;
mutants)
  only=${2:-}
  case "$only" in ''|cu|su|di) ;; *) stop mutants "unknown key $only (cu|su|di)" ;; esac
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  sel=(); for id in "${!MUT_CELLS[@]}"; do [ -z "$only" ] || [[ "$id" == "$only-"* ]] && sel+=("$id"); done
  for id in "${sel[@]}"; do [ -f "$MUT/$id.patch" ] || stop mutants "missing patch $MUT/$id.patch"; done
  shopt -s nullglob
  for p in "$MUT"/*.patch; do id=$(basename "$p" .patch); [ -n "${MUT_CELLS[$id]:-}" ] || stop mutants "$p is not in MUT_CELLS"; done
  go_mounts; bad=0; tsv="$EV/mutants${only:+_$only}.tsv"; : > "$tsv"
  # Control: every cell a selected mutant names must PASS on the clean HEAD in its tier first.
  declare -A CTRL=()
  for id in "${sel[@]}"; do k=${id%%-*}; CTRL[$k]="${CTRL[$k]:-} ${MUT_CELLS[$id]}"; done
  for k in "${!CTRL[@]}"; do
    cells=$(echo ${CTRL[$k]} | tr ' ' '\n' | sort -u | tr '\n' ' '); log="$EV/control_$k.log"; re=$(cells_re "$cells")
    if [ "$k" = di ]; then it_run "$log" -run "$re"; else unit_run "$log" "$k" -run "$re"; fi
    pkg_block "$log" "ragflow/${PKGDIR[$k]}"
    for c in $cells; do grep -q -- "^--- PASS: TestRC68${c}_" "$log.blk" || stop mutants-control "cell $c does not PASS on HEAD in tier $k; log $log"; done
    grep -q -- '--- FAIL: ' "$log.blk" && stop mutants-control "a FAIL on HEAD in tier $k; log $log"
    echo "ok   step=mutants-control $k: $cells"
  done
  for id in $(printf '%s\n' "${sel[@]}" | sort); do
    p="$MUT/$id.patch"; log="$EV/mutant_$id.log"; key=${id%%-*}
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$tsv"; bad=1; continue; }
    trap 'git -C "$WT" checkout -q -- .; exit 130' INT TERM
    re=$(cells_re "${MUT_CELLS[$id]}")
    if [ "$key" = di ]; then it_run "$log" -run "$re"; else unit_run "$log" "$key" -run "$re"; fi
    pkg_block "$log" "ragflow/${PKGDIR[$key]}"
    git -C "$WT" checkout -q -- . && git -C "$WT" clean -fq -- internal && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    trap - INT TERM
    failing=$(grep -o -- '^--- FAIL: TestRC68[A-Za-z0-9]*_' "$log.blk" 2>/dev/null | sed 's/--- FAIL: TestRC68//; s/_$//' | sort -u | tr '\n' ' ')
    unkilled=(); for c in ${MUT_CELLS[$id]}; do [[ " $failing " == *" $c "* ]] || unkilled+=("$c"); done
    if [ -z "$failing" ] && ! grep -q -- '^--- PASS: TestRC68' "$log.blk" 2>/dev/null; then v="INVALID (no pin ran: build error?)"; bad=1
    elif [ ${#unkilled[@]} -eq 0 ]; then v="KILLED (failing: $failing)"
    elif [ -n "$failing" ]; then v="PARTIAL (failing: $failing; not failing: ${unkilled[*]})"; bad=1
    else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived, is partial or invalid; table $tsv"
  echo "ok   step=mutants ${#sel[@]}/${#sel[@]} killed by every listed cell${only:+ (key $only)}"
  ;;
*) echo "usage: rc68_gate.sh go|unit [cu|su]|it|mutants [cu|su|di]" >&2; exit 2 ;;
esac
