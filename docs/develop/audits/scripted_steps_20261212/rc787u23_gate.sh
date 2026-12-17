#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-787 U2 (dataset route) and U3 (user route), run in parallel in
# their own worktrees on U1's commit (plan audits/rc787_kc_delete_fence_20261217/plan.md r2.1 §2.2, §2.3, §2.5, §3;
# briefs rc787_kc_delete_fence_20261217/brief_u2.md and brief_u3.md). Adapted from rc787u1_gate.sh.
# Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success
# it prints `ok` lines.
#
#   U=u2|u3|u5 BASE=<U1 commit> rc787u23_gate.sh go
#                                     scope (file allowlist of the unit), integration build tag, gofmt; lists the
#                                     existing test files changed (each needs a reason in the report)
#   U=… BASE=… rc787u23_gate.sh unit [key]
#                                     WHOLE package, unit tier. Keys: ku knowledge_compile, tu ingestion/task,
#                                     iu ingestion/service, ar internal/ingestion (non-recursive: arch_test),
#                                     su internal/service, du service/document, dsu service/dataset, au internal/admin,
#                                     hu internal/handler, dau internal/dao
#   U=… BASE=… rc787u23_gate.sh it [key]
#                                     WHOLE package, tag integration, through the mysql runner (lab MySQL throwaway
#                                     database + qdrant-go private network). Keys: ki knowledge_compile,
#                                     ti ingestion/task, si internal/service, di service/document, dsi service/dataset
#   U=… BASE=… rc787u23_gate.sh mutants
#                                     every $MUT/<key>-<U>-<name>.patch: apply, run the listed cells in its key's tier,
#                                     restore; KILLED only when every listed cell fails by name
#
# A cell is the part of a test name between `TestRC787` and the first `_` after it (D10cF for
# TestRC787D10cF_FinishedClaimAfterLapse). Every cell of a run key must PASS by name; a SKIP of a TestRC787 test
# fails. A cited test must show `--- PASS: <name> (` and no SKIP.
#
# Env: U (required), BASE (required: U1's final commit), WT, EV, MUT, CHECK_NAMES (0 = skip RC787 cells; the base dry
# run). qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333,
# which is production's Qdrant). Collection names carry u7it<run>; an EXIT trap deletes leftovers of this run only.
set -uo pipefail
stop() { echo "STOP step=$1: $2"; exit 1; }
case "${U:-}" in u2|u3|u5) ;; *) stop env "set U=u2 (dataset route), U=u3 (user route) or U=u5 (both, M0 cross-route cells)" ;; esac
[ -n "${BASE:-}" ] || stop env "set BASE to U1's final commit"
WT=${WT:-/home/jo/rf/ragflow_go-rc787$U}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc787$U-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the RC-787 $U worktree"
git -C "$WT" merge-base --is-ancestor "$BASE" HEAD || stop worktree "BASE $BASE is not an ancestor of $WT HEAD"

# Files the unit may touch (glob patterns, matched with bash `case`). Everything else is a design change: report it.
# U2 and U3 are disjoint: U2 owns the dataset route, U3 the user route. Existing *_test.go files of the listed
# packages may change only for fixtures (tables the routes now read: the kc tables, wiki_document_dirty, file_commit*);
# `go` lists them so the report can give each one its reason.
# The three service/document MySQL tests reach DeleteDatasets on a fresh database (review F1): fixture-only.
ALLOW_U2=(internal/service/dataset/crud.go 'internal/service/dataset/*_test.go'
  internal/service/document/lock_order_mysql_integration_test.go
  internal/service/document/dataset_delete_late_insert_mysql_integration_test.go
  internal/service/document/link_race_mysql_integration_test.go)
# The RC-649 U7e2 race pin's P-A must skip the delete-lease transactions (brief_u3 §F2): fixture-only.
# internal/admin/handler.go: the admin 409 mapping commit (e6e7978e63, RC-777), in the diff once BASE is fdc92b990e.
ALLOW_U3=(internal/service/user_delete.go 'internal/service/*_test.go' 'internal/admin/*_test.go' internal/admin/handler.go
  internal/service/document/rc649_u7e2_user_delete_race_mysql_integration_test.go)
case "$U" in
  u2) ALLOW=("${ALLOW_U2[@]}") ;;
  u3) ALLOW=("${ALLOW_U3[@]}") ;;
  # u5 merges u2 and u3 and adds M0's cross-route cells (m0_shape_table.md §6) and RC-805's X5 (rc805_design.md §6).
  u5) ALLOW=("${ALLOW_U2[@]}" "${ALLOW_U3[@]}" internal/service/document/rc787_cross_route_mysql_integration_test.go) ;;
esac
declare -A PKGDIR=(
  [ku]=internal/ingestion/knowledge_compile [tu]=internal/ingestion/task [iu]=internal/ingestion/service
  [ar]=internal/ingestion [su]=internal/service [du]=internal/service/document [dsu]=internal/service/dataset
  [au]=internal/admin [hu]=internal/handler [dau]=internal/dao
  [ki]=internal/ingestion/knowledge_compile [ti]=internal/ingestion/task [si]=internal/service
  [di]=internal/service/document [dsi]=internal/service/dataset)
# Cells per key, from plan §3 as the briefs cut them (brief §C; one row = one cell). U1's cells stay checked in their
# own keys as regression (U1's pins must keep passing on U2/U3's diff).
U1_KU="L1 L2 L3 L4 L5 L6 C1 C2 K2 K3 K4 K5 K6 K7 D10b W1 G1 G2"
declare -A CELLS=(
  [ku]="$U1_KU" [tu]="W2 W4 W9" [ki]="L4m L6m L7m K1 W6 W7 G3 G5 G6"
  [iu]="" [ar]="" [du]="" [au]="" [hu]="" [dau]="" [ti]="" [di]="" [su]="" [dsu]="" [si]="" [dsi]="")
if [ "$U" = u2 ] || [ "$U" = u5 ]; then
  CELLS[dsu]="D1 D2 D3 D4 D6 D7 D8 D9 D10 D10x D10k D10a D10cF D10cP D10cR DC D11a D11b D11c W3 D12"
  CELLS[dsi]="D5 D5b K1e G4d W5"
fi
if [ "$U" = u3 ] || [ "$U" = u5 ]; then
  CELLS[su]="U1 U2 U3 U4 U6 U7 U8 U9 U10 U10x U10k U10a U10cF U10cP U10cR W8 W8b U11a U11b U11c U12 UR"
  CELLS[si]="U5 U5b G4u"
fi
if [ "$U" = u5 ]; then
  CELLS[di]="X1 X2 X3 X4 X5"
  CELLS[au]="A1"
fi
# Existing tests that pin behaviour the routes keep (lock order of the row transactions, retry of a gap deadlock).
declare -A CITED=(
  [ku]="TestRestoreLeaseOccupiesTheDatasetAndReleasesIt TestClaimWikiDirtySkipsADatasetUnderRestoreLease"
  [dsi]="TestDatasetDeleteRacingAnEventWriterLeavesNoLogOnMySQL"
  [si]="TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL"
  [tu]="" [iu]="" [ar]="" [su]="" [du]="" [dsu]="" [au]="" [hu]="" [dau]="" [ki]="" [ti]="" [di]="")
# The admin 409 mapping test exists from u3 on (e6e7978e63); not on u2.
[ "$U" = u2 ] || CITED[au]="TestDeleteUserErrorCode"
# Pre-existing failures tolerated by exact name and message: filled from the base dry run (CHECK_NAMES=0) on BASE
# only, by the lead, before the unit is launched. Dry run 2026-12-17 on 12b7d425a4 (U=u2 CHECK_NAMES=0, EV
# build-wp17/rc787u23-basedry): unit ku tu iu ar su du dsu au hu dau and it ki ti si di dsi all ok, so none.
# RC-805 stages (BASE fdc92b990e): dry run 2026-12-17 on fdc92b990e (U=u2 CHECK_NAMES=0, EV
# build-wp17/rc787u23-basedry-fdc): the same keys all ok, so none.
# u5 (BASE fdc92b990e): dry run 2026-12-17 on ae78b11c49 (u2+u3 re-merged; U=u5 CHECK_NAMES=0, EV
# build-wp17/rc787u5-basedry-ae7): the same keys all ok, so none.
declare -A KNOWN_FAIL=()
# One mutant per pin: <key>-<U>-<name> -> the cells that must fail. The patch removes the step the pin guards.
# G4u (residual R10) and W5 (F1 closure; AdmitCreate and the post-commit drop both refuse, review F11) are
# characterization pins and have no mutant.
declare -A ALL_MUT=(
  [dsu-u2-no-lease-take]="D1 D2 D3 D4 D6 D7" [dsu-u2-no-kc-delete]="D1 D7" [dsu-u2-no-backlog-delete]="D3"
  [dsu-u2-busy-not-conflict]="D8 D9" [dsu-u2-no-finish]="D10" [dsu-u2-cause-dropped]="D10x" [dsu-u2-cleanup-on-raw-ctx]="D10k"
  [dsu-u2-no-kc-check]="D10a D10cF D10cP" [dsu-u2-no-commit-checks]="D10cR" [dsu-u2-no-dirty-check]="DC"
  [dsu-u2-no-release]="D11a D11b" [dsu-u2-add-after-revoke]="D11c" [dsu-u2-no-dirty-delete]="W3"
  [dsu-u2-no-commit-delete]="D12"
  [dsi-u2-no-lease-take]="D5 D5b" [dsi-u2-touch-rowsaffected]="K1e" [dsi-u2-commit-items-by-range]="G4d"
  [su-u3-no-lease-take]="U1 U2 U3 U4 U6 U7 U8 U9" [su-u3-no-finish]="U10" [su-u3-cause-dropped]="U10x" [su-u3-external-on-raw-ctx]="U10k"
  [su-u3-no-kc-check]="U10a U10cF U10cP" [su-u3-no-commit-checks]="U10cR" [su-u3-no-dirty-check]="W8"
  [su-u3-dirty-check-all-documents]="W8b" [su-u3-no-release]="U11a U11b" [su-u3-add-after-revoke]="U11c"
  [su-u3-checks-outside-retry]="UR" [su-u3-no-deletetx-release]="U12"
  [si-u3-no-lease-take]="U5 U5b"
  # u5: M0 (m0_shape_table.md §4) and RC-805 (rc805_design.md §4). X3 and X4 are pinned by the RC-805 gone branches.
  [di-u5-delete-ignores-live-delete]="X1 X2" [au-u5-handler-server-error]="A1"
  [di-u5-take-creates-without-kb]="X5" [di-u5-user-gone-not-skipped]="X3" [di-u5-dataset-gone-not-consumed]="X4")
declare -A MUT_CELLS=()
for id in "${!ALL_MUT[@]}"; do [[ "$id" == *"-$U-"* ]] && MUT_CELLS[$id]=${ALL_MUT[$id]}; done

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
  BUILDER_EXTRA="-e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_${QRUN}rc787${U}" \
    WT=$WT bash "$RUN" mysql -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
  local rc=$?; echo "RUNNER-EXIT=$rc" >> "$log"; return $rc
}
# A runner exit other than 0 or 1 (1 = a test failed, judged by pins_check) is an environment failure.
runner_ok() { local rc; rc=$(grep -o 'RUNNER-EXIT=[0-9]*' "$1" | tail -1 | cut -d= -f2); [ "${rc:-0}" -le 1 ]; }
is_it() { case "$1" in ki|ti|si|di|dsi) return 0 ;; esac; return 1; }
# A glob matches only within its own directory (bash `case` lets `*` match `/`; review F7).
allowed() { local a; for a in "${ALLOW[@]}"; do [ "$(dirname "$1")" = "$(dirname "$a")" ] || continue; case "$(basename "$1")" in $(basename "$a")) return 0 ;; esac; done; return 1; }

case "${1:-}" in
go)
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- . ':!docs'; git -C "$WT" ls-files --others --exclude-standard -- . ':!docs' ':!.codegraph' ':!.serena')
  if [ ${#touched[@]} -eq 0 ]; then
    [ "$CHECK_NAMES" = 0 ] || stop touched "no touched files since $BASE"
    echo "ok   step=touched none (dry run)"; exit 0
  fi
  gofiles=(); existing_tests=()
  for f in "${touched[@]}"; do
    allowed "$f" || stop scope "$f is outside the RC-787 $U allowlist; a needed change elsewhere is a design change: report it"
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
  keys=(ki ti si di dsi); [ -n "${2:-}" ] && keys=("$2")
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
  [ -z "$(git -C "$WT" status --porcelain -- internal)" ] || stop mutants-clean "commit first (untracked files under internal/ included: the restore cleans them); mutants apply to a clean HEAD"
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
*) echo "usage: U=u2|u3|u5 BASE=<sha> rc787u23_gate.sh go|unit [ku|tu|iu|ar|su|du|dsu|au|hu|dau]|it [ki|ti|si|di|dsi]|mutants" >&2; exit 2 ;;
esac
