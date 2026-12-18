#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-798 (plan audits/rc798_deactivation_revocation_20261218/plan.md
# r2). Adapted from rc787u1_gate.sh (no Qdrant: the integration tier is forkquery/route on the lab MySQL only).
# Each subcommand stops at its first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success
# it prints `ok` lines.
#
#   rc798_gate.sh go                scope (file allowlist), integration build tag, gofmt; lists the existing test files
#                                   changed (each needs a reason in the report)
#   rc798_gate.sh unit [key]        WHOLE package, unit tier. Keys: su internal/service, fu internal/forkquery/route,
#                                   au internal/admin, hu internal/handler, dau internal/dao, apu internal/server/api
#                                   (upstreamRetrievalIdentity, a caller of both gated resolvers)
#   rc798_gate.sh wide              unit tier, recursive over the plan's verification scope plus forkquery and
#                                   server/api (./internal/{service,handler,admin,dao,forkquery,server/api}/...):
#                                   runner exit 0, no FAIL line
#   rc798_gate.sh compile           compile-only (-run XXX_none) of ./cmd ./internal ./tools with every tag (cgo,static,integration,
#                                   manual,e2e,linux): a caller of a deleted symbol anywhere in the tree stops here
#   rc798_gate.sh it [key]          WHOLE package, tag integration, through the mysql runner (lab MySQL throwaway
#                                   database). Keys: fi internal/forkquery/route
#   rc798_gate.sh mutants           every $MUT/<key>-<name>.patch: apply, run the listed cells in its key's tier,
#                                   restore; KILLED only when every listed cell fails by name
#
# A cell is the part of a test name between `TestRC798` and the first `_` after it (P7a for TestRC798P7a_Grant...).
# Pins are P1 P2 P3 P4 P5 P7a P7b P7c P8 P9 (plan "Pins"); controls are C1 C2 C3 C4 C5 C9 (plan "Controls": C1/C2/C4/C9
# the active-owner twins of P1/P2/P4/P9, C3 P3's both-owners-active control, C5 the active-row login).
# P4m/C4m are P4/C4 on MySQL: an integration-tagged test that calls mysqlTestDB(t) first (only that call swaps
# openTestDB to MySQL, store_mysql_integration_test.go:20-36; a plain P4 runs on SQLite in every tier).
# Every cell of a run key must PASS by name; a SKIP of a TestRC798 test fails.
#
# Env: WT, BASE, EV, MUT, CHECK_NAMES (0 = skip RC798 cells; the base dry run).
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc798}
BASE=${BASE:-a249e8734f}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout; use the RC-798 worktree"

# Files RC-798 may touch (glob patterns, matched with bash `case`). Everything else is a design change: report it.
ALLOW=(
  internal/service/user.go internal/forkquery/route/store.go internal/admin/service.go internal/dao/user.go
  internal/handler/user.go
  'internal/service/*_test.go' 'internal/forkquery/route/*_test.go' 'internal/admin/*_test.go'
  'internal/handler/*_test.go' 'internal/dao/*_test.go' 'internal/server/api/*_test.go'
)
declare -A PKGDIR=(
  [su]=internal/service [fu]=internal/forkquery/route [au]=internal/admin [hu]=internal/handler [dau]=internal/dao
  [apu]=internal/server/api [fi]=internal/forkquery/route)
declare -A CELLS=(
  [su]="P1 P2 P3 P5 P9 C1 C2 C3 C5 C9" [fu]="P4 C4" [au]="P7a P7b P7c P8" [hu]="" [dau]="" [apu]="" [fi]="P4m C4m")
# Existing tests that pin behaviour RC-798 keeps.
declare -A CITED=(
  [su]="TestChatChannelRESTExecution" [fu]="TestGoldens" [au]="" [hu]="" [dau]="" [apu]="" [fi]="TestAPITokenUserMySQL")
# Pre-existing failures tolerated by exact name and message: filled from the base dry run (CHECK_NAMES=0) only.
declare -A KNOWN_FAIL=()
# One mutant per fix: <key>-<name> -> the cells that must fail. The patch removes the guard the pins cover.
declare -A MUT_CELLS=(
  [su-f1-no-active-check]="P1 P2 P3" [su-f5-no-active-check]="P9" [su-f3-no-active-where]="P5"
  [fu-f2-no-active-where]="P4" [fi-f2-no-active-where]="P4m"
  [au-f4-grant-save]="P7a" [au-f4-revoke-save]="P7b" [au-f4-chpw-save]="P7c" [au-f4-activate-save]="P8")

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
    for id in ${CELLS[$key]}; do grep -q -- "^--- PASS: TestRC798${id}_" "$blk" || missing+=("$id"); done
  fi
  for id in ${CITED[$key]}; do
    grep -q -- "^--- PASS: ${id} (" "$blk" || missing+=("$id")
    grep -q -- "^--- SKIP: ${id} (" "$blk" && skipped+=("$id")
  done
  if [ "$fails" != 0 ] || grep -q -- '--- SKIP: TestRC798' "$blk" || [ ${#missing[@]} -gt 0 ] || [ ${#skipped[@]} -gt 0 ] || [ "$st" != ok ]; then
    echo "package=$st missing=${missing[*]:-none} cited_skip=${skipped[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$blk") rc798skip=$(grep -c -- '--- SKIP: TestRC798' "$blk") first_fail=$(grep -m1 -o -- '--- FAIL: [A-Za-z0-9_]*' "$blk" | cut -d' ' -f3)"; return 1
  fi
}
cells_re() { local ids=() id; for id in $1; do ids+=("TestRC798${id}_[A-Za-z0-9_]*"); done; echo "^($(IFS='|'; echo "${ids[*]}"))\$"; }
unit_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  WT=$WT bash "$RUN" test -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
}
it_run() { # <log> <key> [-run regex]
  local log=$1 key=$2; shift 2
  WT=$WT bash "$RUN" mysql -v "$@" "./${PKGDIR[$key]}/" > "$log" 2>&1
  local rc=$?; echo "RUNNER-EXIT=$rc" >> "$log"; return $rc
}
# A runner exit other than 0 or 1 (1 = a test failed, judged by pins_check) is an environment failure.
runner_ok() { local rc; rc=$(grep -o 'RUNNER-EXIT=[0-9]*' "$1" | tail -1 | cut -d= -f2); [ "${rc:-0}" -le 1 ]; }
is_it() { case "$1" in fi) return 0 ;; esac; return 1; }
allowed() { local a; for a in "${ALLOW[@]}"; do case "$1" in $a) return 0 ;; esac; done; return 1; }

case "${1:-}" in
go)
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- . ':!docs'; git -C "$WT" ls-files --others --exclude-standard -- . ':!docs' ':!.codegraph' ':!.serena')
  if [ ${#touched[@]} -eq 0 ]; then
    [ "$CHECK_NAMES" = 0 ] || stop touched "no touched files since $BASE"
    echo "ok   step=touched none (dry run)"; exit 0
  fi
  gofiles=(); existing_tests=()
  for f in "${touched[@]}"; do
    allowed "$f" || stop scope "$f is outside the RC-798 allowlist; a needed change elsewhere is a design change: report it"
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
  keys=(su fu au hu dau apu); [ -n "${2:-}" ] && keys=("$2")
  for k in "${keys[@]}"; do
    case "$k" in su|fu|au|hu|dau|apu) ;; *) stop unit "unknown unit key $k" ;; esac
    unit_run "$EV/unit_$k.log" "$k"
    why=$(pins_check "$EV/unit_$k.log" "$k") || stop "unit-$k" "$why; log $EV/unit_$k.log"
    echo "ok   step=unit-$k whole package ok, cells PASS: ${CELLS[$k]:-none}$([ "$CHECK_NAMES" = 1 ] || echo ' (not checked)'), cited PASS: $(echo ${CITED[$k]} | wc -w) (log $EV/unit_$k.log)"
  done
  ;;
wide)
  go_mounts; log="$EV/wide.log"
  WT=$WT bash "$RUN" test ./internal/service/... ./internal/handler/... ./internal/admin/... ./internal/dao/... \
    ./internal/forkquery/... ./internal/server/api/... > "$log" 2>&1
  rc=$?
  [ $rc -eq 0 ] && ! grep -qE -- '^(--- FAIL: |FAIL[[:space:]])' "$log" || stop wide "runner exit $rc, FAIL lines $(grep -cE -- '^(--- FAIL: |FAIL[[:space:]])' "$log"), first: $(grep -m1 -E -- '^(--- FAIL: |FAIL[[:space:]])' "$log"); log $log"
  echo "ok   step=wide $(grep -cE '^ok[[:space:]]' "$log") packages ok (log $log)"
  ;;
compile)
  go_mounts; log="$EV/compile.log"
  # -run XXX_none compiles every test binary and runs none of its tests; a TestMain still runs, so ./test/... is left
  # out (test/api's TestMain dials a live server; test/ imports nothing from ragflow/internal). `go test -c` over ./...
  # is refused: several packages share a base name.
  WT=$WT bash "$RUN" test -tags cgo,static,integration,manual,e2e,linux -run XXX_none ./cmd/... ./internal/... ./tools/... > "$log" 2>&1
  rc=$?
  [ $rc -eq 0 ] && ! grep -qE -- '^FAIL[[:space:]]|build failed|\[setup failed\]' "$log" || stop compile "runner exit $rc, first: $(grep -m1 -E -- '^FAIL[[:space:]]|build failed|setup failed|undefined:|\.go:[0-9]+:[0-9]+:' "$log"); log $log"
  echo "ok   step=compile every package with every tag (log $log)"
  ;;
it)
  go_mounts
  keys=(fi); [ -n "${2:-}" ] && keys=("$2")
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
    for c in $cells; do grep -q -- "^--- PASS: TestRC798${c}_" "$log.blk" || stop mutants-control "cell $c does not PASS on HEAD in tier $k; log $log"; done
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
    failing=$(grep -o -- '^--- FAIL: TestRC798[A-Za-z0-9]*_' "$log.blk" 2>/dev/null | sed 's/--- FAIL: TestRC798//; s/_$//' | sort -u | tr '\n' ' ')
    unkilled=(); for c in ${MUT_CELLS[$id]}; do [[ " $failing " == *" $c "* ]] || unkilled+=("$c"); done
    if [ -z "$failing" ] && ! grep -q -- '^--- PASS: TestRC798' "$log.blk" 2>/dev/null; then v="INVALID (no pin ran: build error?)"; bad=1
    elif [ ${#unkilled[@]} -eq 0 ]; then v="KILLED (failing: $failing)"
    elif [ -n "$failing" ]; then v="PARTIAL (failing: $failing; not failing: ${unkilled[*]})"; bad=1
    else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived, is partial or invalid; table $tsv"
  echo "ok   step=mutants ${#sel[@]}/${#sel[@]} killed by every listed cell"
  ;;
*) echo "usage: rc798_gate.sh go|unit [su|fu|au|hu|dau|apu]|wide|compile|it [fi]|mutants" >&2; exit 2 ;;
esac
