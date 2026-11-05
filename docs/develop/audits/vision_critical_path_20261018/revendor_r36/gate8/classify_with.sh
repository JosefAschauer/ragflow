#!/usr/bin/env bash
# r36 gate 8: s3b/classify.sh with the forkquery tree and the I/O directory as arguments, so one recorded store log
# can be classified by either tree's gateway checks (worktree = r36, /home/jo/rf/ragflow_go = deployed main) without
# writing into the other checkout. Same overlay (the worktree's s3b/zz_s3b_classify_test.go, identical on main), same
# builder call; the test runs in <repo>, so the overlaid forkquery builds against that tree's own packages.
# Usage: classify_with.sh <repo> <io-dir> <store.jsonl> <scope.json> <out.jsonl>   (file names relative to <io-dir>)
set -euo pipefail
S3B=$(cd "$(dirname "$0")/../../s3b" && pwd)
REPO=$(cd "$1" && pwd); IO=$(cd "$2" && pwd)
PKG=${TMPDIR:-/tmp}/s3b_forkquery_pkg_$(basename "$REPO")
rm -rf "$PKG" && cp -r "$REPO/internal/forkquery" "$PKG" && cp "$S3B/zz_s3b_classify_test.go" "$PKG/" && chmod -R a+rX "$PKG"
cd "$REPO"
GO_LAB_BUILD=${GO_LAB_BUILD:?set GO_LAB_BUILD} \
BUILDER_EXTRA="--mount type=bind,src=$PKG,dst=/src/internal/forkquery,readonly --mount type=bind,src=$IO,dst=/s3b -e S3B_STORE=/s3b/$3 -e S3B_SCOPE=/s3b/$4 -e S3B_OUT=/s3b/$5" \
  bash docker/go-lab-test.sh -tags cgo,static,s3b_classify -count=1 -run TestS3bClassify -v ./internal/forkquery/ 2>&1 | grep -E "classified|FAIL|^ok|panic|error" || true
