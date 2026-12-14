#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of unit X-SW (RC-731 + RC-733; design rc731_switch_fix_design.md,
# brief rc731_xsw_implementer_brief.md). Adapted from x8_gate.sh, unit tier only (no service is needed).
# Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path.
#
#   xsw_gate.sh go                  scope (file allowlist), gofmt, the lines X-SW must keep
#   xsw_gate.sh unit [qd|en|fr|ch|is] WHOLE package, unit tier: qd = internal/engine/qdrant, en = internal/engine,
#                                   fr = internal/ingestion/forkrun, ch = internal/service/chunk, is = internal/ingestion/service (no cells:
#                                   its VisionLifecycle doubles must still pass); every listed cell
#                                   must PASS by name, no FAIL, no SKIP of a cell
#   xsw_gate.sh mutants             every $MUT/*.patch: apply, run its prefix's cells, restore; KILLED only when every
#                                   listed cell fails by name
#
# A cell is the part of a test name between `TestRC731` and the first `_` after it (S1 for TestRC731S1_Words).
# Env: WT, BASE, EV, MUT, CHECK_NAMES (0 = skip cells; the base dry run).
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc731xsw}
BASE=${BASE:-f79ddc2fee}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc731-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
P=TestRC731
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the X-SW worktree"

QD=internal/engine/qdrant
ALLOW=(
  $QD/docengine.go $QD/vision_lifecycle.go internal/ingestion/forkrun/purge.go internal/service/chunk/chunk.go
  $QD/rc731_xsw_test.go internal/engine/rc731_xsw_test.go internal/ingestion/forkrun/rc731_xsw_test.go
  internal/service/chunk/rc731_xsw_test.go
  # C0 refuses a missing row: these two existing switch tests return no row today and need one.
  internal/service/chunk/chunk_test.go internal/service/chunk/chunk_permissions_test.go
  # C1 admits the two side shapes TestUpdateChunksRefusesOtherShapesBeforeHTTP lists as refused (Neon r2 R2-2).
  $QD/docengine_test.go
  # The one switch-map golden S1/S2 (qd), S9 (en) and W1 (ch) read by relative path (Neon r2 R2-3).
  $QD/testdata/rc731_switch_maps.json
  internal/ingestion/forkrun/purge_test.go internal/ingestion/service/fork_done_gate_test.go
  internal/ingestion/service/fork_purge_open_test.go
)
# Lines X-SW keeps (file|count|line): each must occur exactly <count> times outside a comment.
KEEP=(
  "internal/service/chunk/chunk.go|1|s.markWikiDirty(ctx, targetTenantID, datasetID, documentID, chunkIDs, historyVersion)"
  "internal/service/chunk/chunk.go|2|s.revertChunkSwitches(ctx, indexName, datasetID, documentID, applied)"
)
declare -A PKGDIR=([qd]=$QD [en]=internal/engine [fr]=internal/ingestion/forkrun [ch]=internal/service/chunk [is]=internal/ingestion/service)
declare -A CELLS=(
  [qd]="S1 S2 S3 S4 S5 S6 S7 S8 S10 V1 V2"
  [en]="S9"
  [fr]="V3 V3b"
  [ch]="W1 W2 W3a W3b W3c W3d W3e W4"
  [is]="")
# Mutant id -> cells that must all fail. Prefix = tier key. Filled in by the brief's mutant table.
declare -A MUT_CELLS=(
  [qd-no-value-id]="S1 S2" [qd-value-id-unchecked]="S3" [qd-value-extra-key]="S4" [qd-value-id-list-cond]="S5"
  [qd-no-scalar-id]="S1" [qd-scalar-id-all-shapes]="S7" [qd-no-id-docid]="S1" [qd-docid-dropped]="S1"
  [qd-empty-docid]="S6" [qd-id-in-payload]="S1"
  [qd-vision-no-kb]="V1" [qd-vision-legacy-kb]="V1" [qd-vision-no-skip]="V2" [qd-vision-no-dedupe]="V2"
  [en-router-store]="S9"
  [fr-no-profile-check]="V3" [fr-wrong-generation]="V3"
  [qd-side-shapes-refused]="S10" [fr-forkmode-ignored]="V3b"
  [ch-no-mirror]="W1" [ch-mirror-moved-only]="W1" [ch-mirror-error-dropped]="W2" [ch-mirror-reverts]="W2"
  [ch-no-write-check]="W3a W3b W3c W3d" [ch-no-compile-kwd-check]="W3c" [ch-check-after-first-write]="W3d"
  [ch-getchunk-error-logged]="W3e" [ch-skip-unmoved]="W4"
  # Neon r2 R2-7: one mutant per remaining clause.
  [qd-empty-scalar-id]="S6" [qd-vision-empty-request]="V2" [qd-vision-bad-available]="V2" [fr-nil-db]="V3b"
  [ch-mirror-before-mark]="W1" [ch-error-text]="W2" [ch-no-docid-check]="W3a")

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
pkg_block() { awk -v n="$2" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <key>
  local log=$1 key=$2 pkg="ragflow/${PKGDIR[$2]}" missing=() st=missing id
  pkg_block "$log" "$pkg"
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=FAIL
  if [ "$CHECK_NAMES" = 1 ]; then
    for id in ${CELLS[$key]}; do grep -q -- "^--- PASS: ${P}${id}_" "$blk" || missing+=("$id"); done
  fi
  if grep -q -- '--- FAIL: ' "$blk" || grep -q -- "--- SKIP: ${P}" "$blk" || [ ${#missing[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") cellskip=$(grep -c -- "--- SKIP: ${P}" "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
  fi
}
cells_re() { local ids=() id; for id in $1; do ids+=("${P}${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }
unit_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  WT=$WT bash "$RUN" test -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
}

case "${1:-}" in
go)
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- . ':!docs'; git -C "$WT" ls-files --others --exclude-standard -- . ':!docs' ':!.codegraph' ':!.serena')
  if [ ${#touched[@]} -eq 0 ]; then
    [ "$CHECK_NAMES" = 0 ] || stop touched "no touched files since $BASE"
    echo "ok   step=touched none (dry run)"; exit 0
  fi
  gofiles=()
  for f in "${touched[@]}"; do
    ok=0; for a in "${ALLOW[@]}"; do [ "$f" = "$a" ] && ok=1; done
    [ $ok = 1 ] || stop scope "$f is outside the X-SW allowlist; a needed change elsewhere is a design change: report it"
    [[ "$f" == *.go ]] && gofiles+=("$f")
  done
  if [ ${#gofiles[@]} -gt 0 ]; then
    bad=$(cd "$WT" && gofmt -l "${gofiles[@]}" 2>&1)
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  fi
  for kv in "${KEEP[@]}"; do
    f=${kv%%|*}; rest=${kv#*|}; want=${rest%%|*}; l=${rest#*|}
    n=$(grep -F -- "$l" "$WT/$f" | grep -cvE '^[[:space:]]*//')
    [ "$n" = "$want" ] || stop keep "$f must keep exactly $want '$l' (found $n)"
  done
  echo "ok   step=scope+gofmt+keep ${#touched[@]} files"
  ;;
unit)
  go_mounts
  keys=(qd en fr ch is); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    [ -n "${PKGDIR[$k]:-}" ] || stop unit "unknown unit key $k"
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, cells PASS: ${CELLS[$k]}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)') (log $EV/unit_$k.log)"
  done
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  # The restore below runs `git clean -- internal`: an uncommitted new pin file would be deleted (Terra brief r1 F3).
  [ -z "$(git -C "$WT" ls-files --others --exclude-standard -- internal)" ] || stop mutants-clean "untracked files under internal/: commit them first"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT"
  for id in "${!MUT_CELLS[@]}"; do [ -f "$MUT/$id.patch" ] || stop mutants "missing patch $MUT/$id.patch"; done
  go_mounts; bad=0; : > "$EV/mutants.tsv"
  declare -A CTRL=()
  for id in "${!MUT_CELLS[@]}"; do k=${id%%-*}; CTRL[$k]="${CTRL[$k]:-} ${MUT_CELLS[$id]}"; done
  for k in "${!CTRL[@]}"; do
    cells=$(echo ${CTRL[$k]} | tr ' ' '\n' | sort -u | tr '\n' ' '); log="$EV/control_$k.log"; re=$(cells_re "$cells")
    unit_run "$log" "$k" -run "$re"
    pkg_block "$log" "ragflow/${PKGDIR[$k]}"
    for c in $cells; do grep -q -- "^--- PASS: ${P}${c}_" "$log.blk" || stop mutants-control "cell $c does not PASS on HEAD in $k; log $log"; done
    grep -q -- '--- FAIL: ' "$log.blk" && stop mutants-control "a FAIL on HEAD in $k; log $log"
    echo "ok   step=mutants-control $k: $cells"
  done
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; key=${id%%-*}
    [ -n "${MUT_CELLS[$id]:-}" ] && [ -n "${PKGDIR[$key]:-}" ] || { echo -e "$id\tINVALID (not in MUT_CELLS)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    trap 'git -C "$WT" checkout -q -- .; exit 130' INT TERM
    unit_run "$log" "$key" -run "$(cells_re "${MUT_CELLS[$id]}")"
    pkg_block "$log" "ragflow/${PKGDIR[$key]}"
    git -C "$WT" checkout -q -- . && git -C "$WT" clean -fq -- internal && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    trap - INT TERM
    failing=$(grep -o -- "^--- FAIL: ${P}[A-Za-z0-9]*_" "$log.blk" 2>/dev/null | sed "s/--- FAIL: ${P}//; s/_\$//" | sort -u | tr '\n' ' ')
    unkilled=(); for c in ${MUT_CELLS[$id]}; do [[ " $failing " == *" $c "* ]] || unkilled+=("$c"); done
    if [ -z "$failing" ] && ! grep -q -- "^--- PASS: ${P}" "$log.blk" 2>/dev/null; then v="INVALID (no pin ran: build error?)"; bad=1
    elif [ ${#unkilled[@]} -eq 0 ]; then v="KILLED (failing: $failing)"
    elif [ -n "$failing" ]; then v="PARTIAL (failing: $failing; not failing: ${unkilled[*]})"; bad=1
    else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived, is partial or invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed by every listed cell"
  ;;
*) echo "usage: xsw_gate.sh go|unit [qd|en|fr|ch|is]|mutants" >&2; exit 2 ;;
esac
