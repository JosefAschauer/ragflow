#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-649 U7d (design audits/rc649_u7_design_20261214.md B4/B5/B7;
# brief audits/rc649_u7d_implementer_brief.md). Adapted from u7c_gate.sh (whole-package runs, cells, cited tests,
# mutant verdicts by cell); the integration tier is the wp17run `mysql` runner (throwaway lab MySQL database) with the
# lab qdrant-go env of x7_gate.sh, so the Qdrant-backed re-maps (P72d, P73, P74) and F1c/R1 run instead of skipping.
# qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which is
# production's Qdrant); an EXIT trap deletes this run's leftovers only.
# Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success
# it prints `ok` lines.
#
#   u7d_gate.sh go             scope (file allowlist), integration build tag, gofmt
#   u7d_gate.sh unit [key]     WHOLE package, unit tier. Cell keys: du internal/service/document,
#                              kcu internal/ingestion/knowledge_compile
#   u7d_gate.sh it [key]       WHOLE package, tag integration, mysql runner + lab qdrant-go env. Key: di
#                              internal/service/document
#   u7d_gate.sh mutants        every $MUT/<key>-u7d-<name>.patch: apply, run the listed cells in its key's tier,
#                              restore; KILLED only when every listed cell fails by name
#
# A cell is the part of a test name between `TestRC649U7d` and the first `_` after it (D4a for
# TestRC649U7dD4a_RowTxAppendFailsOnce). Every cell of a run key must PASS by name; a SKIP of a TestRC649U7d test
# fails. A cited test must show `--- PASS: <name> (` and no SKIP, also when CHECK_NAMES=0.
#
# Env: WT, BASE, EV, MUT, CHECK_NAMES (0 = skip U7d cells; the base dry run).
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-u7}
BASE=${BASE:-d918ad8d5a}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/u7d-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
PFX=TestRC649U7d
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the U7 worktree"

# Files U7d may touch (glob patterns, matched with bash `case`). Everything else stays unchanged: a needed change
# there is a design change. The test files after the pin globs are the named re-maps (brief, "Re-maps").
ALLOW=(
  internal/service/document/document_crud.go internal/service/document/sync_document.go
  'internal/service/document/rc649_u7d_*_test.go' 'internal/ingestion/knowledge_compile/rc649_u7d_*_test.go'
  internal/service/document/rc649_cleanup_test.go internal/service/document/rc650_x7_test.go
  internal/service/document/rc650_x7_qdrant_integration_test.go internal/service/document/document_test.go
  internal/service/document/document_delete_order_test.go internal/service/document/fork_snapshot_test.go
  internal/service/document/cleanup_file_key_test.go
)
declare -A PKGDIR=(
  [du]=internal/service/document [kcu]=internal/ingestion/knowledge_compile [di]=internal/service/document)
# Cells per key (brief, "Cells").
declare -A CELLS=(
  [du]="D1 D2 D2n D4a D4b D4c D4d D4e D5 D6 D7 D8 D9 D12 L1d"
  [kcu]="D3 D3l"
  [di]="D10m")
declare -A CITED=(
  [du]="TestRC649R7DocumentDeleteKeepsItsDocIDDelete TestRC649F1aDocumentDeleteOrder TestRC649F1bDocumentDeleteFailureStates TestRC649F1dFenceRunsDetachedAfterTheSweep TestRC650X7P74o_RouterSweepsFirst TestRC650X7P74p_CompileSweepFailureKeepsTheVariants TestRC650X7P74s_FinalSweepCoversTheCompileStore TestRC650X7P710p_OneStorePerPassOnASingleEngine TestRC650X7P711_StoreSetFailsBeforeBump1 TestInsertAndDeleteDocumentFollowTheL18LockOrder TestDeleteDocRecordDropsTheMappingsFirst TestRC649R8dCleanupOrder TestRC649R3CompiledDeleteFailureAfterPublishThenRetry"
  [kcu]="TestRC649R6RetractionDeletesNoDocumentRows"
  [di]="TestRC650X7P72d_NoCompileStoreIsCreated TestRC650X7P73_DeleteClearsBothStores TestRC650X7P74_RemoveKeepFileClearsBothStores TestRC649F1cDocumentDeleteFenceOnTheRealConsumer TestRC649R1CleanupOnTheUpstreamChunkStore")
# Pre-existing failures tolerated by exact name and message (register entry). Any other FAIL, or the same test
# failing with another message, still stops the gate. Base dry run: see the brief, "Dry run".
declare -A KNOWN_FAIL=()
# One mutant per clause: <key>-u7d-<name> -> the cells that must fail.
declare -A MUT_CELLS=(
  [du-u7d-publish-in-engine-data]="D1"
  [du-u7d-append-after-commit]="D4a"
  [du-u7d-append-error-swallowed]="D4a"
  [du-u7d-scoped-rule-kept]="D2"
  [du-u7d-nil-engine-no-event]="D2n"
  [du-u7d-row-created]="D7"
  [du-u7d-append-in-fork-branch]="D6"
  [du-u7d-append-without-row-check]="D9"
  [du-u7d-kc-before-document]="L1d"
  [du-u7d-notify-dropped]="D12"
  [du-u7d-no-besteffort-fence]="D4c"
  [du-u7d-no-besteffort-metadata]="D4b"
  [du-u7d-no-besteffort-full-rowtx]="D4a"
  [du-u7d-no-besteffort-keep-rowtx]="D4a"
  [du-u7d-besteffort-pre-sweep]="D4e"
  [du-u7d-besteffort-store-set]="D4e"
  [du-u7d-besteffort-request-ctx]="D8"
  [du-u7d-besteffort-unbounded]="D8"
  [du-u7d-besteffort-error-returned]="D4d"
  [du-u7d-rollback-add-event]="D5"
  [du-u7d-rollback-sync-event]="D5"
  [di-u7d-kc-before-document]="D10m"
  [kcu-u7d-unscoped-skips-retraction]="D3")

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
      case "$c" in "ragflow_u7it${p}"*|"chunks_ragflow_u7it${p}"*|"ragflow_conformance_${p}"*|*"_u7it${p}"*)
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
# Two run ids per it run (x7_gate.sh): U7IT_RUN 10 long (F1c's user_tenant id limit), conformance id 12-24 long.
qd_newrun() {
  QRUN="r$(date -u +%d%H%M%S)$((RANDOM % 10))"
  QCONF="c$(date -u +%m%d%H%M%S)$$$RANDOM"; QCONF=${QCONF:0:24}
  QSWEEP+=("$QRUN" "$QCONF")
}
it_run() { # <log> <key> [-run regex]; mysql runner plus the qdrant env of P72d/P73/P74, F1c and R1
  local log=$1 key=$2; shift 2
  qd_init; qd_newrun
  BUILDER_EXTRA="-e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_$QCONF" \
    WT=$WT bash "$RUN" mysql -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
  local rc=$?; echo "RUNNER-EXIT=$rc" >> "$log"; return $rc
}
# A runner exit other than 0 or 1 (1 = a test failed, judged by pins_check) is an environment failure.
runner_ok() { local rc; rc=$(grep -o 'RUNNER-EXIT=[0-9]*' "$1" | tail -1 | cut -d= -f2); [ "${rc:-0}" -le 1 ]; }
is_it() { case "$1" in di) return 0 ;; esac; return 1; }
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
    allowed "$f" || stop scope "$f is outside the U7d allowlist; a needed change elsewhere is a design change: report it"
    case "$f" in *_integration_test.go) [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration" ;; esac
    [[ "$f" == *.go ]] && gofiles+=("$f")
  done
  if [ ${#gofiles[@]} -gt 0 ]; then
    present=(); for f in "${gofiles[@]}"; do [ -e "$WT/$f" ] && present+=("$f"); done
    bad=$( [ ${#present[@]} -eq 0 ] || (cd "$WT" && gofmt -l "${present[@]}" 2>&1))
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  fi
  [ ${#touched[@]} -eq 0 ] || echo "ok   step=scope+gofmt ${#touched[@]} files"
  ;;
unit)
  go_mounts
  keys=(du kcu); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    case "$k" in du|kcu) ;; *) stop unit "unknown unit key $k" ;; esac
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, cells PASS: ${CELLS[$k]:-none}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), cited PASS: $(echo ${CITED[$k]} | wc -w) (log $EV/unit_$k.log)"
  done
  ;;
it)
  go_mounts
  keys=(di); [ -n "${2:-}" ] && keys=("$2")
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
*) echo "usage: u7d_gate.sh go|unit [du|kcu]|it [di]|mutants" >&2; exit 2 ;;
esac
