#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-650 X5 (rc650_x5_cell_table.md; brief rc650_x5_implementer_brief.md).
# Adapted from x9_gate.sh (whole-package runs) and x4_gate.sh (one ingestion/task qdrant tier). Each subcommand stops
# at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success it prints `ok` lines.
#
#   x5_gate.sh go             scope (file allowlist below), integration build tag on *_integration_test.go, gofmt
#   x5_gate.sh unit [key]     WHOLE package, unit tier (no tag): tk sv kc en; every pin the key lists must PASS
#   x5_gate.sh qdrant         WHOLE internal/ingestion/task package, tag integration on qdrant-go; P52 P53 must PASS
#   x5_gate.sh mutants        every $MUT/*.patch: apply, run the pins of its prefix's package (-run limited to the
#                             listed cells' tests), restore; KILLED only when every listed cell fails by name.
#
# A cell is the part of a test name between `TestRC650` and the first `_` after it: X5P54 for TestRC650X5P54_<Words>,
# X1P2 for TestRC650X1P2_SiteInventory. Cells may hold t.Run subtests. A SKIP of an X5 pin fails.
#
# Env: WT (worktree), BASE (X5 diff base), EV (evidence dir), MUT (mutant patch dir).
# qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which
# is production's Qdrant). Tenant u7it<run>; an EXIT trap deletes leftovers of this run only.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc650x5}
BASE=${BASE:-3c53e14a40}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc650x5-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the X5 worktree"

# Files X5 may touch (cell table "Production changes" C1-C7 and the pin files); new test files only by these names.
ALLOW=(
  internal/ingestion/task/pipeline_executor.go
  internal/ingestion/task/fork_compile_run.go
  internal/ingestion/service/fork_document.go
  internal/ingestion/service/ingestion_service.go
  internal/ingestion/component/knowledge_compiler/component.go
  internal/engine/testdata/compile_sites.tsv
  internal/ingestion/task/rc650_x5_test.go
  internal/ingestion/task/rc650_x5_qdrant_integration_test.go
  internal/ingestion/service/rc650_x5_test.go
  internal/ingestion/component/knowledge_compiler/rc650_x5_test.go
)
declare -A PKGDIR=([tk]=internal/ingestion/task [sv]=internal/ingestion/service
  [kc]=internal/ingestion/component/knowledge_compiler [en]=internal/engine [tq]=internal/ingestion/task)
# Pins whose PASS line each run must show (cells).
declare -A UNIT_PINS=([tk]="X5P51 X5P54 X5P513 X5P514" [sv]="X5P55 X5P59 X5P511" [kc]="X5P512" [en]="X1P2")
declare -A QD_PINS=([tq]="X5P52 X5P53")
UNIT_KEYS=(tk sv kc en); QD_KEYS=(tq)
# Named skips in the whole-package integration run (filled by the lead's base dry run; empty = none needed).
declare -A QD_SKIP=()
declare -A MUT_CELLS=(
  [tk-no-source-filter]="X5P54" [tk-record-after-insert]="X5P54" [tk-stale-early]="X5P54"
  [tk-map-key-unrecorded]="X5P54" [tk-wiki-incremental]="X5P54" [tk-one-state-check]="X5P54"
  [tk-f2-swallowed]="X5P54" [tk-step7-deletes]="X5P54"
  [tk-not-bound-engine]="X5P51" [tk-lang-dropped]="X5P513" [tk-stale-set-changed]="X5P514"
  [kc-mode-casefold]="X5P512" [kc-mode-over-plan]="X5P512"
  [sv-no-fence]="X5P59" [sv-fence-leaselost]="X5P59" [sv-slot-unconditional-delete]="X5P59" [sv-slot-create-keeps-old]="X5P59"
  [sv-no-reset]="X5P59" [sv-a3-no-discard]="X5P59 X5P511" [sv-a5-no-discard]="X5P59 X5P511"
  [sv-k11-after-publish]="X5P59" [sv-k11-no-fence]="X5P59" [sv-slot-before-claim]="X5P511"
  [sv-f1-no-discard]="X5P55 X5P511" [sv-no-slot-compiles]="X5P55" [sv-no-variants]="X5P55"
  [en-tsv-row]="X1P2" [en-compile-on-source]="X1P2"
  [tq-no-hidden]="X5P52" [tq-insert-on-source]="X5P52 X5P53"
  [sv-done-keeps-newids]="X5P59" [sv-slot-root-ctx]="X5P59" [sv-discard-no-detach]="X5P59"
  [tk-delete-first-page]="X5P54"
  [sv-slot-root-child]="X5P59" [sv-stale-no-detach]="X5P59" [tk-delete-no-dataset]="X5P54"
  [tk-structure-not-canonical]="X5P54" [tq-no-available-default]="X5P53")
# Tier of a mutant's package run: tq = integration (qdrant), the rest unit.
declare -A MUT_TIER=([tk]=unit [sv]=unit [kc]=unit [en]=unit [tq]=qdrant)

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
pkg_block() { awk -v n="$2" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <key> <cells>
  local log=$1 key=$2 cells=$3 pkg="ragflow/${PKGDIR[$2]}" missing=() st=missing id
  pkg_block "$log" "$pkg"
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=FAIL
  if [ "$CHECK_NAMES" = 1 ]; then
    for id in $cells; do grep -q -- "^--- PASS: TestRC650${id}_" "$blk" || missing+=("$id"); done
  fi
  if grep -q -- '--- FAIL: ' "$blk" || grep -q -- '--- SKIP: TestRC650X5' "$blk" || [ ${#missing[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") x5skip=$(grep -c -- '--- SKIP: TestRC650X5' "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
  fi
}
cells_re() { local ids=() id; for id in $1; do ids+=("TestRC650${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }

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
    [ $ok = 1 ] || stop scope "$f is outside the X5 allowlist (cell table); a needed change elsewhere is a design change: report it"
    case "$f" in *_integration_test.go) [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration" ;; esac
    [[ "$f" == *.go ]] && gofiles+=("$f")
  done
  if [ ${#gofiles[@]} -gt 0 ]; then
    bad=$(cd "$WT" && gofmt -l "${gofiles[@]}" 2>&1)
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  fi
  echo "ok   step=scope+gofmt ${#touched[@]} files"
  ;;
unit)
  go_mounts
  keys=("${UNIT_KEYS[@]}"); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    [ -n "${UNIT_PINS[$k]+x}" ] || stop unit "unknown unit key $k"
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k" "${UNIT_PINS[$k]}") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, pins PASS: ${UNIT_PINS[$k]} (log $EV/unit_$k.log)"
  done
  ;;
qdrant)
  go_mounts; qd_init
  for k in "${QD_KEYS[@]}"; do
    qd_newrun
    if [ -n "${QD_SKIP[$k]:-}" ]; then qd_run "$EV/qdrant_$k.log" "$k" -skip "${QD_SKIP[$k]}"; else qd_run "$EV/qdrant_$k.log" "$k"; fi
    why=$(pins_check "$EV/qdrant_$k.log" "$k" "${QD_PINS[$k]}") || stop "qdrant-$k" "$why; log $EV/qdrant_$k.log"
    echo "ok   step=qdrant-$k whole package ok (tag integration), pins PASS: ${QD_PINS[$k]}, $(grep -c -- '^--- SKIP: ' "$EV/qdrant_$k.log.blk") SKIP (log $EV/qdrant_$k.log)"
  done
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT"
  for id in "${!MUT_CELLS[@]}"; do [ -f "$MUT/$id.patch" ] || stop mutants "missing patch $MUT/$id.patch"; done
  go_mounts; qd_init; bad=0; : > "$EV/mutants.tsv"
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; key=${id%%-*}
    [ -n "${MUT_CELLS[$id]:-}" ] && [ -n "${MUT_TIER[$key]:-}" ] || { echo -e "$id\tINVALID (not in MUT_CELLS)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    trap 'git -C "$WT" checkout -q -- .; exit 130' INT TERM
    re=$(cells_re "${MUT_CELLS[$id]}")
    if [ "${MUT_TIER[$key]}" = qdrant ]; then qd_newrun; qd_run "$log" "$key" -run "$re"; else unit_run "$log" "$key" -run "$re"; fi
    rc=$?; pkg_block "$log" "ragflow/${PKGDIR[$key]}"
    git -C "$WT" checkout -q -- . && git -C "$WT" clean -fq -- internal && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    trap - INT TERM
    failing=$(grep -o -- '^--- FAIL: TestRC650[A-Za-z0-9]*_' "$log.blk" 2>/dev/null | sed 's/--- FAIL: TestRC650//; s/_$//' | sort -u | tr '\n' ' ')
    unkilled=(); for c in ${MUT_CELLS[$id]}; do [[ " $failing " == *" $c "* ]] || unkilled+=("$c"); done
    if [ -z "$failing" ] && ! grep -q -- '^--- PASS: TestRC650' "$log.blk" 2>/dev/null; then v="INVALID (no pin ran: build error?)"; bad=1
    elif [ ${#unkilled[@]} -eq 0 ]; then v="KILLED (failing: $failing)"
    elif [ -n "$failing" ]; then v="PARTIAL (failing: $failing; not failing: ${unkilled[*]})"; bad=1
    else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived, is partial or invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed by every listed cell"
  ;;
*) echo "usage: x5_gate.sh go|unit [tk|sv|kc|en]|qdrant|mutants" >&2; exit 2 ;;
esac
