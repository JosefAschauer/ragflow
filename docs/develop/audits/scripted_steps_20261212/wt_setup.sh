#!/usr/bin/env bash
# Scripted-steps trial (operator 2026-12-12, project_scripted_steps_trial.md), item 1: worktree setup as one
# command instead of 5-10 lead turns. Stops at the first failed step and names it.
#
#   wt_setup.sh <worktree> <base-ref> [anchors-file]
#
# 1. The worktree has no tracked changes.
# 2. Base: fast-forward when the branch is an ancestor of <base-ref>. A branch with its own commits is not merged;
#    the step checks that the base's delta since the merge-base touches only docs/, and stops otherwise.
# 3. `codegraph sync` in the worktree; .serena/project.yml md5 must not change.
# 4. Anchors: each line `path:line:ERE` (path relative to the worktree; the ERE may contain colons) must match the
#    line it cites. A miss prints where the ERE matches now. Blank lines and lines starting with # are skipped.
# Exit 0 = every step passed. Exit 1 = a step failed (STOP line names it).
set -uo pipefail
WT=${1:?worktree}
BASE=${2:?base ref}
ANCH=${3:-}
stop() { echo "STOP step=$1: $2"; exit 1; }

dirty=$(git -C "$WT" status --porcelain --untracked-files=no) || stop clean "git status failed"
[ -z "$dirty" ] || stop clean "tracked changes in $WT: $(echo "$dirty" | head -5 | tr '\n' ' ')"
echo "ok   step=clean"

base_sha=$(git -C "$WT" rev-parse --verify -q "$BASE^{commit}") || stop base "unknown ref $BASE"
if git -C "$WT" merge-base --is-ancestor HEAD "$base_sha"; then
  git -C "$WT" merge --ff-only -q "$base_sha" || stop base "ff-only to $BASE failed"
  echo "ok   step=base ff to ${base_sha:0:10}"
else
  mb=$(git -C "$WT" merge-base HEAD "$base_sha") || stop base "no merge-base"
  nondoc=$(git -C "$WT" diff --name-only "$mb" "$base_sha" | grep -v '^docs/' || true)
  [ -z "$nondoc" ] || stop base "branch diverged and $BASE changed non-docs files since ${mb:0:10}: $(echo "$nondoc" | head -10 | tr '\n' ' ')"
  echo "ok   step=base diverged; $BASE delta since ${mb:0:10} is docs-only, no merge"
fi

serena="$WT/.serena/project.yml"
md5_before=$( [ -f "$serena" ] && md5sum < "$serena" || echo none)
( cd "$WT" && timeout 300 codegraph sync > /dev/null 2>&1 ) || stop codegraph "codegraph sync failed or timed out in $WT"
md5_after=$( [ -f "$serena" ] && md5sum < "$serena" || echo none)
[ "$md5_before" = "$md5_after" ] || stop serena ".serena/project.yml changed during setup"
echo "ok   step=codegraph"

if [ -n "$ANCH" ]; then
  [ -f "$ANCH" ] || stop anchors "no anchors file $ANCH"
  ok=0; miss=0
  while IFS=: read -r path line re; do
    case "$path" in ''|'#'*) continue ;; esac
    actual=$(sed -n "${line}p" "$WT/$path" 2>/dev/null)
    if printf '%s\n' "$actual" | grep -qE -- "$re"; then
      ok=$((ok + 1))
    else
      miss=$((miss + 1))
      now=$(grep -nE -- "$re" "$WT/$path" 2>/dev/null | head -3 | cut -c1-120 | tr '\n' ' ')
      echo "MISS $path:$line /$re/ -> now at: ${now:-nowhere}"
    fi
  done < "$ANCH"
  [ "$miss" -eq 0 ] || stop anchors "$miss anchor(s) moved; $ok ok"
  echo "ok   step=anchors $ok/$ok"
fi
echo "DONE head=$(git -C "$WT" rev-parse --short=10 HEAD) branch=$(git -C "$WT" branch --show-current)"
