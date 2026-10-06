#!/usr/bin/env bash
# Gate D6 scenario 2: oracle ingests (O1 Dividing the Sky, O2 Conquest window), each layout in its own dataset.
set -uo pipefail
S=/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad
A=/home/jo/rf/ragflow_go/docs/develop/audits/go_applier_20261003
L=$S/d6-live
run() { # label file name overrides
  local label=$1 file=$2 name=$3 overrides=$4
  bash $S/lab6.sh dataset $label > $L/$label.log 2>&1
  local kb=$(python3 -c "import json;print(json.load(open('$S/labwork/lab-state.json'))['datasets']['$label'])")
  local doc=$(bash $S/lab6.sh upload $label "$file" "$name" 2>&1 | tee -a $L/$label.log | awk '/^uploaded/{print $2}')
  python3 $A/d6_config.py $doc $kb "$overrides" | $S/labsql-in.sh
  timeout 7500 bash $S/lab6.sh parse-wait $label $doc >> $L/$label.log 2>&1
  echo "$kb $doc" > $L/$label.ids
  bash $A/d6_audit.sh $doc $S/labpy.sh > $L/$label-audit.txt 2>&1
  echo "$(date +%T) done $label $doc: $(tail -1 $L/$label.log | cut -c1-200)"
}
O1='Dividing the Sky -- Rudiger Plantiko -- d4c9a21d66f6b5843b19fa943e483da3 -- Anna’s Archive.pdf'
O2='history_/The Conquest Of Civilization -- James Henry Breasted -- 1938 -- d8bd47a0fb92098673ee123dc57f0b8f -- Anna’s Archive.pdf'
run o1-docling /oracle/dividing.pdf "$O1" '{"layout_recognize":"Docling","task_page_size":64}'
run o1-deepdoc /oracle/dividing.pdf "$O1" '{"layout_recognize":"DeepDOC","task_page_size":64}'
run o2-deepdoc /oracle/conquest.pdf "$O2" '{"layout_recognize":"DeepDOC","pages":[[97,133]]}'
run o2-docling /oracle/conquest.pdf "$O2" '{"layout_recognize":"Docling","pages":[[97,133]]}'
