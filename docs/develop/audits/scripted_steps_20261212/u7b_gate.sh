#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-649 U7b (design audits/rc649_u7_design_20261214.md B2/B5/B7;
# brief audits/rc649_u7b_implementer_brief.md). Adapted from u7e1_gate.sh (whole-package runs, cells, cited tests,
# mutant verdicts by cell); the integration tier is the wp17run `mysql` runner (throwaway lab MySQL database).
# Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success
# it prints `ok` lines.
#
#   u7b_gate.sh go             scope (file allowlist), integration build tag, gofmt, and the e2e-tagged compile of
#                              internal/ingestion/task (pipeline_e2e_test.go calls MarkCompleted; nothing runs)
#   u7b_gate.sh unit [key]     WHOLE package, unit tier. Cell keys: su internal/service, isu internal/ingestion/service,
#                              kcu internal/ingestion/knowledge_compile
#   u7b_gate.sh it [key]       WHOLE package, tag integration, mysql runner. Key: si internal/service
#   u7b_gate.sh mutants        every $MUT/<key>-u7b-<name>.patch: apply, run the listed cells in its key's tier,
#                              restore; KILLED only when every listed cell fails by name
#
# A cell is the part of a test name between `TestRC649U7b` and the first `_` after it (P8a for
# TestRC649U7bP8a_PairFollowsTheStaleDelete). Every cell of a run key must PASS by name; a SKIP of a TestRC649U7b test
# fails. A cited test must show `--- PASS: <name> (` and no SKIP, also when CHECK_NAMES=0.
#
# Env: WT, BASE, EV, MUT, CHECK_NAMES (0 = skip U7b cells; the base dry run).
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-u7}
BASE=${BASE:-9fbe41cb2f}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/u7b-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
PFX=TestRC649U7b
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the U7 worktree"
[ "$BASE" != U7E1_COMMIT ] || stop base "BASE is not set: the lead sets it to the reviewed U7e1 commit"

# Files U7b may touch (glob patterns, matched with bash `case`). Everything else stays unchanged: a needed change
# there is a design change. The x5/x10 files are the named re-maps; the others are signature-only callers.
ALLOW=(
  internal/service/ingestion_task_service.go internal/ingestion/service/ingestion_service.go
  internal/ingestion/service/fork_document.go
  'internal/service/rc649_u7b_*_test.go' 'internal/ingestion/service/rc649_u7b_*_test.go'
  'internal/ingestion/knowledge_compile/rc649_u7b_*_test.go'
  internal/ingestion/service/rc650_x5_test.go internal/ingestion/service/rc650_x10_test.go
  internal/service/ingestion_task_service_test.go internal/service/ingestion_task_gate_test.go
  internal/service/ingestion_task_gate_mysql_integration_test.go internal/ingestion/task/pipeline_e2e_test.go
  internal/ingestion/service/fork_done_gate_test.go internal/ingestion/service/complete_task_not_found_test.go
)
declare -A PKGDIR=(
  [su]=internal/service [isu]=internal/ingestion/service [kcu]=internal/ingestion/knowledge_compile
  [si]=internal/service)
# Cells per key (brief, "Cells").
declare -A CELLS=(
  [su]="P1 P2 P3 P4 P4c L1g"
  [isu]="P5 P6a P6b P6c N1 N2 E1 P8a P8b P8c P8d P11"
  [kcu]="P8e"
  [si]="P7")
declare -A CITED=(
  [su]="TestGateLockOrder TestGateCompletesAtTheRunsGeneration TestIngestionTaskServiceMarkCompletedUpdatesTaskStatus"
  [isu]="TestRunTask_PipelineSucceedsConcurrentStopSettlesStopped TestRunTask_SuccessfulCompletion TestStampedRunCompletesAndPublishes TestStoppingRunSettlesStoppedAndIsSwept TestRunSlotsAreEmptyAfterEveryEnd TestStampedCompletionOfAMissingTaskRetries TestCompleteTaskRetriesThenReturnsNotFound TestRC650X5P55_CompileAfterTheRun TestRC650X5P59_DiscardAndStaleDelete TestRC650X5P511_ClearSiteInventory TestRC650X10P105_EnqueueFailureFailsTheCompletion"
  [kcu]=""
  [si]="TestGateWaitsForARouteAndSeesItsBumpOnMySQL TestGateQueuesBehindTheTaskRowWithoutADeadlockOnMySQL TestGatesOfOneDatasetShareTheKnowledgebaseRowOnMySQL TestGateReadsExplainOnMySQL")
# Pre-existing failures tolerated by exact name and message (register entry). Any other FAIL, or the same test
# failing with another message, still stops the gate. Base dry run: see the brief, "Dry run".
declare -A KNOWN_FAIL=()
# One mutant per clause: <key>-u7b-<name> -> the cells that must fail.
declare -A MUT_CELLS=(
  [su-u7b-gate-hook-dropped]="P1 L1g"
  [su-u7b-gate-hook-after-commit]="P2"
  [su-u7b-gate-error-swallowed]="P2"
  [su-u7b-gate-hook-before-cas]="P1"
  [su-u7b-m2-hook-dropped]="P3 L1g"
  [su-u7b-m2-hook-outside-tx]="P3"
  [su-u7b-hook-on-terminal]="P4"
  [su-u7b-hook-without-cas]="P4c"
  [su-u7b-nil-after]="P4"
  [isu-u7b-hook-on-settle]="P5"
  [isu-u7b-event-taken-first-try]="P6a"
  [isu-u7b-enqueue-on-retry-early-return]="P6b"
  [isu-u7b-enqueue-after-commit]="P6c"
  [isu-u7b-unconditional-ensure]="N1"
  [isu-u7b-ensure-error-ignored]="E1"
  [isu-u7b-notify-before-stale]="P8a"
  [isu-u7b-pair-dropped]="P8a"
  [isu-u7b-notify-before-pair]="P8a"
  [isu-u7b-pair-without-event]="N2"
  [isu-u7b-pair-after-failed-delete]="P8b"
  [isu-u7b-unconditional-pair]="P8c"
  [isu-u7b-pair-rearms]="P8d"
  [isu-u7b-pair-after-skip]="P11"
  [isu-u7b-repair-failure-fails-run]="P11"
  [si-u7b-kc-before-task]="P7")

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
pkg_block() { awk -v n="$2" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <key>
  local log=$1 key=$2 pkg="ragflow/${PKGDIR[$2]}" missing=() skipped=() st=missing id
  pkg_block "$log" "$pkg"
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=FAIL
  local fails known=${KNOWN_FAIL[$key]:-} kname kmsg
  fails=$(grep -c -- '^--- FAIL: ' "$blk")
  if [ -n "$known" ] && [ "$st" = FAIL ]; then
    kname=${known%%|*}; kmsg=${known#*|}
    if [ "$fails" = 1 ] && grep -q -- "^--- FAIL: ${kname} (" "$blk" && grep -qF -- "$kmsg" "$blk" \
      && [ "$(grep -c -- '--- FAIL: ' "$blk")" = 1 ]; then
      st=ok; fails=0; echo "known failure tolerated: $kname" >&2
    fi
  fi
  if [ "$CHECK_NAMES" = 1 ]; then
    for id in ${CELLS[$key]}; do grep -q -- "^--- PASS: ${PFX}${id}_" "$blk" || missing+=("$id"); done
  fi
  for id in ${CITED[$key]}; do
    grep -q -- "^--- PASS: ${id} (" "$blk" || missing+=("$id")
    grep -q -- "^--- SKIP: ${id} (" "$blk" && skipped+=("$id")
  done
  if [ "$fails" != 0 ] || grep -q -- "--- SKIP: ${PFX}" "$blk" || [ ${#missing[@]} -gt 0 ] || [ ${#skipped[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} cited_skip=${skipped[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") pfxskip=$(grep -c -- "--- SKIP: ${PFX}" "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
  fi
}
cells_re() { local ids=() id; for id in $1; do ids+=("${PFX}${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }
unit_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  WT=$WT bash "$RUN" test -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
}
it_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  WT=$WT bash "$RUN" mysql -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
  local rc=$?; echo "RUNNER-EXIT=$rc" >> "$log"; return $rc
}
# A runner exit other than 0 or 1 (1 = a test failed, judged by pins_check) is an environment failure.
runner_ok() { local rc; rc=$(grep -o 'RUNNER-EXIT=[0-9]*' "$1" | tail -1 | cut -d= -f2); [ "${rc:-0}" -le 1 ]; }
is_it() { case "$1" in si) return 0 ;; esac; return 1; }
allowed() { local a; for a in "${ALLOW[@]}"; do case "$1" in $a) return 0 ;; esac; done; return 1; }

case "${1:-}" in
go)
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- . ':!docs'; git -C "$WT" ls-files --others --exclude-standard -- . ':!docs' ':!.codegraph' ':!.serena')
  if [ ${#touched[@]} -eq 0 ]; then
    [ "$CHECK_NAMES" = 0 ] || stop touched "no touched files since $BASE"
    echo "ok   step=touched none (dry run)"
  fi
  gofiles=()
  for f in "${touched[@]}"; do
    allowed "$f" || stop scope "$f is outside the U7b allowlist; a needed change elsewhere is a design change: report it"
    case "$f" in *_integration_test.go) [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration" ;; esac
    [[ "$f" == *.go ]] && gofiles+=("$f")
  done
  if [ ${#gofiles[@]} -gt 0 ]; then
    present=(); for f in "${gofiles[@]}"; do [ -e "$WT/$f" ] && present+=("$f"); done
    bad=$( [ ${#present[@]} -eq 0 ] || (cd "$WT" && gofmt -l "${present[@]}" 2>&1))
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  fi
  [ ${#touched[@]} -eq 0 ] || echo "ok   step=scope+gofmt ${#touched[@]} files"
  go_mounts; log="$EV/e2e_compile.log"
  BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=e2e" WT=$WT bash "$RUN" test -run '^$' ./internal/ingestion/task/ > "$log" 2>&1
  grep -qE '^ok[[:space:]]+ragflow/internal/ingestion/task([[:space:]]|$)' "$log" || stop e2e-compile "the e2e-tagged internal/ingestion/task does not build; log $log"
  echo "ok   step=e2e-compile internal/ingestion/task (tag e2e, no test run)"
  ;;
unit)
  go_mounts
  keys=(su isu kcu); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    case "$k" in su|isu|kcu) ;; *) stop unit "unknown unit key $k" ;; esac
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, cells PASS: ${CELLS[$k]:-none}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), cited PASS: $(echo ${CITED[$k]} | wc -w) (log $EV/unit_$k.log)"
  done
  ;;
it)
  go_mounts
  keys=(si); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    is_it "$k" || stop it "unknown it key $k"
    it_run "$EV/it_$k.log" "$k"
    runner_ok "$EV/it_$k.log" || stop "it-$k-runner" "runner exit $(grep -o 'RUNNER-EXIT=[0-9]*' "$EV/it_$k.log" | tail -1); log $EV/it_$k.log"
    why=$(pins_check "$EV/it_$k.log" "$k") || stop "it-$k" "$why; log $EV/it_$k.log"
    echo "ok   step=it-$k whole package ok (tag integration, mysql runner), cells PASS: ${CELLS[$k]:-none}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), $(grep -c -- '^--- SKIP: ' "$EV/it_$k.log.blk") SKIP (log $EV/it_$k.log)"
  done
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  sel=("${!MUT_CELLS[@]}")
  for id in "${sel[@]}"; do [ -f "$MUT/$id.patch" ] || stop mutants "missing patch $MUT/$id.patch"; done
  shopt -s nullglob
  for p in "$MUT"/*.patch; do id=$(basename "$p" .patch); [ -n "${MUT_CELLS[$id]:-}" ] || stop mutants "$p is not in MUT_CELLS"; done
  go_mounts; bad=0; tsv="$EV/mutants.tsv"; : > "$tsv"
  # Control: every cell a mutant names must PASS on the clean HEAD in its tier first.
  declare -A CTRL=()
  for id in "${sel[@]}"; do k=${id%%-*}; CTRL[$k]="${CTRL[$k]:-} ${MUT_CELLS[$id]}"; done
  for k in "${!CTRL[@]}"; do
    cells=$(echo ${CTRL[$k]} | tr ' ' '\n' | sort -u | tr '\n' ' '); log="$EV/control_$k.log"; re=$(cells_re "$cells")
    if is_it "$k"; then it_run "$log" "$k" -run "$re"; else unit_run "$log" "$k" -run "$re"; fi
    pkg_block "$log" "ragflow/${PKGDIR[$k]}"
    for c in $cells; do grep -q -- "^--- PASS: ${PFX}${c}_" "$log.blk" || stop mutants-control "cell $c does not PASS on HEAD in tier $k; log $log"; done
    grep -q -- '--- FAIL: ' "$log.blk" && stop mutants-control "a FAIL on HEAD in tier $k; log $log"
    echo "ok   step=mutants-control $k: $cells"
  done
  for id in $(printf '%s\n' "${sel[@]}" | sort); do
    p="$MUT/$id.patch"; log="$EV/mutant_$id.log"; key=${id%%-*}
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$tsv"; bad=1; continue; }
    trap 'git -C "$WT" checkout -q -- .; exit 130' INT TERM
    re=$(cells_re "${MUT_CELLS[$id]}")
    if is_it "$key"; then it_run "$log" "$key" -run "$re"; else unit_run "$log" "$key" -run "$re"; fi
    pkg_block "$log" "ragflow/${PKGDIR[$key]}"
    git -C "$WT" checkout -q -- . && git -C "$WT" clean -fq -- internal && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    trap - INT TERM
    failing=$(grep -o -- "^--- FAIL: ${PFX}[A-Za-z0-9]*_" "$log.blk" 2>/dev/null | sed "s/--- FAIL: ${PFX}//; s/_\$//" | sort -u | tr '\n' ' ')
    unkilled=(); for c in ${MUT_CELLS[$id]}; do [[ " $failing " == *" $c "* ]] || unkilled+=("$c"); done
    if [ -z "$failing" ] && ! grep -q -- "^--- PASS: ${PFX}" "$log.blk" 2>/dev/null; then v="INVALID (no pin ran: build error?)"; bad=1
    elif [ ${#unkilled[@]} -eq 0 ]; then v="KILLED (failing: $failing)"
    elif [ -n "$failing" ]; then v="PARTIAL (failing: $failing; not failing: ${unkilled[*]})"; bad=1
    else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived, is partial or invalid; table $tsv"
  echo "ok   step=mutants ${#sel[@]}/${#sel[@]} killed by every listed cell"
  ;;
*) echo "usage: u7b_gate.sh go|unit [su|isu|kcu]|it [si]|mutants" >&2; exit 2 ;;
esac
