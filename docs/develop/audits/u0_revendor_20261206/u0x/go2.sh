#!/usr/bin/env bash
set -u
export GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision
for s in before:/home/jo/rf/ragflow_go after:/home/jo/rf/ragflow_go-u0; do n=${s%%:*}; R=${s#*:}
  cd $R && flock /home/jo/rf/ragflow-go-lab/build-u2adm/.unit.lock timeout 3600 bash docker/go-lab-test.sh -v ./internal/admin/ ./internal/agent/retrievalbridge/ ./internal/channels/ ./internal/dao/ ./internal/forkquery/labdata/ ./internal/handler/ ./internal/handler/components_testpkg/ ./internal/ingestion/forkrun/ ./internal/ingestion/service/ ./internal/ingestion/task/ ./internal/router/ ./internal/server/api/ ./internal/server/bootstrap/ ./internal/server/ingestor/ ./internal/service/chunk/ ./internal/service/dataset/ ./internal/service/document/ ./internal/syncer/ > /tmp/claude-1000/s/326946751973/scratchpad/u0x/go2_$n.txt 2>&1; echo "$n exit $?" >> /tmp/claude-1000/s/326946751973/scratchpad/u0x/go2_exit.txt
done; echo DONE >> /tmp/claude-1000/s/326946751973/scratchpad/u0x/go2_exit.txt
