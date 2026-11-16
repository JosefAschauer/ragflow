#!/usr/bin/env bash
# Offline build of ragflow-go-jina-native:local on the pinned base image (code review r1 F6).
# The base is production's rf-jina-hf-runtime image with this exact ID; a rebuild under that tag changes torch
# numerics, so the build refuses any other ID. wheels/ must hold the wheels listed in README.md.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
base_id="sha256:1ba661f0e60e5c42ad945a3d75637367cfeebdea106e9c8c2cd5dc55ce699904"
base_tag="ragflow-go-jina-base:1ba661f0e60e"
if ! docker image inspect "$base_tag" >/dev/null 2>&1; then
  source_id="$(docker image inspect rf-jina-hf-runtime:latest --format '{{.Id}}')"
  if [[ "$source_id" != "$base_id" ]]; then
    echo "rf-jina-hf-runtime:latest is $source_id, not the pinned base $base_id" >&2
    exit 1
  fi
  docker tag "$base_id" "$base_tag"
fi
tag_id="$(docker image inspect "$base_tag" --format '{{.Id}}')"
if [[ "$tag_id" != "$base_id" ]]; then
  echo "$base_tag is $tag_id, not the pinned base $base_id" >&2
  exit 1
fi
exec docker build --network none -t ragflow-go-jina-native:local "$here"
