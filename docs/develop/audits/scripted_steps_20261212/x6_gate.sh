#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-650 X6 (page rc650_x6_fence_design.md revision 3 + main design
# §X6; brief rc650_x6_implementer_brief.md). Adapted from x5_gate.sh (qdrant tier) and xsw_gate.sh (KEEP, untracked
# check before mutants, control run). Each subcommand stops at its first failed step and prints
# `STOP step=<name>: <reason>` plus the log path; on success it prints `ok` lines.
#
#   x6_gate.sh go              scope (file allowlist), integration build tag on *_integration_test.go, gofmt, KEEP
#   x6_gate.sh unit [key]      WHOLE package, unit tier (no tag): tk kw kc kd ch en; every listed cell must PASS by
#                              name, no FAIL, no SKIP of an X6 cell
#   x6_gate.sh qdrant          WHOLE internal/ingestion/task package, tag integration on qdrant-go; X6P1q X6P2q PASS
#   x6_gate.sh mutants         control run on HEAD, then every $MUT/*.patch: apply, run its prefix's cells, restore;
#                              KILLED only when every listed cell fails by name
#
# A cell is the part of a test name between `TestRC650` and the first `_` after it: X6P7b for
# TestRC650X6P7b_Words, X1P2 for TestRC650X1P2_SiteInventory. Cells may hold t.Run subtests.
#
# Env: WT, BASE, EV, MUT, CHECK_NAMES (0 = skip cells; the base dry run).
# qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which
# is production's Qdrant). Tenant u7it<run>; an EXIT trap deletes leftovers of this run only.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc650x6}
BASE=${BASE:-3fe6c9f38e}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc650x6-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
P=TestRC650
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the X6 worktree"

T=internal/ingestion/task
KC=internal/ingestion/component/knowledge_compiler
# Files X6 may touch. fork_compile_run.go (X5) and internal/engine/testdata/compile_sites.tsv are deliberately absent:
# X5's code is unchanged (page step 6), and X6 adds no engine call site (a new site is a design change: report it).
ALLOW=(
  $T/knowledge_compiler_wiring.go $T/wiki_dirty_fork.go $T/pipeline_executor.go
  $KC/component.go $KC/common/deps.go $KC/wiki/wiki.go $KC/wiki/wiki_map_cache.go $KC/wiki/wiki_incremental_state.go
  internal/service/chunk/chunk.go
  $T/rc650_x6_test.go $T/rc650_x6_qdrant_integration_test.go
  $KC/rc650_x6_test.go $KC/wiki/rc650_x6_test.go
  internal/ingestion/knowledge_compile/rc650_x6_test.go internal/service/chunk/rc650_x6_test.go
  # Lead amendment 2026-12-14 (14h): fork mode unset answers on (forkmode.Enabled), so the
  # existing dirty MAP-request test needs the fork profile table (one AutoMigrate entry).
  $T/knowledge_compiler_wiki_reconcile_test.go
)
# Lines X6 keeps (file|count|line): each must occur exactly <count> times outside a comment.
KEEP=(
  "internal/service/chunk/chunk.go|1|s.markWikiDirty(ctx, targetTenantID, doc.KbID, req.DocID, req.ChunkIDs, historyVersion)"
  "internal/service/chunk/chunk.go|1|s.markWikiDirty(ctx, targetTenantID, datasetID, documentID, chunkIDs, historyVersion)"
  "$T/knowledge_compiler_wiring.go|1|knowledge_compile.SetWikiDirtyCompiler(compileDirtyWikiDocument)"
)
declare -A PKGDIR=([tk]=$T [kw]=$KC/wiki [kc]=$KC [kd]=internal/ingestion/knowledge_compile
  [ch]=internal/service/chunk [en]=internal/engine [tq]=$T)
declare -A UNIT_PINS=(
  [tk]="X6P1 X6P3 X6P3w X6P4 X6P5 X6P6 X6P7 X6P7b X6P7c X6P7d X6P7e X6P7f X6P8 X6P9 X6P10a X6P10b X6P10c X6P11a X6P11b X6P11e X6P11f X6P11g X6P11h X6P12 X6P15 X6P16 X6P17 X6P18"
  [kw]="X6P11c" [kc]="X6P11d" [kd]="X6P14" [ch]="X6P13" [en]="X1P2")
declare -A QD_PINS=([tq]="X6P1q X6P2q")
UNIT_KEYS=(tk kw kc kd ch en); QD_KEYS=(tq)
# Named skips in the whole-package integration run (filled by the lead's base dry run; empty = none needed).
declare -A QD_SKIP=()
# Mutant id -> cells that must all fail. Prefix = tier key. The brief's mutant table.
declare -A MUT_CELLS=(
  [tk-no-precheck]="X6P5" [tk-sentinel-swallowed]="X6P5 X6P6" [tk-no-window-lease]="X6P6"
  [tk-no-digest]="X6P7" [tk-reload-before-lease]="X6P7b" [tk-digest-ids-only]="X6P7c" [tk-digest-unordered]="X6P7d"
  [tk-window-parent-ctx]="X6P7e X6P9" [tk-lease-whole-compile]="X6P7f" [tk-release-before-publish]="X6P8"
  [tk-no-window-deadline]="X6P9" [tk-fulldelete-outside-lease]="X6P10a X6P10b" [tk-digest-no-binding]="X6P10c"
  [tk-no-map-compare]="X6P11a X6P11b" [tk-map-compare-before-lease]="X6P11b" [tk-decode-drops-base]="X6P11e"
  [tk-map-compare-first-only]="X6P11h" [tk-map-compare-skip-empty-base]="X6P11f" [tk-map-compare-absent-matches]="X6P11g"
  [tk-no-doc-reread]="X6P12" [tk-digest-no-llm]="X6P15" [tk-moved-not-rechecked]="X6P16"
  [tk-digest-no-status]="X6P17" [tk-digest-no-embedding]="X6P18" [tk-lease-nonfork]="X6P3"
  [tk-no-wiki-filter]="X6P3w" [tk-fork-legacy-params]="X6P3w" [tk-no-incremental]="X6P3w"
  [tk-fork-legacy-loader]="X6P1" [tk-no-publish]="X6P1"
  [kw-base-after-compile]="X6P11c" [kw-absent-not-empty]="X6P11c"
  [kc-no-base-key]="X6P11d"
  [ch-stats-error-no-mark]="X6P13" [ch-stats-error-swallowed]="X6P13"
  [tq-loader-on-compile-store]="X6P1q" [tq-write-on-source]="X6P1q X6P2q")
# Tier of a mutant's package run: tq = integration (qdrant), the rest unit.
declare -A MUT_TIER=([tk]=unit [kw]=unit [kc]=unit [kd]=unit [ch]=unit [en]=unit [tq]=qdrant)

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
pkg_block() { awk -v n="$2" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <key> <cells>
  local log=$1 key=$2 cells=$3 pkg="ragflow/${PKGDIR[$2]}" missing=() st=missing id
  pkg_block "$log" "$pkg"
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=FAIL
  if [ "$CHECK_NAMES" = 1 ]; then
    for id in $cells; do grep -q -- "^--- PASS: ${P}${id}_" "$blk" || missing+=("$id"); done
  fi
  if grep -q -- '--- FAIL: ' "$blk" || grep -q -- "--- SKIP: ${P}X6" "$blk" || [ ${#missing[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") x6skip=$(grep -c -- "--- SKIP: ${P}X6" "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
  fi
}
cells_re() { local ids=() id; for id in $1; do ids+=("${P}${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }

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
      case "$c" in "ragflow_u7it${p}"*|"chunks_ragflow_u7it${p}"*) echo "lab qdrant: deleting leftover $c"; qcurl -X DELETE "$QEP/collections/$c" > /dev/null ;; esac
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
qd_newrun() { QRUN="r$(date -u +%m%d%H%M%S)$$$RANDOM"; QRUN=${QRUN:0:24}; QSWEEP+=("$QRUN"); }
unit_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  WT=$WT bash "$RUN" test -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
}
qd_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  GO_LAB_TEST_NETWORK=$QNET BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration -e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN" \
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
    [ $ok = 1 ] || stop scope "$f is outside the X6 allowlist; a needed change elsewhere is a design change: report it"
    case "$f" in *_integration_test.go) [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration" ;; esac
    [[ "$f" == *.go ]] && [ -e "$WT/$f" ] && gofiles+=("$f")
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
  keys=("${UNIT_KEYS[@]}"); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    [ -n "${UNIT_PINS[$k]+x}" ] || stop unit "unknown unit key $k"
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k" "${UNIT_PINS[$k]}") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, cells PASS: ${UNIT_PINS[$k]}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)') (log $EV/unit_$k.log)"
  done
  ;;
qdrant)
  go_mounts; qd_init
  for k in "${QD_KEYS[@]}"; do
    qd_newrun
    if [ -n "${QD_SKIP[$k]:-}" ]; then qd_run "$EV/qdrant_$k.log" "$k" -skip "${QD_SKIP[$k]}"; else qd_run "$EV/qdrant_$k.log" "$k"; fi
    why=$(pins_check "$EV/qdrant_$k.log" "$k" "${QD_PINS[$k]}") || stop "qdrant-$k" "$why; log $EV/qdrant_$k.log"
    echo "ok   step=qdrant-$k whole package ok (tag integration), cells PASS: ${QD_PINS[$k]}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), $(grep -c -- '^--- SKIP: ' "$EV/qdrant_$k.log.blk") SKIP (log $EV/qdrant_$k.log)"
  done
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  # The restore below runs `git clean -- internal`: an uncommitted new pin file would be deleted.
  [ -z "$(git -C "$WT" ls-files --others --exclude-standard -- internal)" ] || stop mutants-clean "untracked files under internal/: commit them first"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT"
  for id in "${!MUT_CELLS[@]}"; do [ -f "$MUT/$id.patch" ] || stop mutants "missing patch $MUT/$id.patch"; done
  go_mounts; qd_init; bad=0; : > "$EV/mutants.tsv"
  # Control: every cell a mutant names PASSES on HEAD in the same run shape the mutant uses.
  declare -A CTRL=()
  for id in "${!MUT_CELLS[@]}"; do k=${id%%-*}; CTRL[$k]="${CTRL[$k]:-} ${MUT_CELLS[$id]}"; done
  for k in "${!CTRL[@]}"; do
    cells=$(echo ${CTRL[$k]} | tr ' ' '\n' | sort -u | tr '\n' ' '); log="$EV/control_$k.log"; re=$(cells_re "$cells")
    if [ "${MUT_TIER[$k]}" = qdrant ]; then qd_newrun; qd_run "$log" "$k" -run "$re"; else unit_run "$log" "$k" -run "$re"; fi
    pkg_block "$log" "ragflow/${PKGDIR[$k]}"
    for c in $cells; do grep -q -- "^--- PASS: ${P}${c}_" "$log.blk" || stop mutants-control "cell $c does not PASS on HEAD in $k; log $log"; done
    grep -q -- '--- FAIL: ' "$log.blk" && stop mutants-control "a FAIL on HEAD in $k; log $log"
    echo "ok   step=mutants-control $k: $cells"
  done
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; key=${id%%-*}
    [ -n "${MUT_CELLS[$id]:-}" ] && [ -n "${MUT_TIER[$key]:-}" ] || { echo -e "$id\tINVALID (not in MUT_CELLS)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    trap 'git -C "$WT" checkout -q -- .; exit 130' INT TERM
    re=$(cells_re "${MUT_CELLS[$id]}")
    if [ "${MUT_TIER[$key]}" = qdrant ]; then qd_newrun; qd_run "$log" "$key" -run "$re"; else unit_run "$log" "$key" -run "$re"; fi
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
*) echo "usage: x6_gate.sh go|unit [tk|kw|kc|kd|ch|en]|qdrant|mutants" >&2; exit 2 ;;
esac
