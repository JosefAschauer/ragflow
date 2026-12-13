#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-650 X7 (rc650_x7_cell_table.md; brief rc650_x7_implementer_brief.md).
# Adapted from x5_gate.sh (whole-package runs, cells, mutant verdicts by cell) and x2b_gate.sh (the wp17run `mysql`
# runner). Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on
# success it prints `ok` lines.
#
#   x7_gate.sh go            scope (file allowlist), integration build tag, gofmt, TSV rows only under service/document/,
#                            the two docEngine lines of document_parse.go that X7 must keep
#   x7_gate.sh unit [sd|en]  WHOLE package, unit tier (no tag): sd = internal/service/document, en = internal/engine;
#                            every listed X7 cell and every cited pin must PASS by name
#   x7_gate.sh it            WHOLE internal/service/document package, tag integration, on a throwaway lab MySQL database
#                            AND lab qdrant-go (one runner: docker/go-lab-mysql-it.sh joins the qdrant-go private
#                            network); X7 integration cells and the cited RC-649 pins R1 R2 F1c R8b must PASS by name
#   x7_gate.sh mutants       every $MUT/*.patch: apply, run the listed cells of its prefix's tier (-run limited to them),
#                            restore; KILLED only when every listed cell fails by name. Prefixes: su = sd unit,
#                            si = sd integration (mysql + qdrant), en = engine unit.
#
# A cell is the part of a test name between `TestRC650` and the first `_` after it: X7P72u for TestRC650X7P72u_<Words>,
# X1P2 for TestRC650X1P2_SiteInventory. Cells may hold t.Run subtests. A SKIP of an X7 cell fails. A cited pin is a
# full test name; it must show `--- PASS: <name> (` and no SKIP line, also when CHECK_NAMES=0 (the base dry run proves
# the env gates open).
#
# Env: WT (worktree), BASE (X7 diff base), EV (evidence dir), MUT (mutant patch dir), CHECK_NAMES (0 = skip X7 cells).
# qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which is
# production's Qdrant). Tenant u7it<run>, conformance prefix ragflow_conformance_<run>; an EXIT trap deletes leftovers
# of this run only.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc650x7}
BASE=${BASE:-2e9478af6f}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc650x7-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the X7 worktree"

# Files X7 may touch (cell table C1-C10 and the pin files); new test files only by these names.
SD=internal/service/document
ALLOW=(
  $SD/document.go $SD/knowledge_compile_status.go $SD/wiki_refresh.go $SD/document_crud.go $SD/document_parse.go
  $SD/fork_document_update.go
  internal/engine/qdrant_integration.go internal/engine/testdata/compile_sites.tsv
  $SD/rc650_x7_test.go $SD/rc650_x7_qdrant_integration_test.go
)
# Lines X7 keeps on docEngine in an allowlisted file (each must occur exactly once outside a comment). The other "stays on docEngine"
# sites live in files outside the allowlist.
KEEP_FILE=$SD/document_parse.go
KEEP_LINES=(
  'result, err := s.docEngine.Search(batchCtx, &enginetypes.SearchRequest{'
  'forkrun.SetVisionDocAvailability(ctx, s.docEngine, kb.TenantID, doc.KbID, doc.ID, status)'
)
declare -A PKGDIR=([sd]=$SD [en]=internal/engine [si]=$SD)
# X7 cells whose PASS line each run must show.
declare -A CELLS=(
  [sd]="X7P72u X7P74o X7P74p X7P74s X7P75o X7P76 X7P76r X7P76b X7P78f X7P79u X7P710e X7P710p X7P711t X7P711 X7P714c"
  [en]="X1P1 X1P2 X1P5"
  [si]="X7P71 X7P72 X7P72d X7P73 X7P74 X7P75 X7P77 X7P78 X7P710 X7P715k")
# Cited pins (full names) that must PASS unchanged, also on the base dry run.
declare -A CITED=(
  [sd]="TestRC649R7DocumentDeleteKeepsItsDocIDDelete TestRC649F1dFenceRunsDetachedAfterTheSweep
        TestRC649N1bClearParseResultsSucceedsWhenOnlyNotifyFails TestUpdateDocumentChunkAvailabilityTogglesFinalProducts
        TestDocumentKnowledgeCompileTypesIncludesUnavailableProducts TestDocumentKnowledgeCompileTypesFromGroups
        TestForkPatchRenameOnQdrant TestForkPatchTwoResetsReleaseOnce TestForkResetStopsWithALostLease
        TestDocumentStatusToggleMirrorsToVisionPoints"
  [en]=""
  [si]="TestRC649R1CleanupOnTheUpstreamChunkStore TestRC649R2CleanupOnTheBoundedEngine
        TestRC649F1cDocumentDeleteFenceOnTheRealConsumer TestRC649R8bCleanupWaitsForTheHeldProductWrite")
declare -A MUT_CELLS=(
  [si-variants-on-source]="X7P71" [si-compiled-delete-on-source]="X7P71"
  [su-no-compile-gate]="X7P72u" [su-source-delete-on-compile]="X7P72u" [su-images-on-compile]="X7P72u"
  [su-sweep-source-only]="X7P74p" [su-sweep-order-swapped]="X7P74o" [su-publish-before-compile-sweep]="X7P74p"
  [su-s2-source-only]="X7P74s" [si-create-compile-store]="X7P72d"
  [si-reset-no-helper]="X7P75" [su-bump2-before-purge]="X7P75o" [su-helper-before-purge]="X7P75o X7P76r" [su-reset-continue-after-error]="X7P76"
  [su-reset-variants-once-per-patch]="X7P76b"
  [si-generated-on-router]="X7P77" [si-toggle-load-view-update-router]="X7P78" [su-revert-router-only]="X7P78f"
  [su-rename-probe-on-compile]="X7P79u" [si-non-fork-both-stores]="X7P710" [su-gate-source-only]="X7P710e"
  [su-stores-by-profile-only]="X7P710p" [su-toggle-swallow-profile-error]="X7P711t" [su-profile-read-after-bump]="X7P711"
  [su-sameengine-plain-eq]="X7P714c" [si-recrouter-no-vision]="X7P715k"
  [en-tsv-row]="X1P2" [en-purger-on-view]="X1P2")
# Tier of a mutant's run by prefix.
declare -A MUT_KEY=([su]=sd [si]=si [en]=en)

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
  if grep -q -- '--- FAIL: ' "$blk" || grep -q -- '--- SKIP: TestRC650X7' "$blk" || [ ${#missing[@]} -gt 0 ] || [ ${#skipped[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} cited_skip=${skipped[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") x7skip=$(grep -c -- '--- SKIP: TestRC650X7' "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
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
# Two run ids, lower-case letters and digits only. U7IT_RUN is 10 long: F1c's fixture writes a user_tenant id of
# tenant+"_"+tenant with tenant "u7it"+run into a 32-character column (MySQL Error 1406 at 12+), and rc649U7ITRun wants
# 8-24. The conformance id is 12-24 long (R2's rule ^ragflow_conformance_([a-z0-9]{12,24})$).
qd_newrun() {
  QRUN="r$(date -u +%d%H%M%S)$((RANDOM % 10))"
  QCONF="c$(date -u +%m%d%H%M%S)$$$RANDOM"; QCONF=${QCONF:0:24}
  QSWEEP+=("$QRUN" "$QCONF")
}
unit_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  WT=$WT bash "$RUN" test -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
}
it_run() { # <log> [-run regex]; mysql runner (throwaway database, lab network) plus the qdrant env of R1/F1c/R2 and X7
  local log=$1; shift
  BUILDER_EXTRA="-e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_$QCONF" \
    WT=$WT bash "$RUN" mysql -v "$@" "./$SD/" > "$log" 2>&1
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
    [ $ok = 1 ] || stop scope "$f is outside the X7 allowlist (cell table); a needed change elsewhere is a design change: report it"
    case "$f" in *_integration_test.go) [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration" ;; esac
    [[ "$f" == *.go ]] && gofiles+=("$f")
  done
  if [ ${#gofiles[@]} -gt 0 ]; then
    bad=$(cd "$WT" && gofmt -l "${gofiles[@]}" 2>&1)
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  fi
  tsvbad=$(git -C "$WT" diff -U0 "$BASE" -- internal/engine/testdata/compile_sites.tsv | grep -E '^[+-]' | grep -vE '^(\+\+\+|---) ' | grep -vE '^[+-]service/document/' || true)
  [ -z "$tsvbad" ] || stop tsv "compile_sites.tsv rows outside service/document/ changed: $(echo "$tsvbad" | head -3 | tr '\n' ' ')"
  for l in "${KEEP_LINES[@]}"; do
    n=$(grep -F -- "$l" "$WT/$KEEP_FILE" | grep -cvE '^[[:space:]]*//')
    [ "$n" = 1 ] || stop keep "$KEEP_FILE must keep exactly one '$l' (found $n): that site stays on docEngine"
  done
  echo "ok   step=scope+gofmt+tsv+keep ${#touched[@]} files"
  ;;
unit)
  go_mounts
  keys=(sd en); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    case "$k" in sd|en) ;; *) stop unit "unknown unit key $k" ;; esac
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, cells PASS: ${CELLS[$k]}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), cited PASS: $(echo ${CITED[$k]} | wc -w) (log $EV/unit_$k.log)"
  done
  ;;
it)
  go_mounts; qd_init; qd_newrun
  it_run "$EV/it_sd.log"
  why=$(pins_check "$EV/it_sd.log" si) || stop it-sd "$why; log $EV/it_sd.log"
  echo "ok   step=it-sd whole package ok (tag integration, mysql + qdrant), cells PASS: ${CELLS[si]}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), cited PASS: $(echo ${CITED[si]} | wc -w), $(grep -c -- '^--- SKIP: ' "$EV/it_sd.log.blk") SKIP (log $EV/it_sd.log)"
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT"
  for id in "${!MUT_CELLS[@]}"; do [ -f "$MUT/$id.patch" ] || stop mutants "missing patch $MUT/$id.patch"; done
  go_mounts; qd_init; bad=0; : > "$EV/mutants.tsv"
  # Control: every cell a mutant names must PASS on the clean HEAD in its tier first, so a broken service (qdrant-go,
  # MySQL) or a flaky cell is a STOP here, never a KILLED verdict below.
  declare -A CTRL=()
  for id in "${!MUT_CELLS[@]}"; do k=${MUT_KEY[${id%%-*}]:-}; [ -n "$k" ] && CTRL[$k]="${CTRL[$k]:-} ${MUT_CELLS[$id]}"; done
  for k in "${!CTRL[@]}"; do
    cells=$(echo ${CTRL[$k]} | tr ' ' '\n' | sort -u | tr '\n' ' '); log="$EV/control_$k.log"; re=$(cells_re "$cells")
    if [ "$k" = si ]; then qd_newrun; it_run "$log" -run "$re"; else unit_run "$log" "$k" -run "$re"; fi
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
    if [ "$key" = si ]; then qd_newrun; it_run "$log" -run "$re"; else unit_run "$log" "$key" -run "$re"; fi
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
*) echo "usage: x7_gate.sh go|unit [sd|en]|it|mutants" >&2; exit 2 ;;
esac
