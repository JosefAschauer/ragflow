#!/usr/bin/env bash
# Run the qdrant ChunkStore integration tests (tag `integration`,
# internal/engine/qdrant TestChunkStoreLive*) through go-lab-test.sh against the
# lab's qdrant-go, following go-lab-mysql-it.sh:
#   - qdrant-go is reached only at its address on the internal network
#     ragflow-go-lab_qdrant-go-private (never localhost:6333, which is
#     production's Qdrant); the test container joins that network only;
#   - U7IT_RUN is a fresh run id; the tests write only collections named
#     chunks_ragflow_u7it<run>_<dataset>, refuse to start when one exists, and
#     delete exactly those in their cleanup;
#   - an EXIT trap lists the collections once more from a throwaway curl
#     container on the same network and deletes any left with the run prefix
#     (and nothing else), then removes the test container by its name.
# Usage: go-lab-qdrant-it.sh [go test flags]   (env as go-lab-test.sh)
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
qdrant_ctr=qdrant-go
lab_net=ragflow-go-lab_qdrant-go-private
curl_img=${U7IT_CURL_IMAGE:-curlimages/curl:8.10.1}
[ "$(docker network inspect -f '{{.Internal}}' "$lab_net")" = true ] || { echo "refused: $lab_net is not an internal network" >&2; exit 2; }
qdrant_ip=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$lab_net\").IPAddress}}" "$qdrant_ctr")
[[ "$qdrant_ip" =~ ^(10|172|192)\.[0-9.]+$ ]] || { echo "refused: $qdrant_ctr has no private address on $lab_net ($qdrant_ip)" >&2; exit 2; }
U7IT_RUN="r$(date -u +%Y%m%d%H%M%S)$$"
U7IT_RUN=${U7IT_RUN:0:24}
[[ "$U7IT_RUN" =~ ^[a-z0-9]{8,24}$ ]] || { echo "refused: run id $U7IT_RUN" >&2; exit 2; }
prefix="chunks_ragflow_u7it${U7IT_RUN}_"
endpoint="http://$qdrant_ip:6333"
qcurl() {  # curl from a throwaway container on the internal network only
  docker run --rm --network "$lab_net" --read-only --cap-drop ALL "$curl_img" -sS -m 20 "$@"
}
cleanup() {
  local rc=$? left
  set +e
  docker rm -f "u7it_${U7IT_RUN}_run" > /dev/null 2>&1
  left=$(qcurl "$endpoint/collections" | grep -o "\"name\":\"${prefix}[A-Za-z0-9_-]*\"" | cut -d'"' -f4)
  for c in $left; do
    [[ "$c" == "$prefix"* ]] || continue
    echo "lab qdrant: deleting leftover $c"
    qcurl -X DELETE "$endpoint/collections/$c" > /dev/null || { echo "lab qdrant: cleanup FAILED for $c" >&2; [ "$rc" = 0 ] && rc=3; }
  done
  echo "lab qdrant: run $U7IT_RUN done (prefix $prefix)"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
echo "lab qdrant: $endpoint on $lab_net, version: $(qcurl "$endpoint/" | grep -o '"version":"[^"]*"')"
export U7IT_QDRANT_URL="$endpoint" U7IT_RUN
export GO_LAB_TEST_NETWORK="$lab_net"
export BUILDER_EXTRA="--name u7it_${U7IT_RUN}_run -e U7IT_QDRANT_URL -e U7IT_RUN -e RAGFLOW_GO_TAGS=integration ${BUILDER_EXTRA:-}"
bash "$REPO/docker/go-lab-test.sh" -run 'TestChunkStoreLive' "$@" ./internal/engine/qdrant/
