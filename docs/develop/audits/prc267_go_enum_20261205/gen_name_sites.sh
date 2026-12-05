#!/usr/bin/env bash
# Regenerates name_sites.txt (Go vision-collection name literals, production code) at the current HEAD.
# Run from the repository root: bash docs/develop/audits/prc267_go_enum_20261205/gen_name_sites.sh
set -euo pipefail
out=docs/develop/audits/prc267_go_enum_20261205
{ echo "# HEAD $(git rev-parse --short HEAD)"; git grep -n '_vision"' -- 'internal/*.go' 'cmd/*.go' ':!*_test.go'; } > "$out/name_sites.txt"
{ echo "# HEAD $(git rev-parse --short HEAD)"; git grep -n '_vision"' -- 'internal/*_test.go' 'cmd/*_test.go' | cut -d: -f1 | sort | uniq -c; } > "$out/name_sites_tests.txt"
wc -l "$out/name_sites.txt" "$out/name_sites_tests.txt"
