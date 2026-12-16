#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-649 U7a (design audits/rc649_u7_design_20261214.md B1; brief
# audits/rc649_u7a_implementer_brief.md). Adapted from rc736_gate.sh (whole-package runs, cells, cited tests, mutant
# verdicts by cell); no Qdrant: the integration tier is the wp17run `mysql` runner (throwaway lab MySQL database).
# Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success
# it prints `ok` lines.
#
#   u7a_gate.sh go             scope (file allowlist), integration build tag, gofmt
#   u7a_gate.sh unit [key]     WHOLE package, unit tier. Cell keys: ku internal/ingestion/knowledge_compile,
#                              au internal/dao. Regression keys (no cells; every test must pass): mu internal/migration,
#                              su internal/ingestion/service, tu internal/ingestion/task, dsu internal/service/dataset,
#                              du internal/service/document
#   u7a_gate.sh it [key]       WHOLE package, tag integration, mysql runner. Keys: ki internal/ingestion/knowledge_compile,
#                              ai internal/dao
#   u7a_gate.sh mutants        every $MUT/<key>-u7a-<name>.patch: apply, run the listed cells in its key's tier,
#                              restore; KILLED only when every listed cell fails by name
#
# A cell is the part of a test name between `TestRC649U7a` and the first `_` after it (P7c for
# TestRC649U7aP7c_StaleReadView). Every cell of a run key must PASS by name; a SKIP of a TestRC649U7a test fails. A
# cited test must show `--- PASS: <name> (` and no SKIP, also when CHECK_NAMES=0.
#
# Env: WT, BASE, EV, MUT, CHECK_NAMES (0 = skip U7a cells; the base dry run).
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-u7}
BASE=${BASE:-ce24ad0e3f}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/u7a-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
PFX=TestRC649U7a
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the U7 worktree"

# Files U7a may touch (glob patterns, matched with bash `case`). Everything else stays unchanged: a needed change
# there is a design change. The two order test files are the named re-maps (O4 fixture counter, O9 allocator call).
ALLOW=(
  internal/ingestion/knowledge_compile/event.go internal/ingestion/knowledge_compile/scheduler.go
  'internal/ingestion/knowledge_compile/rc649_u7a_*_test.go'
  internal/ingestion/knowledge_compile/rc649_order_test.go
  internal/ingestion/knowledge_compile/rc649_order_mysql_integration_test.go
  internal/entity/knowledge_compile_doc.go
  internal/dao/fork_steps.go 'internal/dao/knowledge_compile_queue_counter_migration.go'
  'internal/dao/rc649_u7a_*_test.go'
)
declare -A PKGDIR=(
  [ku]=internal/ingestion/knowledge_compile [au]=internal/dao [mu]=internal/migration
  [su]=internal/ingestion/service [tu]=internal/ingestion/task [dsu]=internal/service/dataset
  [du]=internal/service/document
  [ki]=internal/ingestion/knowledge_compile [ai]=internal/dao)
# Cells per key (brief, "Cells").
declare -A CELLS=(
  [ku]="A1 A2 A3 A4 A5 A6 A7 A8 P10"
  [au]="P9a P9b P9c P9d P9e"
  [ki]="P7c P7d"
  [ai]="P9m"
  [mu]="" [su]="" [tu]="" [dsu]="" [du]="")
declare -A CITED=(
  [ku]="TestRC649O3FoldKeepsOrderAgainstLowerBacklog"
  [ki]="TestRC649O4FoldPositionsBelowZeroOnMySQL TestRC649O9PublishDuringTheClaimWindowOnMySQL"
  [ai]="TestRC649T23ClaimAttemptsMigrationOnMySQL"
  [au]="" [mu]="" [su]="" [tu]="" [dsu]="" [du]="")
# Pre-existing failures tolerated by exact name and message (register entry). Any other FAIL, or the same test
# failing with another message, still stops the gate. Base dry run 2026-12-15: none (RC-740's
# TestForkDocumentConfigHasOneCreator passes on 6d086f9bc5).
declare -A KNOWN_FAIL=()
# One mutant per clause: <key>-u7a-<name> -> the cells that must fail.
declare -A MUT_CELLS=(
  [ku-u7a-nopub-error]="A1"
  [ku-u7a-onlyif-creates-row]="A2"
  [ku-u7a-missing-row-created]="A3"
  [ku-u7a-counter-not-stored]="A4" [ku-u7a-position-offbyone]="A4"
  [ku-u7a-norearm-ignored]="A5" [ku-u7a-rearm-any-type]="A5"
  [ku-u7a-notify-before-commit]="A6" [ku-u7a-rollback-keeps-counter]="A6"
  [ku-u7a-fake-no-record]="A7"
  [ku-u7a-ensure-overwrites]="A8"
  [ku-u7a-role-miss-as-nopub]="P10"
  [ki-u7a-plain-max]="P7c" [ki-u7a-locking-max]="P7d"
  [au-u7a-gated-on-absence]="P9b" [au-u7a-no-clamp]="P9c" [au-u7a-negative-needs-backlog]="P9c" [au-u7a-column-only-check]="P9d"
  [au-u7a-not-in-errors-is]="P9d" [au-u7a-lowers-counter]="P9e"
  [ai-u7a-no-column-add]="P9m")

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
    echo "package=$st missing=${missing[*]:-none} cited_skip=${skipped[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") u7askip=$(grep -c -- "--- SKIP: ${PFX}" "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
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
is_it() { case "$1" in ki|ai) return 0 ;; esac; return 1; }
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
    allowed "$f" || stop scope "$f is outside the U7a allowlist; a needed change elsewhere is a design change: report it"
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
  keys=(ku au mu su tu dsu du); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    case "$k" in ku|au|mu|su|tu|dsu|du) ;; *) stop unit "unknown unit key $k" ;; esac
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, cells PASS: ${CELLS[$k]:-none}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), cited PASS: $(echo ${CITED[$k]} | wc -w) (log $EV/unit_$k.log)"
  done
  ;;
it)
  go_mounts
  keys=(ki ai); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    is_it "$k" || stop it "unknown it key $k"
    it_run "$EV/it_$k.log" "$k"
    runner_ok "$EV/it_$k.log" || stop "it-$k-runner" "runner exit $(grep -o 'RUNNER-EXIT=[0-9]*' "$EV/it_$k.log" | tail -1); log $EV/it_$k.log"
    why=$(pins_check "$EV/it_$k.log" "$k") || stop "it-$k" "$why; log $EV/it_$k.log"
    echo "ok   step=it-$k whole package ok (tag integration, mysql runner), cells PASS: ${CELLS[$k]}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), $(grep -c -- '^--- SKIP: ' "$EV/it_$k.log.blk") SKIP (log $EV/it_$k.log)"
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
*) echo "usage: u7a_gate.sh go|unit [ku|au|mu|su|tu|dsu|du]|it [ki|ai]|mutants" >&2; exit 2 ;;
esac
