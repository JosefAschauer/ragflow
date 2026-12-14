#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-736 (design audits/rc736_design.md, units U1-U3). Adapted from
# x8_gate.sh (whole-package runs, cells, mutant verdicts by cell, the wp17run `mysql` runner joined to qdrant-go).
# Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success
# it prints `ok` lines.
#
#   rc736_gate.sh go                  scope (file allowlist), integration build tag, gofmt
#   rc736_gate.sh unit [key]          WHOLE package, unit tier. Keys: eu internal/engine, qu internal/engine/qdrant,
#                                     cu internal/service/chunk, du internal/service/document, hu internal/handler,
#                                     au internal/dao, fu internal/ingestion/forkrun
#   rc736_gate.sh it [key]            WHOLE package, tag integration, through the mysql runner (lab network + qdrant-go
#                                     private network). Keys: qi internal/engine/qdrant, ei internal/engine,
#                                     di internal/service/document, hi internal/handler
#   rc736_gate.sh mutants [u1|u2|u3]  every $MUT/<key>-<unit>-<name>.patch (of that unit when given): apply, run the
#                                     listed cells in its key's tier, restore; KILLED only when every listed cell fails
#                                     by name
#
# A cell is the part of a test name between `TestRC736` and the first `_` after it (L5 for TestRC736L5_SortKeys).
# Every cell of a run key must PASS by name; a SKIP of a TestRC736 test fails. A cited test must show
# `--- PASS: <name> (` and no SKIP, also when CHECK_NAMES=0. Integration pins read U7IT_QDRANT_URL and U7IT_RUN (not
# QDRANT_CONFORMANCE_*), which the it runner sets.
#
# Env: WT, BASE, EV, MUT, CHECK_NAMES (0 = skip RC736 cells; the base dry run). qdrant-go is reached only at its
# private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which is production's Qdrant).
# Tenant/collection names carry u7it<run>; an EXIT trap deletes leftovers of this run only.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc736}
BASE=${BASE:-62275e8b0f}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc736-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
# UNITS: the units whose cells unit/it must see PASS (steps 3 and 6 of the brief run before the later units exist;
# Terra r1 T9). Default: all three.
UNITS=${UNITS:-u1 u2 u3}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the RC-736 worktree"

# Files RC-736 may touch (glob patterns, matched with bash `case`). Everything else, including
# internal/engine/testdata/compile_sites.tsv, purge_generations_test.go, document_test.go and preview_image_test.go,
# must stay unchanged: a needed change there is a design change.
ALLOW=(
  internal/engine/fork_reads.go internal/engine/fork_qdrant_router.go 'internal/engine/types/*.go'
  internal/engine/qdrant/docengine.go 'internal/engine/qdrant/fork_*.go'
  'internal/dao/fork_vision_generation*.go'
  internal/ingestion/forkrun/purge.go
  internal/service/chunk/chunk.go internal/service/document/document_artifact.go
  internal/handler/chunk.go internal/handler/dataset.go
  'internal/engine/rc736_*_test.go' 'internal/engine/qdrant/rc736_*_test.go' 'internal/service/chunk/rc736_*_test.go'
  'internal/service/document/rc736_*_test.go' 'internal/handler/rc736_*_test.go' 'internal/dao/rc736_*_test.go'
)
declare -A PKGDIR=(
  [eu]=internal/engine [qu]=internal/engine/qdrant [cu]=internal/service/chunk [du]=internal/service/document
  [hu]=internal/handler [au]=internal/dao [fu]=internal/ingestion/forkrun
  [qi]=internal/engine/qdrant [ei]=internal/engine [di]=internal/service/document [hi]=internal/handler)
# Cells per key, from the design's pin table (one row = one cell; several clauses of one row share it).
declare -A CELLS=(
  [eu]="L14r X1a X1b X1c X2 X2i X2g I5 I7 I8e I9 I12 G3"
  [qu]="L5 L9 L15"
  [cu]="L14c"
  [du]="I3 I5u"
  [hu]=""
  [au]="I10 I11p I11k I11d"
  [fu]=""
  [qi]="L1 L2 L3 L4 L6 L7 L8 L10 I1 I2 I8s G1 G2e"
  [ei]="C1 C2 C3"
  [di]="I4 I4x I6"
  [hi]="H1 L11 G1h G2h")
declare -A CITED=(
  [eu]="TestRouterForkDatasetTakesTheBoundedSurface TestRouterUpstreamDatasetTakesTheChunkStore"
  [du]="TestGetDocumentImageForDocumentAllowsIndexedSharedBucketImage TestGetDocumentImageConvertsStoredTIFF
        TestGetDocumentImageRejectsUnindexedObjectBeforeStorage"
  [fu]="TestPurgeCoversTheLedgersGeneration TestPurgeReadsARepeatedLedgerGenerationOnce TestPurgeAtOneGenerationCallsOnce
        TestPurgeWithoutALedgerUsesTheCurrentGeneration TestPurgeCoversTheEnrichmentRowsGeneration
        TestPurgeGenerationReadFailureChangesNothing TestPurgeSkipsAnAbsentLedgerGenerationCollection"
  [qu]="" [cu]="" [hu]="" [au]="" [qi]="" [ei]="" [di]="" [hi]="")
# Pre-existing failures tolerated by exact name and message (register entry and reason). Any other FAIL, or the
# same test failing with another message (e.g. a real second creator), still stops the gate.
declare -A KNOWN_FAIL=(
  [au]="TestForkDocumentConfigHasOneCreator|fork_document_config rows created outside SnapshotDocumentConfig: [forkprofile/compile_binding.go: variable of an entity.ForkDocumentConfig slice, array or map type]")
# RC-740: a read in compile_binding.go trips the conservative creator scan; red since RC-650 X2.
cell_unit() { case "$1" in L*|H1|X1a|X2|C1) echo u1 ;; I*|X1b|X2i|C2) echo u2 ;; G*|X1c|X2g|C3) echo u3 ;; *) echo none ;; esac; }
# One mutant per clause: <key>-<unit>-<name> -> the cells that must fail.
declare -A MUT_CELLS=(
  # U1 bounded list (qi), sort (qu), router (eu/ei), caller (cu), handler (hi)
  [qi-u1-no-compile-excl]="L1" [qi-u1-no-group-excl]="L1" [qi-u1-no-mom-excl]="L1" [qi-u1-nav-excluded]="L1"
  [qi-u1-avail0-mustnot]="L2" [qi-u1-avail1-strict]="L2"
  [qi-u1-no-avail-projection]="L10" [qi-u1-no-float-recheck]="L10"
  [qi-u1-chunkids-ignored]="L3" [qi-u1-no-docid]="L3"
  [qi-u1-prefix-after-total]="L4" [qi-u1-window-off]="L6" [qi-u1-sortkeys-leak]="L7" [qi-u1-missing-coll-scroll]="L8"
  [qu-u1-missing-first-asc]="L5" [qu-u1-ts-asc]="L5" [qu-u1-unstable]="L5"
  [qu-u1-emptylist-as-missing]="L9" [qu-u1-num-vs-list]="L9" [qu-u1-search-accepts-order]="L15"
  # Review folds (Sol r1 C2, Neon r2 F1-F3)
  [qu-u1-lossy-int]="L5" [qu-u1-bool-as-text]="L5" [qu-u1-list-first-only]="L9"
  [qi-u1-prefix-contains]="L4" [qi-u1-window-before-prefix]="L4"
  [eu-u1-swallow-profile-error]="X1a" [eu-u1-scroll-error-unserved]="X2" [eu-u1-upstream-served]="L14r"
  [ei-u1-surface-of-dataset]="C1" [cu-u1-fallback-changes-request]="L14c"
  [hi-u1-keywords-unfiltered]="L11" [hi-u1-coded-as-500]="L11" [hi-u1-handler-bypass]="H1"
  # U2 image owner
  [qi-u2-no-docid-filter]="I1" [qi-u2-no-vision-fallback]="I2" [qi-u2-exists-false-stops]="I8s"
  [eu-u2-no-bucket-check]="I5" [eu-u2-generation-error-as-miss]="I7" [eu-u2-exists-error-as-absent]="I8e"
  [eu-u2-legacy-no-dedupe]="I9" [eu-u2-swallow-profile-error]="X1b" [eu-u2-scroll-error-as-miss]="X2i" [eu-u2-upstream-served]="I12"
  [ei-u2-surface-of-dataset]="C2"
  [du-u2-miss-as-failed]="I3" [du-u2-guard-in-caller]="I5u"
  [di-u2-legacy-with-kbid]="I4" [di-u2-no-bucket-check]="I4x" [di-u2-current-generation-only]="I6"
  [au-u2-missing-kb-row-ok]="I10" [au-u2-no-tasktype]="I11p" [au-u2-no-kb-subquery]="I11k" [au-u2-status-filter]="I11d"
  # U3 dataset graph
  [qi-u3-no-limit1]="G2e" [qi-u3-no-kwd-filter]="G1" [eu-u3-swallow-profile-error]="X1c" [eu-u3-upstream-served]="G3"
  [eu-u3-scroll-error-empty]="X2g"
  [ei-u3-surface-of-dataset]="C3" [hi-u3-handler-bypass]="G1h")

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
      st=ok; fails=0; echo "known failure tolerated: $kname (RC-740)" >&2
    fi
  fi
  if [ "$CHECK_NAMES" = 1 ]; then
    for id in ${CELLS[$key]}; do
      [[ " $UNITS " == *" $(cell_unit "$id") "* ]] || continue
      grep -q -- "^--- PASS: TestRC736${id}_" "$blk" || missing+=("$id")
    done
  fi
  for id in ${CITED[$key]}; do
    grep -q -- "^--- PASS: ${id} (" "$blk" || missing+=("$id")
    grep -q -- "^--- SKIP: ${id} (" "$blk" && skipped+=("$id")
  done
  if [ "$fails" != 0 ] || grep -q -- '--- SKIP: TestRC736' "$blk" || [ ${#missing[@]} -gt 0 ] || [ ${#skipped[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} cited_skip=${skipped[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") rc736skip=$(grep -c -- '--- SKIP: TestRC736' "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
  fi
}
cells_re() { local ids=() id; for id in $1; do ids+=("TestRC736${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }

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
# Run id: lower-case letters and digits, 10 long (tenant ids stay short).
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
# A runner exit other than 0 or 1 (1 = a test failed, judged by pins_check) is an environment failure.
runner_ok() { local rc; rc=$(grep -o 'RUNNER-EXIT=[0-9]*' "$1" | tail -1 | cut -d= -f2); [ "${rc:-0}" -le 1 ]; }
is_it() { case "$1" in qi|ei|di|hi) return 0 ;; esac; return 1; }
allowed() { local a; for a in "${ALLOW[@]}"; do case "$1" in $a) return 0 ;; esac; done; return 1; }

case "${1:-}" in
go)
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- . ':!docs'; git -C "$WT" ls-files --others --exclude-standard -- . ':!docs' ':!.codegraph' ':!.serena')
  if [ ${#touched[@]} -eq 0 ]; then
    [ "$CHECK_NAMES" = 0 ] || stop touched "no touched files since $BASE"
    echo "ok   step=touched none (dry run)"; exit 0
  fi
  gofiles=()
  for f in "${touched[@]}"; do
    allowed "$f" || stop scope "$f is outside the RC-736 allowlist; a needed change elsewhere is a design change: report it"
    case "$f" in *_integration_test.go) [ "$(head -1 "$WT/$f")" = "//go:build integration" ] || stop scope "$f does not start with //go:build integration" ;; esac
    [[ "$f" == *.go ]] && gofiles+=("$f")
  done
  if [ ${#gofiles[@]} -gt 0 ]; then
    present=(); for f in "${gofiles[@]}"; do [ -e "$WT/$f" ] && present+=("$f"); done
    bad=$( [ ${#present[@]} -eq 0 ] || (cd "$WT" && gofmt -l "${present[@]}" 2>&1))
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
  fi
  echo "ok   step=scope+gofmt ${#touched[@]} files"
  ;;
unit)
  go_mounts
  keys=(eu qu cu du hu au fu); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    case "$k" in eu|qu|cu|du|hu|au|fu) ;; *) stop unit "unknown unit key $k" ;; esac
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, cells PASS: ${CELLS[$k]:-none}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), cited PASS: $(echo ${CITED[$k]} | wc -w) (log $EV/unit_$k.log)"
  done
  ;;
it)
  go_mounts; qd_init
  keys=(qi ei di hi); [ -n "${2:-}" ] && keys=("$2")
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
  unit=${2:-}
  case "$unit" in ''|u1|u2|u3) ;; *) stop mutants "unknown unit $unit (u1|u2|u3)" ;; esac
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  sel=(); for id in "${!MUT_CELLS[@]}"; do [ -z "$unit" ] || [[ "$id" == *"-$unit-"* ]] && sel+=("$id"); done
  for id in "${sel[@]}"; do [ -f "$MUT/$id.patch" ] || stop mutants "missing patch $MUT/$id.patch"; done
  shopt -s nullglob
  for p in "$MUT"/*.patch; do id=$(basename "$p" .patch); [ -n "${MUT_CELLS[$id]:-}" ] || stop mutants "$p is not in MUT_CELLS"; done
  go_mounts; qd_init; bad=0; tsv="$EV/mutants${unit:+_$unit}.tsv"; : > "$tsv"
  # Control: every cell a selected mutant names must PASS on the clean HEAD in its tier first.
  declare -A CTRL=()
  for id in "${sel[@]}"; do k=${id%%-*}; CTRL[$k]="${CTRL[$k]:-} ${MUT_CELLS[$id]}"; done
  for k in "${!CTRL[@]}"; do
    cells=$(echo ${CTRL[$k]} | tr ' ' '\n' | sort -u | tr '\n' ' '); log="$EV/control_$k${unit:+_$unit}.log"; re=$(cells_re "$cells")
    if is_it "$k"; then qd_newrun; it_run "$log" "$k" -run "$re"; else unit_run "$log" "$k" -run "$re"; fi
    pkg_block "$log" "ragflow/${PKGDIR[$k]}"
    for c in $cells; do grep -q -- "^--- PASS: TestRC736${c}_" "$log.blk" || stop mutants-control "cell $c does not PASS on HEAD in tier $k; log $log"; done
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
    failing=$(grep -o -- '^--- FAIL: TestRC736[A-Za-z0-9]*_' "$log.blk" 2>/dev/null | sed 's/--- FAIL: TestRC736//; s/_$//' | sort -u | tr '\n' ' ')
    unkilled=(); for c in ${MUT_CELLS[$id]}; do [[ " $failing " == *" $c "* ]] || unkilled+=("$c"); done
    if [ -z "$failing" ] && ! grep -q -- '^--- PASS: TestRC736' "$log.blk" 2>/dev/null; then v="INVALID (no pin ran: build error?)"; bad=1
    elif [ ${#unkilled[@]} -eq 0 ]; then v="KILLED (failing: $failing)"
    elif [ -n "$failing" ]; then v="PARTIAL (failing: $failing; not failing: ${unkilled[*]})"; bad=1
    else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived, is partial or invalid; table $tsv"
  echo "ok   step=mutants ${#sel[@]}/${#sel[@]} killed by every listed cell${unit:+ (unit $unit)}"
  ;;
*) echo "usage: rc736_gate.sh go|unit [eu|qu|cu|du|hu|au|fu]|it [qi|ei|di|hi]|mutants [u1|u2|u3]" >&2; exit 2 ;;
esac
