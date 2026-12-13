#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-650 X1b (rc650_x1b_cell_table.md; brief
# rc650_x1b_implementer_brief.md). Pins only, integration tier on the lab's qdrant-go, one package per run. Adapted from
# x4_gate.sh. Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path;
# on success it prints `ok` lines only.
#
#   x1b_gate.sh go             gofmt and the scope check on touched Go files (every touched file is a new
#                              *_integration_test.go with `//go:build integration` in one of the five packages)
#   x1b_gate.sh qdrant [key]   the integration tier of each package (or only <key>: kc tk da nl en), -run limited to
#                              its pins; every pin id of the package must print `--- PASS` (a SKIP fails)
#   x1b_gate.sh mutants        every $MUT/*.patch: apply, run the pins of the package its prefix names, restore; then
#                              the kill rule: every cell the mutant lists (MUT_CELLS below) must be among its FAIL lines.
#                              Table KILLED / PARTIAL / SURVIVED / INVALID
#
# Pin naming (binding): every pin is a test function TestRC650X1B<id>_<Words>; ids are the cell ids of the table
# (A2 ... D11, A54a/A54b/A54c, P16). Cells may have t.Run subtests; the kill rule reads the top-level name.
#
# Env: WT (worktree), BASE (X1b diff base), EV (evidence dir), MUT (mutant patch dir).
# qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which
# is production's Qdrant). Tenant u7it<run>; an EXIT trap deletes leftovers of this run only (collections starting with
# ragflow_u7it<run> or chunks_ragflow_u7it<run>).
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc650x1b}
BASE=${BASE:-c5ce6f8265}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc650x1b-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the X1b worktree"

declare -A PKGDIR=([kc]=internal/ingestion/knowledge_compile [tk]=internal/ingestion/task
  [da]=internal/service/datasetartifact [nl]=internal/service/nlp [en]=internal/engine)
declare -A PINS=([kc]="A2 A12 A16 A25 A28 A30 A36 A37" [tk]="B4" [da]="D7 D11" [nl]="A54a A54b A54c" [en]="P16")
KEYS=(kc tk da nl en)
declare -A MUT_CELLS=(
  [kc-view-search]="A2 A25 A30 A36" [kc-view-getchunk]="A25 A37" [kc-view-delete]="A12 A28 A30 A36"
  [kc-view-exists]="A16"
  [nl-e8-nowrap]="A54a A54b A54c" [nl-view-delete]="A54a A54b A54c"
  [tk-e5-swap]="B4" [tk-view-delete]="B4"
  [da-d7-get]="D7" [da-view-getchunk]="D7" [da-d11-get]="D11" [da-view-delete]="D11"
  [en-view-insert]="P16" [en-view-create]="P16")

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
# build.sh may run further suites after the named package; the verdict reads only that package's block (<log>.blk).
pkg_block() { awk -v n="$2" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <key>: 0 only if the block ends in ok, has no FAIL line, and every pin id has a PASS line
  local log=$1 key=$2 pkg="ragflow/${PKGDIR[$2]}" missing=() st=missing id
  pkg_block "$log" "$pkg"
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=FAIL
  if [ "$CHECK_NAMES" = 1 ]; then for id in ${PINS[$key]}; do grep -q -- "^--- PASS: TestRC650X1B${id}_" "$blk" || missing+=("$id"); done; fi
  # Any SKIP line fails, subtests included (Terra r1 F2): a skipped subtest leaves its parent at --- PASS.
  if grep -q -- '--- FAIL: ' "$blk" || grep -q -- '--- SKIP: ' "$blk" || [ ${#missing[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") skip=$(grep -c -- '^--- SKIP: ' "$blk")"; return 1
  fi
}
pins_re() { local ids=() id; for id in ${PINS[$1]}; do ids+=("TestRC650X1B${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }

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
qd_pins_run() { # <log> <key>
  GO_LAB_TEST_NETWORK=$QNET BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration -e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN" \
    WT=$WT bash "$RUN" test -v -run "$(pins_re "$2")" "./${PKGDIR[$2]}/" > "$1" 2>&1
  pins_check "$1" "$2"
}

case "${1:-}" in
go)
  # Every touched file outside docs/ (Terra r1 F5); docs/ moves with the lead's spike commits the worktree fast-forwards to.
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- . ':!docs'; git -C "$WT" ls-files --others --exclude-standard -- . ':!docs' ':!.codegraph' ':!.serena')
  if [ ${#touched[@]} -eq 0 ]; then
    [ "$CHECK_NAMES" = 0 ] || stop touched "no touched Go files since $BASE"
    echo "ok   step=touched none (dry run)"; exit 0
  fi
  for f in "${touched[@]}"; do
    in_pkg=0; for k in "${KEYS[@]}"; do [ "$(dirname "$f")" = "${PKGDIR[$k]}" ] && in_pkg=1; done
    [ $in_pkg = 1 ] && [[ "$f" == *_integration_test.go ]] || stop scope "$f is outside scope (only new *_integration_test.go in the five package dirs)"
    git -C "$WT" cat-file -e "$BASE:$f" 2>/dev/null && stop scope "$f existed at $BASE: X1b adds new files only"
    [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration"
  done
  bad=$(cd "$WT" && gofmt -l "${touched[@]}" 2>&1)
  [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  echo "ok   step=scope+gofmt ${#touched[@]} files"
  ;;
qdrant)
  go_mounts; qd_init
  keys=("${KEYS[@]}"); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    [ -n "${PKGDIR[$k]:-}" ] || stop qdrant "unknown package key $k"
    qd_newrun
    why=$(qd_pins_run "$EV/qdrant_$k.log" "$k") || stop "qdrant-$k" "$why; log $EV/qdrant_$k.log"
    if [ "$CHECK_NAMES" = 1 ]; then what="$(echo ${PINS[$k]} | wc -w) pins PASS"; else what="package ok (dry run, names not checked)"; fi
    echo "ok   step=qdrant-$k $what, $(grep -c -- '^--- SKIP: ' "$EV/qdrant_$k.log.blk") SKIP (log $EV/qdrant_$k.log)"
  done
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT"
  for id in "${!MUT_CELLS[@]}"; do [ -f "$MUT/$id.patch" ] || stop mutants "missing patch $MUT/$id.patch"; done
  go_mounts; qd_init; bad=0; : > "$EV/mutants.tsv" # qd_init before any patch is applied (Terra r1 F3)
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; key=${id%%-*}
    [ -n "${MUT_CELLS[$id]:-}" ] && [ -n "${PKGDIR[$key]:-}" ] || { echo -e "$id\tINVALID (not in MUT_CELLS)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    trap 'git -C "$WT" checkout -q -- .; exit 130' INT TERM
    qd_newrun; qd_pins_run "$log" "$key" > /dev/null; rc=$?
    git -C "$WT" checkout -q -- . && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    trap - INT TERM
    failing=$(grep -o -- '^--- FAIL: TestRC650X1B[A-Za-z0-9]*_' "$log.blk" 2>/dev/null | sed 's/--- FAIL: TestRC650X1B//; s/_$//' | sort -u | tr '\n' ' ')
    unkilled=(); for c in ${MUT_CELLS[$id]}; do [[ " $failing " == *" $c "* ]] || unkilled+=("$c"); done
    if [ $rc -ne 0 ] && [ -z "$failing" ]; then v="INVALID (no failing pin: build error?)"; bad=1
    elif [ ${#unkilled[@]} -eq 0 ]; then v="KILLED (failing: $failing)"
    elif [ -n "$failing" ]; then v="PARTIAL (failing: $failing; not failing: ${unkilled[*]})"; bad=1
    else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived, is partial or invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed by every listed cell"
  ;;
*) echo "usage: x1b_gate.sh go|qdrant [kc|tk|da|nl|en]|mutants" >&2; exit 2 ;;
esac
