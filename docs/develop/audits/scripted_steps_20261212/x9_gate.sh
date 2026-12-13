#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-650 X9 (rc650_x9_cell_table.md; brief rc650_x9_implementer_brief.md).
# Adapted from x1b_gate.sh. Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus
# the log path; on success it prints `ok` lines only.
#
#   x9_gate.sh go             scope (file allowlist below), gofmt
#   x9_gate.sh unit [key]     WHOLE package, unit tier (no tag): nl ar at en nv; every pin the key lists must PASS
#   x9_gate.sh qdrant [key]   WHOLE package, tag integration on qdrant-go: da nl aq ws (QD_SKIP names ES-only tests); every pin the key lists must PASS
#   x9_gate.sh mutants        every $MUT/*.patch: apply, run the pins of its prefix's package (-run limited to the
#                             listed cells' tests), restore; KILLED only when every listed cell fails by name.
#
# Whole packages, not -run limited (lead 13r): the X1 gates ran named pins only and missed P14 going red.
# A cell is the part of a test name between `TestRC650` and the first `_` after it: X9P91 for TestRC650X9P91_<Words>,
# X1P2 for TestRC650X1P2_SiteInventory, so cited pins of earlier units can be cells.
#
# Env: WT (worktree), BASE (X9 diff base), EV (evidence dir), MUT (mutant patch dir).
# qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which
# is production's Qdrant). Tenant u7it<run>; an EXIT trap deletes leftovers of this run only.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc650x9}
BASE=${BASE:-968aa94193}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc650x9-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the X9 worktree"

# Files X9 may touch (cell table "Production changes" and "Pins"); new test files only by these exact names.
ALLOW=(
  internal/service/nlp/datasetnav.go
  internal/agentic_rag/tool_navigate_structure.go
  internal/agentic_rag/tool_navigate_tree.go
  internal/service/datasetartifact/structure_graph.go
  internal/engine/testdata/compile_sites.tsv
  internal/service/datasetartifact/rc644_structure_qdrant_integration_test.go
  internal/service/datasetartifact/rc650_x9_qdrant_integration_test.go
  internal/service/nlp/rc650_x9_test.go
  internal/agentic_rag/rc650_x9_test.go
  internal/agentic_rag/rc650_x9_qdrant_integration_test.go
  internal/service/wikisearch/rc650_x9_qdrant_integration_test.go
  internal/service/nav/rc650_x9_test.go
)
declare -A PKGDIR=([nl]=internal/service/nlp [ar]=internal/agentic_rag [at]=internal/agent/tool [en]=internal/engine
  [da]=internal/service/datasetartifact [aq]=internal/agentic_rag [ws]=internal/service/wikisearch [nv]=internal/service/nav)
# Pins whose PASS line each run must show (cells). Unit-tier keys and integration-tier keys are separate lists.
declare -A UNIT_PINS=([nl]="X9P94a X9P94b X9P94c X9P94d" [ar]="X9P97a X9P97c" [at]="" [en]="X1P2" [nv]="X9P93n")
declare -A QD_PINS=([da]="X9P91 X9P92 X9P95a X9P95b X9P96 X1BD7 X1BD11" [nl]="X1BA54a X1BA54b X1BA54c" [aq]="X9P93c" [ws]="X9P93w")
# Named skips in whole-package integration runs: these tests need Elasticsearch, which a qdrant-go run does not have
# (lead run 13r at base: connection refused on :1200). Pre-existing, environmental.
declare -A QD_SKIP=([nl]="^TestDatasetNav_AvailableIntZero_Isolation\$" [aq]="^TestFetchScopedIgnoreAbove_ES\$")
# Cited pins outside the TestRC650 prefix: full test names that must PASS in the unit run of their key.
declare -A UNIT_CITED=([at]="TestDatasetNavigationIsRefusedBeforeTheNavSearch")
UNIT_KEYS=(nl ar at en nv); QD_KEYS=(da nl aq ws)
declare -A MUT_CELLS=(
  [nl-search-noguard]="X9P94a" [nl-search-wrongerr]="X9P94a" [nl-search-late]="X9P94a"
  [nl-search-always]="X9P94b" [nl-summ-noguard]="X9P94c"
  [ar-noguard]="X9P97a" [ar-late]="X9P97a"
  [da-order-nofork]="X9P91 X9P95a" [da-order-nilerr]="X9P95a" [da-order-otherkb]="X9P95a" [da-order-zero]="X9P95a"
  [en-tsv-row]="X1P2"
  [ws-router-store]="X9P93w" [aq-router-store]="X9P93c" [en-wiki-view]="X1P2" [en-agentic-view]="X1P2"
  [nv-route-swallow]="X9P93n" [ar-tree-noguard]="X9P97c")
# Tier of a mutant's package run: da = integration (qdrant), the rest unit.
declare -A MUT_TIER=([nl]=unit [ar]=unit [en]=unit [nv]=unit [da]=qdrant [aq]=qdrant [ws]=qdrant)

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
pkg_block() { awk -v n="$2" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <key> <cells> [cited full names]
  local log=$1 key=$2 cells=$3 cited=${4:-} pkg="ragflow/${PKGDIR[$2]}" missing=() st=missing id
  pkg_block "$log" "$pkg"
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=FAIL
  if [ "$CHECK_NAMES" = 1 ]; then
    for id in $cells; do grep -q -- "^--- PASS: TestRC650${id}_" "$blk" || missing+=("$id"); done
    for id in $cited; do grep -q -- "^--- PASS: ${id}\b" "$blk" || missing+=("$id"); done
  fi
  # A SKIP of an X9 pin fails (a pin that skips proves nothing); other packages' skips are reported, not failed.
  if grep -q -- '--- FAIL: ' "$blk" || grep -q -- '--- SKIP: TestRC650X9' "$blk" || [ ${#missing[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") x9skip=$(grep -c -- '--- SKIP: TestRC650X9' "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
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
    [ $ok = 1 ] || stop scope "$f is outside the X9 allowlist (cell table); a needed change elsewhere is a design change: report it"
    case "$f" in *_integration_test.go) [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration" ;; esac
    [[ "$f" == *.go ]] && gofiles+=("$f")
  done
  # rc644 file (Terra r1 F6): the worktree file must equal the base file minus the P14 block, i.e. from its leading
  # "// P14:" comment line through the closing "}" of TestRC644P14ForkProfileDatasetRefusedByName and one blank line.
  R=internal/service/datasetartifact/rc644_structure_qdrant_integration_test.go
  if printf '%s\n' "${touched[@]}" | grep -qx "$R"; then
    want=$(git -C "$WT" show "$BASE:$R" | awk '/^\/\/ P14:/{skip=1} skip&&/^}$/{skip=2;next} skip==2&&/^$/{skip=0;next} skip==2{skip=0} !skip{print}')
    [ "$want" = "$(cat "$WT/$R")" ] || stop scope "$R: the only allowed change is removing the P14 block (comment + function)"
  fi
  bad=$(cd "$WT" && gofmt -l "${gofiles[@]}" 2>&1)
  [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  echo "ok   step=scope+gofmt ${#touched[@]} files"
  ;;
unit)
  go_mounts
  keys=("${UNIT_KEYS[@]}"); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    [ -n "${UNIT_PINS[$k]+x}" ] || stop unit "unknown unit key $k"
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k" "${UNIT_PINS[$k]}" "${UNIT_CITED[$k]:-}") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, pins PASS: ${UNIT_PINS[$k]} ${UNIT_CITED[$k]:-} (log $EV/unit_$k.log)"
  done
  ;;
qdrant)
  go_mounts; qd_init
  keys=("${QD_KEYS[@]}"); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    [ -n "${QD_PINS[$k]+x}" ] || stop qdrant "unknown qdrant key $k"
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
*) echo "usage: x9_gate.sh go|unit [nl|ar|at|en|nv]|qdrant [da|nl|aq|ws]|mutants" >&2; exit 2 ;;
esac
