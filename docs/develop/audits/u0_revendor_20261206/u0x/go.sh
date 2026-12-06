#!/usr/bin/env bash
set -u
export GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision
for s in before:/home/jo/rf/ragflow_go after:/home/jo/rf/ragflow_go-u0; do n=${s%%:*}; R=${s#*:}
  cd $R && flock /home/jo/rf/ragflow-go-lab/build-u2adm/.unit.lock timeout 3600 bash docker/go-lab-test.sh -v ./internal/deepdoc/parser/pdf/layout/ ./internal/entity/models/ ./internal/forkanswer/ ./internal/forkeval/abstain/ ./internal/forkeval/jobs/ ./internal/forkeval/store/ ./internal/forkeval/symbols/ ./internal/forkquery/ ./internal/forkquery/route/ ./internal/forksettings/ ./internal/ingestion/forkindex/ ./internal/ingestion/forkrun/ ./internal/ingestion/service/ ./internal/pyvalue/ ./internal/service/ ./internal/service/dataset/ ./internal/service/nlp/ ./internal/visioncanonical/ > /tmp/claude-1000/s/326946751973/scratchpad/u0x/go_$n.txt 2>&1; echo "$n exit $?" >> /tmp/claude-1000/s/326946751973/scratchpad/u0x/go_exit.txt
done; echo DONE >> /tmp/claude-1000/s/326946751973/scratchpad/u0x/go_exit.txt
