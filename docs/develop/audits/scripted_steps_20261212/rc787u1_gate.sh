#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-787 U1 (plan audits/rc787_kc_delete_fence_20261217/plan.md r2.1,
# §2.1 + §2.5; brief rc787_kc_delete_fence_20261217/brief_u1.md). Adapted from rc736_gate.sh.
# Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success
# it prints `ok` lines.
#
#   rc787u1_gate.sh go                scope (file allowlist), integration build tag, gofmt; lists the existing test files
#                                     changed (each needs a reason in the report)
#   rc787u1_gate.sh unit [key]        WHOLE package, unit tier. Keys: ku knowledge_compile, tu ingestion/task,
#                                     iu ingestion/service, ar internal/ingestion (non-recursive: arch_test),
#                                     su internal/service, du service/document, dsu service/dataset, au internal/admin,
#                                     hu internal/handler, dau internal/dao
#   rc787u1_gate.sh it [key]          WHOLE package, tag integration, through the mysql runner (lab MySQL throwaway
#                                     database + qdrant-go private network). Keys: ki knowledge_compile,
#                                     ti ingestion/task, si internal/service, di service/document
#   rc787u1_gate.sh mutants           every $MUT/<key>-u1-<name>.patch: apply, run the listed cells in its key's tier,
#                                     restore; KILLED only when every listed cell fails by name
#
# A cell is the part of a test name between `TestRC787` and the first `_` after it (L4m for TestRC787L4m_Rollback).
# Every cell of a run key must PASS by name; a SKIP of a TestRC787 test fails. A cited test must show
# `--- PASS: <name> (` and no SKIP.
#
# Env: WT, BASE, EV, MUT, CHECK_NAMES (0 = skip RC787 cells; the base dry run). qdrant-go is reached only at its
# private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which is production's Qdrant).
# Collection names carry u7it<run>; an EXIT trap deletes leftovers of this run only.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc787}
BASE=${BASE:-6bcf7caf16}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the RC-787 worktree"

# Files U1 may touch (glob patterns, matched with bash `case`). Everything else is a design change: report it.
# Existing *_test.go files of the listed packages may change only for the knowledgebase fixture (plan §3 N7, brief §F);
# `go` lists them so the report can give each one its reason.
ALLOW=(
  internal/ingestion/knowledge_compile/restore_lease.go internal/ingestion/knowledge_compile/lease_keeper.go
  internal/ingestion/knowledge_compile/wiki_dirty.go internal/ingestion/knowledge_compile/scheduler.go
  internal/ingestion/knowledge_compile/event.go
  internal/ingestion/task/knowledge_compiler_wiring.go
  internal/ingestion/arch_test.go
  'internal/ingestion/knowledge_compile/*_test.go' 'internal/ingestion/task/*_test.go'
  'internal/ingestion/service/*_test.go' 'internal/service/*_test.go' 'internal/service/document/*_test.go'
  'internal/service/dataset/*_test.go' 'internal/admin/*_test.go' 'internal/handler/*_test.go' 'internal/dao/*_test.go'
)
declare -A PKGDIR=(
  [ku]=internal/ingestion/knowledge_compile [tu]=internal/ingestion/task [iu]=internal/ingestion/service
  [ar]=internal/ingestion [su]=internal/service [du]=internal/service/document [dsu]=internal/service/dataset
  [au]=internal/admin [hu]=internal/handler [dau]=internal/dao
  [ki]=internal/ingestion/knowledge_compile [ti]=internal/ingestion/task [si]=internal/service
  [di]=internal/service/document)
# Cells per key, from the plan's pin lists (§3) plus the R3-3 keeper cells and the brief's C1/C2 (one row = one cell),
# plus RC-805's L6, L6m and L7m (rc805_design.md §4).
declare -A CELLS=(
  [ku]="L1 L2 L3 L4 L5 L6 C1 C2 K2 K3 K4 K5 K6 K7 D10b W1 G1 G2"
  [tu]="W2 W4 W9"
  [ki]="L4m L6m L7m K1 W6 W7 G3 G5 G6"
  [iu]="" [ar]="" [su]="" [du]="" [dsu]="" [au]="" [hu]="" [dau]="" [ti]="" [si]="" [di]="")
# Existing tests that pin behaviour U1 keeps (restore lease contract, dirty-wiki fence, insert-only ensure).
declare -A CITED=(
  [ku]="TestRestoreLeaseOccupiesTheDatasetAndReleasesIt TestExpiredRestoreLeaseLetsTheSchedulerClaimAgain
        TestEndRestoreLeaseLeavesAForeignLeaseAlone TestClaimWikiDirtySkipsADatasetUnderRestoreLease
        TestRC649O12RestoreLeaseFoldsToHead TestRC649U7aA8_EnsureScheduledIsInsertOnly
        TestRC649R8gRequestOwnerIsTheClaimer TestRC649R8gBumpKeepsTheClaim"
  [tu]="TestDirtyWikiNoChangePublishesPendingCompletion TestDirtyWikiSerializesRevisionDuringProductReconciliation
        TestDirtyWikiPublishesAfterReleasingReconciliationLock"
  [ki]="TestRC649U7aP7d_NoLockingReadOfTheBacklog"
  [iu]="" [ar]="" [su]="" [du]="" [dsu]="" [au]="" [hu]="" [dau]="" [ti]="" [si]="" [di]="")
# Pre-existing failures tolerated by exact name and message: filled from the base dry run (CHECK_NAMES=0) only.
# Base dry run on 6bcf7caf16 (2026-12-17): all 14 keys green, none tolerated.
declare -A KNOWN_FAIL=()
# One mutant per pin: <key>-u1-<name> -> the cells that must fail. The patch removes the step the pin guards.
declare -A MUT_CELLS=(
  [ku-u1-restore-takes-delete]="L1" [ku-u1-restore-refuses-restore]="L2" [ku-u1-busy-not-alias]="L3"
  [ku-u1-withwritelock-keeps-row]="L4" [ku-u1-delete-takes-live-lease]="L5"
  [ku-u1-check-ignores-expiry]="C1" [ku-u1-dirty-check-ignores-running]="C2"
  [ku-u1-touch-rearms-lapsed]="K2" [ku-u1-keeper-ignores-lost]="K3" [ku-u1-no-expiry-timer]="K4"
  [ku-u1-finish-no-stop]="K5" [ku-u1-release-on-parent-ctx]="K6" [ku-u1-cancel-on-first-error]="D10b"
  [ku-u1-expiry-ignores-stopped]="K7"
  [ku-u1-claim-skips-restore-only]="W1" [ku-u1-publish-no-kb-check]="G1" [ku-u1-ensure-no-kb-check]="G2"
  [tu-u1-revoke-noop]="W2" [tu-u1-publish-no-kb-check]="W4" [tu-u1-fence-no-lease-check]="W9"
  [tu-u1-fence-refusal-is-nil]="W9"
  [ki-u1-withwritelock-keeps-row]="L4m" [ki-u1-touch-rowsaffected]="K1" [ki-u1-revoke-1213-not-busy]="W6"
  [ki-u1-revoke-plain-read]="W7" [ki-u1-publish-kb-plain-read]="G3" [ki-u1-phase1-locks-kb]="G5"
  [ki-u1-publish-no-retry]="G6"
  # RC-805 (rc805_design.md §4): one patch per tier; the X5 kill is the u5 gate's di- copy.
  [ku-u1-take-creates-without-kb]="L6" [ki-u1-take-creates-without-kb]="L6m"
  [ki-u1-phase2-no-takeover-check]="L7m" [ki-u1-take-kb-read-not-locking]="L6m")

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
    for id in ${CELLS[$key]}; do grep -q -- "^--- PASS: TestRC787${id}_" "$blk" || missing+=("$id"); done
  fi
  for id in ${CITED[$key]}; do
    grep -q -- "^--- PASS: ${id} (" "$blk" || missing+=("$id")
    grep -q -- "^--- SKIP: ${id} (" "$blk" && skipped+=("$id")
  done
  if [ "$fails" != 0 ] || grep -q -- '--- SKIP: TestRC787' "$blk" || [ ${#missing[@]} -gt 0 ] || [ ${#skipped[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} cited_skip=${skipped[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") rc787skip=$(grep -c -- '--- SKIP: TestRC787' "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
  fi
}
cells_re() { local ids=() id; for id in $1; do ids+=("TestRC787${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }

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
      case "$c" in "ragflow_u7it${p}"*|"chunks_ragflow_u7it${p}"*|*"_u7it${p}"*|"ragflow_conformance_${p}"*)
        echo "lab qdrant: deleting leftover $c"; qcurl -X DELETE "$QEP/collections/$c" > /dev/null ;; esac
    done
  done
  exit "$rc"
}
QINIT=0
qd_init() {
  [ $QINIT = 1 ] && return 0
  [ "$(docker network inspect -f '{{.Internal}}' "$QNET" 2>/dev/null)" = true ] || stop qdrant-net "$QNET is not an internal network"
  local ip; ip=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$QNET\").IPAddress}}" qdrant-go 2>/dev/null)
  [[ "$ip" =~ ^(10|172|192)\.[0-9.]+$ ]] || stop qdrant-net "qdrant-go has no private address on $QNET ($ip)"
  QEP="http://$ip:6333"
  trap qsweep EXIT
  QINIT=1
}
# Run id: lower-case letters and digits, 10 long.
qd_newrun() { QRUN="r$(date -u +%d%H%M%S)$((RANDOM % 10))"; QSWEEP+=("$QRUN"); }
unit_run() { # <log> <key> [-run regex]
  local log=$1 key=$2 pkg; shift 2
  pkg="./${PKGDIR[$key]}/"; [ "$key" = ar ] && pkg="./${PKGDIR[$key]}"
  WT=$WT bash "$RUN" test -v "$@" "$pkg" > "$log" 2>&1
}
it_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  BUILDER_EXTRA="-e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_${QRUN}rc787" \
    WT=$WT bash "$RUN" mysql -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
  local rc=$?; echo "RUNNER-EXIT=$rc" >> "$log"; return $rc
}
# A runner exit other than 0 or 1 (1 = a test failed, judged by pins_check) is an environment failure.
runner_ok() { local rc; rc=$(grep -o 'RUNNER-EXIT=[0-9]*' "$1" | tail -1 | cut -d= -f2); [ "${rc:-0}" -le 1 ]; }
is_it() { case "$1" in ki|ti|si|di) return 0 ;; esac; return 1; }
allowed() { local a; for a in "${ALLOW[@]}"; do case "$1" in $a) return 0 ;; esac; done; return 1; }

case "${1:-}" in
go)
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- . ':!docs'; git -C "$WT" ls-files --others --exclude-standard -- . ':!docs' ':!.codegraph' ':!.serena')
  if [ ${#touched[@]} -eq 0 ]; then
    [ "$CHECK_NAMES" = 0 ] || stop touched "no touched files since $BASE"
    echo "ok   step=touched none (dry run)"; exit 0
  fi
  gofiles=(); existing_tests=()
  for f in "${touched[@]}"; do
    allowed "$f" || stop scope "$f is outside the RC-787 U1 allowlist; a needed change elsewhere is a design change: report it"
    case "$f" in *_integration_test.go) [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration" ;; esac
    case "$f" in *_test.go) git -C "$WT" cat-file -e "$BASE:$f" 2>/dev/null && existing_tests+=("$f") ;; esac
    [[ "$f" == *.go ]] && gofiles+=("$f")
  done
  if [ ${#gofiles[@]} -gt 0 ]; then
    present=(); for f in "${gofiles[@]}"; do [ -e "$WT/$f" ] && present+=("$f"); done
    bad=$( [ ${#present[@]} -eq 0 ] || (cd "$WT" && gofmt -l "${present[@]}" 2>&1))
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  fi
  echo "ok   step=scope+gofmt ${#touched[@]} files"
  echo "existing test files changed (${#existing_tests[@]}; each needs a reason in the report): ${existing_tests[*]:-none}"
  ;;
unit)
  go_mounts
  keys=(ku tu iu ar su du dsu au hu dau); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    case "$k" in ku|tu|iu|ar|su|du|dsu|au|hu|dau) ;; *) stop unit "unknown unit key $k" ;; esac
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, cells PASS: ${CELLS[$k]:-none}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), cited PASS: $(echo ${CITED[$k]} | wc -w) (log $EV/unit_$k.log)"
  done
  ;;
it)
  go_mounts; qd_init
  keys=(ki ti si di); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    is_it "$k" || stop it "unknown it key $k"
    qd_newrun
    it_run "$EV/it_$k.log" "$k"
    runner_ok "$EV/it_$k.log" || stop "it-$k-runner" "runner exit $(grep -o 'RUNNER-EXIT=[0-9]*' "$EV/it_$k.log" | tail -1); log $EV/it_$k.log"
    why=$(pins_check "$EV/it_$k.log" "$k") || stop "it-$k" "$why; log $EV/it_$k.log"
    echo "ok   step=it-$k whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: ${CELLS[$k]:-none}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), $(grep -c -- '^--- SKIP: ' "$EV/it_$k.log.blk") SKIP (log $EV/it_$k.log)"
  done
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  sel=("${!MUT_CELLS[@]}")
  for id in "${sel[@]}"; do [ -f "$MUT/$id.patch" ] || stop mutants "missing patch $MUT/$id.patch"; done
  shopt -s nullglob
  for p in "$MUT"/*.patch; do id=$(basename "$p" .patch); [ -n "${MUT_CELLS[$id]:-}" ] || stop mutants "$p is not in MUT_CELLS"; done
  go_mounts; qd_init; bad=0; tsv="$EV/mutants.tsv"; : > "$tsv"
  # Control: every cell a mutant names must PASS on the clean HEAD in its tier first.
  declare -A CTRL=()
  for id in "${sel[@]}"; do k=${id%%-*}; CTRL[$k]="${CTRL[$k]:-} ${MUT_CELLS[$id]}"; done
  for k in "${!CTRL[@]}"; do
    cells=$(echo ${CTRL[$k]} | tr ' ' '\n' | sort -u | tr '\n' ' '); log="$EV/control_$k.log"; re=$(cells_re "$cells")
    if is_it "$k"; then qd_newrun; it_run "$log" "$k" -run "$re"; else unit_run "$log" "$k" -run "$re"; fi
    pkg_block "$log" "ragflow/${PKGDIR[$k]}"
    for c in $cells; do grep -q -- "^--- PASS: TestRC787${c}_" "$log.blk" || stop mutants-control "cell $c does not PASS on HEAD in tier $k; log $log"; done
    grep -q -- '--- FAIL: ' "$log.blk" && stop mutants-control "a FAIL on HEAD in tier $k; log $log"
    echo "ok   step=mutants-control $k: $cells"
  done
  for id in $(printf '%s\n' "${sel[@]}" | sort); do
    p="$MUT/$id.patch"; log="$EV/mutant_$id.log"; key=${id%%-*}
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$tsv"; bad=1; continue; }
    trap 'git -C "$WT" checkout -q -- .; exit 130' INT TERM
    re=$(cells_re "${MUT_CELLS[$id]}")
    if is_it "$key"; then qd_newrun; it_run "$log" "$key" -run "$re"; else unit_run "$log" "$key" -run "$re"; fi
    pkg_block "$log" "ragflow/${PKGDIR[$key]}"
    git -C "$WT" checkout -q -- . && git -C "$WT" clean -fq -- internal && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    trap - INT TERM
    failing=$(grep -o -- '^--- FAIL: TestRC787[A-Za-z0-9]*_' "$log.blk" 2>/dev/null | sed 's/--- FAIL: TestRC787//; s/_$//' | sort -u | tr '\n' ' ')
    unkilled=(); for c in ${MUT_CELLS[$id]}; do [[ " $failing " == *" $c "* ]] || unkilled+=("$c"); done
    if [ -z "$failing" ] && ! grep -q -- '^--- PASS: TestRC787' "$log.blk" 2>/dev/null; then v="INVALID (no pin ran: build error?)"; bad=1
    elif [ ${#unkilled[@]} -eq 0 ]; then v="KILLED (failing: $failing)"
    elif [ -n "$failing" ]; then v="PARTIAL (failing: $failing; not failing: ${unkilled[*]})"; bad=1
    else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived, is partial or invalid; table $tsv"
  echo "ok   step=mutants ${#sel[@]}/${#sel[@]} killed by every listed cell"
  ;;
*) echo "usage: rc787u1_gate.sh go|unit [ku|tu|iu|ar|su|du|dsu|au|hu|dau]|it [ki|ti|si|di]|mutants" >&2; exit 2 ;;
esac
