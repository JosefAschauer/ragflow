#!/usr/bin/env bash
# Scripted-steps: the fixed command list of RC-650 R713 + R714 (cell table audits/rc650_r713_r714_cells_20261214.md).
# Pins only: no production file may change. Adapted from x6_gate.sh. Each subcommand stops at its first failed step
# and prints `STOP step=<name>: <reason>` plus the log path; on success it prints `ok` lines.
#
#   r713_gate.sh go              scope (file allowlist: test files only), integration build tag, gofmt
#   r713_gate.sh unit            WHOLE internal/ingestion/knowledge_compile package, unit tier; R713U1 R713U2 PASS
#   r713_gate.sh qdrant [key]    WHOLE package, tag integration on qdrant-go. Keys: tq internal/ingestion/task
#                                (R713 cells + cited X6P2q, X6P1q), kq internal/ingestion/knowledge_compile (R714 cells
#                                + cited TestRC653S8)
#   r713_gate.sh mutants         control run on HEAD, then every $MUT/*.patch: apply, run its key's cells, restore;
#                                KILLED only when every listed cell fails by name
#
# A cell is the part of a test name between `TestRC650` and the first `_` after it: R713P1 for
# TestRC650R713P1_UnboundNeverCompiled. Cells may hold t.Run subtests. A cited test outside TestRC650 is named in
# CITED and must show `--- PASS: <name> (`.
#
# Env: WT, BASE, EV, MUT, CHECK_NAMES (0 = skip cells; the base dry run).
# qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which
# is production's Qdrant). Tenant u7it<run>; an EXIT trap deletes leftovers of this run only.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-r713}
BASE=${BASE:-359d621123}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc650r713-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
P=TestRC650
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the R713 worktree"

T=internal/ingestion/task
KD=internal/ingestion/knowledge_compile
# Test files only. A production change is the design's EMPTY-BATCH-FAILS: stop and report, do not widen this list.
# rc650_x6_qdrant_integration_test.go may gain a harness option (no compile collection, no profile group); its two
# pins stay cited below.
ALLOW=(
  $T/rc650_r713_qdrant_integration_test.go $T/rc650_x6_qdrant_integration_test.go
  $KD/rc650_r713_test.go $KD/rc650_r714_qdrant_integration_test.go
)
declare -A PKGDIR=([kd]=$KD [tq]=$T [kq]=$KD)
declare -A UNIT_PINS=([kd]="R713U1 R713U2")
declare -A QD_PINS=([tq]="R713P1 R713P2 R713P3 R713P4 R713P5 R713P6 R713K X6P1q X6P2q"
  [kq]="R714C1 R714C2 R714C3 R714C4 R714C5 R714K R714S1 R714S2 R714S3 R714S4")
declare -A CITED=([kq]="TestRC653S8_StatusEventsReconcileOnQdrant")
QD_KEYS=(tq kq)
# Mutant id -> cells that must all fail. Prefix = tier key. The brief's mutant table.
declare -A MUT_CELLS=(
  [kd-no-delete]="R713U1" [kd-error-deletes]="R713U2"
  [tq-view-is-router]="R713P1 R713P2 R713P3 R713P4 R713P5 R713P6"
  [tq-onstore-false]="R713P1 R713P2 R713P3 R713P4 R713P5 R713P6"
  [tq-no-publish]="R713P1 R713P4"
  [kq-onstore-false]="R714C1 R714C2 R714C3 R714C4 R714C5 R714S1 R714S2 R714S3 R714S4"
  [kq-status-ignored]="R714S3 R714S4")
declare -A MUT_TIER=([kd]=unit [tq]=qdrant [kq]=qdrant)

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
  for id in ${CITED[$key]:-}; do grep -q -- "^--- PASS: ${id} (" "$blk" || missing+=("$id"); done
  if grep -q -- '--- FAIL: ' "$blk" || grep -qE -- "--- SKIP: ${P}(R713|R714|X6)" "$blk" || [ ${#missing[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") rskip=$(grep -cE -- "--- SKIP: ${P}(R713|R714|X6)" "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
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
    [ $ok = 1 ] || stop scope "$f is outside the R713 allowlist (test files only); a production change is EMPTY-BATCH-FAILS: report it"
    case "$f" in *_integration_test.go) [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration" ;; esac
    [[ "$f" == *.go ]] && [ -e "$WT/$f" ] && gofiles+=("$f")
  done
  if [ ${#gofiles[@]} -gt 0 ]; then
    bad=$(cd "$WT" && gofmt -l "${gofiles[@]}" 2>&1)
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  fi
  echo "ok   step=scope+gofmt ${#touched[@]} files"
  ;;
unit)
  go_mounts
  unit_run "$EV/unit_kd.log" kd
  why=$(pins_check "$EV/unit_kd.log" kd "${UNIT_PINS[kd]}") || stop unit-kd "$why; log $EV/unit_kd.log"
  echo "ok   step=unit-kd whole package ok, cells PASS: ${UNIT_PINS[kd]}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)') (log $EV/unit_kd.log)"
  ;;
qdrant)
  go_mounts; qd_init
  keys=("${QD_KEYS[@]}"); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    [ -n "${QD_PINS[$k]+x}" ] || stop qdrant "unknown qdrant key $k"
    qd_newrun
    qd_run "$EV/qdrant_$k.log" "$k"
    why=$(pins_check "$EV/qdrant_$k.log" "$k" "${QD_PINS[$k]}") || stop "qdrant-$k" "$why; log $EV/qdrant_$k.log"
    echo "ok   step=qdrant-$k whole package ok (tag integration), cells PASS: ${QD_PINS[$k]} ${CITED[$k]:-}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), $(grep -c -- '^--- SKIP: ' "$EV/qdrant_$k.log.blk") SKIP (log $EV/qdrant_$k.log)"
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
*) echo "usage: r713_gate.sh go|unit|qdrant [tq|kq]|mutants" >&2; exit 2 ;;
esac
