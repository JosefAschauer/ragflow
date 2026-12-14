#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-650 X8 (brief rc650_x8_implementer_brief.md). Adapted from
# x7_gate.sh (whole-package runs, cells, mutant verdicts by cell, the wp17run `mysql` runner joined to qdrant-go).
# Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success
# it prints `ok` lines.
#
#   x8_gate.sh go                scope (file allowlist), integration build tag, gofmt, TSV rows only for the two X8
#                                files, the lines X8 must keep
#   x8_gate.sh unit [dd|sv|en]   WHOLE package, unit tier: dd = internal/service/dataset, sv = internal/service,
#                                en = internal/engine; every listed X8 cell and every cited pin must PASS by name
#   x8_gate.sh it [di|vi]        WHOLE package, tag integration, through the mysql runner (lab network + qdrant-go
#                                private network): di = internal/service/dataset, vi = internal/service
#   x8_gate.sh mutants           every $MUT/*.patch: apply, run the listed cells of its prefix's tier, restore; KILLED
#                                only when every listed cell fails by name. Prefixes: dd, sv, en (unit), di, vi (it).
#
# A cell is the part of a test name between `TestRC650` and the first `_` after it (X8P81 for TestRC650X8P81_Words).
# A SKIP of an X8 cell fails. A cited pin must show `--- PASS: <name> (` and no SKIP, also when CHECK_NAMES=0.
#
# Env: WT, BASE, EV, MUT, CHECK_NAMES (0 = skip X8 cells; the base dry run). qdrant-go is reached only at its private
# address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which is production's Qdrant). Tenant u7it<run>;
# an EXIT trap deletes leftovers of this run only.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc650x8}
BASE=${BASE:-430f89b305}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc650x8-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the X8 worktree"

DD=internal/service/dataset
SV=internal/service
ALLOW=(
  $DD/crud.go $SV/user_delete.go internal/engine/testdata/compile_sites.tsv $DD/crud_store_drop_test.go
  $DD/rc650_x8_test.go $DD/rc650_x8_qdrant_integration_test.go
  $SV/rc650_x8_test.go $SV/rc650_x8_qdrant_integration_test.go
)
# Lines X8 keeps (file|line): each must occur exactly once outside a comment.
KEEP=(
  "$DD/crud.go|if err := d.stopDatasetIngestionTasks(ctx, kb, datasetNameAndID(kb)); err != nil {"
  "$SV/user_delete.go|if err := docEngine.DropChunkStore(ctx, IndexName(dataset.TenantID), dataset.ID); err != nil {"
  "$SV/user_delete.go|if err := docEngine.DropChunkStore(dropCtx, IndexName(dataset.TenantID), dataset.ID); err != nil {"
)
declare -A PKGDIR=([dd]=$DD [sv]=$SV [en]=internal/engine [di]=$DD [vi]=$SV)
declare -A CELLS=(
  [dd]="X8P83 X8P87 X8P89d"
  [sv]="X8P84u X8P84e X8P85u X8P88s X8P89s"
  [en]="X1P1 X1P2 X1P5"
  [di]="X8P81 X8P81r X8P82 X8P86"
  [vi]="X8P84 X8P84r X8P85")
declare -A CITED=(
  [dd]="TestDeleteDatasetDropsTheUpstreamStoreAgainAfterTheCommit TestDeleteDatasetPostCommitDropFailureIsLogged"
  [sv]="TestDeleteUserDropsUpstreamStoresAgainAfterTheCommit TestDeleteUserDropsBeforeTheProfileRowGoes
        TestDeleteUserDropsOtherTenantDatasetsPerDataset"
  [en]="" [di]="" [vi]="")
declare -A MUT_CELLS=(
  [dd-guard-kept]="X8P87" [dd-precommit-on-router]="X8P87" [dd-swallow-precommit-error]="X8P83"
  [dd-view-on-non-qdrant]="X8P89d" [di-guard-kept]="X8P81" [di-no-postcommit-drop]="X8P81r"
  [sv-no-view-prestage]="X8P84u" [sv-swallow-prestage-view-error]="X8P84e" [sv-no-sameengine]="X8P88s" [sv-view-doc-delete-under-router-gate]="X8P85u" [sv-view-on-non-qdrant]="X8P89s"
  [vi-no-view-doc-delete]="X8P85" [vi-no-postcommit-drop]="X8P84r"
  [en-tsv-row]="X1P2")
declare -A MUT_KEY=([dd]=dd [sv]=sv [en]=en [di]=di [vi]=vi)

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
pkg_block() { awk -v n="$2" '{print} ($1=="ok"||$1=="FAIL") && $2==n {exit}' "$1" > "$1.blk"; }
pins_check() { # <log> <key>
  local log=$1 key=$2 pkg="ragflow/${PKGDIR[$2]}" missing=() skipped=() st=missing id
  pkg_block "$log" "$pkg"
  local blk="$log.blk"
  grep -qE "^ok[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=ok
  grep -qE "^FAIL[[:space:]]+$pkg([[:space:]]|\$)" "$blk" && st=FAIL
  if [ "$CHECK_NAMES" = 1 ]; then
    for id in ${CELLS[$key]}; do grep -q -- "^--- PASS: TestRC650${id}_" "$blk" || missing+=("$id"); done
  fi
  for id in ${CITED[$key]}; do
    grep -q -- "^--- PASS: ${id} (" "$blk" || missing+=("$id")
    grep -q -- "^--- SKIP: ${id} (" "$blk" && skipped+=("$id")
  done
  if grep -q -- '--- FAIL: ' "$blk" || grep -q -- '--- SKIP: TestRC650X8' "$blk" || [ ${#missing[@]} -gt 0 ] || [ ${#skipped[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} cited_skip=${skipped[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") x8skip=$(grep -c -- '--- SKIP: TestRC650X8' "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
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
      case "$c" in "ragflow_u7it${p}"*|"chunks_ragflow_u7it${p}"*|*"_u7it${p}"*)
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
# Run id: lower-case letters and digits, 10 long (rc649U7ITRun wants 8-24; tenant ids stay short).
qd_newrun() { QRUN="r$(date -u +%d%H%M%S)$((RANDOM % 10))"; QSWEEP+=("$QRUN"); }
unit_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  WT=$WT bash "$RUN" test -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
}
it_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  BUILDER_EXTRA="-e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN" WT=$WT bash "$RUN" mysql -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
  local rc=$?; echo "RUNNER-EXIT=$rc" >> "$log"; return $rc
}
# A runner exit other than 0 or 1 (1 = a test failed, judged by pins_check) is an environment failure: the mysql
# runner returns 3 when its cleanup fails (Terra r1 F7).
runner_ok() { local rc; rc=$(grep -o 'RUNNER-EXIT=[0-9]*' "$1" | tail -1 | cut -d= -f2); [ "${rc:-0}" -le 1 ]; }
is_it() { [ "$1" = di ] || [ "$1" = vi ]; }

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
    [ $ok = 1 ] || stop scope "$f is outside the X8 allowlist; a needed change elsewhere is a design change: report it"
    case "$f" in *_integration_test.go) [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration" ;; esac
    [[ "$f" == *.go ]] && gofiles+=("$f")
  done
  if [ ${#gofiles[@]} -gt 0 ]; then
    bad=$(cd "$WT" && gofmt -l "${gofiles[@]}" 2>&1)
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  fi
  tsvbad=$(git -C "$WT" diff -U0 "$BASE" -- internal/engine/testdata/compile_sites.tsv | grep -E '^[+-]' | grep -vE '^(\+\+\+|---) ' | grep -vE '^[+-]service/(dataset/crud\.go|user_delete\.go)::' || true)
  [ -z "$tsvbad" ] || stop tsv "compile_sites.tsv rows outside the two X8 files changed: $(echo "$tsvbad" | head -3 | tr '\n' ' ')"
  for kv in "${KEEP[@]}"; do
    f=${kv%%|*}; l=${kv#*|}
    n=$(grep -F -- "$l" "$WT/$f" | grep -cvE '^[[:space:]]*//')
    [ "$n" = 1 ] || stop keep "$f must keep exactly one '$l' (found $n)"
  done
  echo "ok   step=scope+gofmt+tsv+keep ${#touched[@]} files"
  ;;
unit)
  go_mounts
  keys=(dd sv en); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    case "$k" in dd|sv|en) ;; *) stop unit "unknown unit key $k" ;; esac
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, cells PASS: ${CELLS[$k]}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), cited PASS: $(echo ${CITED[$k]} | wc -w) (log $EV/unit_$k.log)"
  done
  ;;
it)
  go_mounts; qd_init
  keys=(di vi); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    is_it "$k" || stop it "unknown it key $k"
    qd_newrun
    it_run "$EV/it_$k.log" "$k"
    runner_ok "$EV/it_$k.log" || stop "it-$k-runner" "runner exit $(grep -o 'RUNNER-EXIT=[0-9]*' "$EV/it_$k.log" | tail -1); log $EV/it_$k.log"
    why=$(pins_check "$EV/it_$k.log" "$k") || stop "it-$k" "$why; log $EV/it_$k.log"
    echo "ok   step=it-$k whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: ${CELLS[$k]}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), $(grep -c -- '^--- SKIP: ' "$EV/it_$k.log.blk") SKIP (log $EV/it_$k.log)"
  done
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT"
  for id in "${!MUT_CELLS[@]}"; do [ -f "$MUT/$id.patch" ] || stop mutants "missing patch $MUT/$id.patch"; done
  go_mounts; qd_init; bad=0; : > "$EV/mutants.tsv"
  # Control: every cell a mutant names must PASS on the clean HEAD in its tier first.
  declare -A CTRL=()
  for id in "${!MUT_CELLS[@]}"; do k=${MUT_KEY[${id%%-*}]:-}; [ -n "$k" ] && CTRL[$k]="${CTRL[$k]:-} ${MUT_CELLS[$id]}"; done
  for k in "${!CTRL[@]}"; do
    cells=$(echo ${CTRL[$k]} | tr ' ' '\n' | sort -u | tr '\n' ' '); log="$EV/control_$k.log"; re=$(cells_re "$cells")
    if is_it "$k"; then qd_newrun; it_run "$log" "$k" -run "$re"; else unit_run "$log" "$k" -run "$re"; fi
    pkg_block "$log" "ragflow/${PKGDIR[$k]}"
    for c in $cells; do grep -q -- "^--- PASS: TestRC650${c}_" "$log.blk" || stop mutants-control "cell $c does not PASS on HEAD in tier $k; log $log"; done
    grep -q -- '--- FAIL: ' "$log.blk" && stop mutants-control "a FAIL on HEAD in tier $k; log $log"
    echo "ok   step=mutants-control $k: $cells"
  done
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; pre=${id%%-*}; key=${MUT_KEY[$pre]:-}
    [ -n "${MUT_CELLS[$id]:-}" ] && [ -n "$key" ] || { echo -e "$id\tINVALID (not in MUT_CELLS)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    trap 'git -C "$WT" checkout -q -- .; exit 130' INT TERM
    re=$(cells_re "${MUT_CELLS[$id]}")
    if is_it "$key"; then qd_newrun; it_run "$log" "$key" -run "$re"; else unit_run "$log" "$key" -run "$re"; fi
    pkg_block "$log" "ragflow/${PKGDIR[$key]}"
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
*) echo "usage: x8_gate.sh go|unit [dd|sv|en]|it [di|vi]|mutants" >&2; exit 2 ;;
esac
