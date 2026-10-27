#!/usr/bin/env bash
# S3b: classify a recorded store log with the gateway's checks (zz_s3b_classify_test.go overlaid on a copy of
# internal/forkquery; its build tag s3b_classify keeps it out of every other build). Usage: classify.sh <store.jsonl> <scope.json> <out.jsonl>  (paths under s3b/)
set -euo pipefail
S3B=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$S3B/../../../../.." && pwd)
PKG=${TMPDIR:-/tmp}/s3b_forkquery_pkg
rm -rf "$PKG" && cp -r "$REPO/internal/forkquery" "$PKG" && cp "$S3B/zz_s3b_classify_test.go" "$PKG/" && chmod -R a+rX "$PKG"
cd "$REPO"
GO_LAB_BUILD=${GO_LAB_BUILD:-/home/jo/rf/ragflow-go-lab/build-rc2} \
BUILDER_EXTRA="--mount type=bind,src=$PKG,dst=/src/internal/forkquery,readonly --mount type=bind,src=$S3B,dst=/s3b -e S3B_STORE=/s3b/$1 -e S3B_SCOPE=/s3b/$2 -e S3B_OUT=/s3b/$3" \
  bash docker/go-lab-test.sh -tags cgo,static,s3b_classify -count=1 -run TestS3bClassify -v ./internal/forkquery/ 2>&1 | grep -E "classified|FAIL|^ok|panic" 
