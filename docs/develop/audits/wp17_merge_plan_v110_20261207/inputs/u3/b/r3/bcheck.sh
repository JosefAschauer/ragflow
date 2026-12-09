#!/usr/bin/env bash
# B-unit start/end check: diff-quiet, ?? only under .codegraph/.serena, write-tree == T.
T=${T:-4578af07d64c7c17c610e2e4dc94dcfe2bb32252}
cd /home/jo/rf/ragflow_go-wp17 || exit 9
echo "bcheck $1 $(date -Is)"
git diff --quiet; d=$?
u=$(git status --porcelain --untracked-files=all | grep '^??' | grep -v -e '^?? .codegraph/' -e '^?? .serena/' | wc -l)
w=$(git write-tree)
echo "diff-quiet rc=$d extra-untracked=$u write-tree=$w"
if [ $d -eq 0 ] && [ $u -eq 0 ] && [ "$w" = "$T" ]; then echo "bcheck OK"; else echo "bcheck MISMATCH"; exit 1; fi
