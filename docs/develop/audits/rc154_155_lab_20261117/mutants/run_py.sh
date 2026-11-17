#!/usr/bin/env bash
# Unit 4 Python mutants (lab image, staged sidecar copies): "<name> <sidecar file> <targets>". Every mutant was
# KILLED on 2026-11-17 (p13 kills through LabCallCapTests' setUpClass: the unarmed helper raises).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
U="test_canonical_enrich.CallFactsTests test_canonical_enrich.ResourceBundleTests test_canonical_enrich.ResourceCallsTests"
L="test_canonical_enrich.LabCallCapTests test_canonical_enrich.CvModelNoteTests"
CV=vendor/rag/llm/cv_model.py
"$HERE/pymut.sh" p14 canonical_enrich.py p14 test_canonical_enrich.ResourceWireGoldenTests
for p in p2 p3 p4 p5 p6 p7; do "$HERE/pymut.sh" $p canonical_enrich.py $p $U; done
for p in p9 p10 p12; do "$HERE/pymut.sh" $p canonical_enrich.py $p $L; done
for p in p8 p8b p11 p13; do "$HERE/pymut.sh" $p $CV $p $L; done
"$HERE/pymut.sh" p1 canonical_enrich.py p1 test_canonical_enrich.LabEnrichTests
# Code review r1: F1 through the fork's real @timeout batch_encode, F6 on Zhipu4V's raising handler.
"$HERE/pymut.sh" pf1 canonical_enrich.py pf1 test_canonical_enrich.LabBatchFailureTests
"$HERE/pymut.sh" pf6 canonical_enrich.py pf6 test_canonical_enrich.LabCallCapTests
"$HERE/pymut.sh" pf1a canonical_enrich.py pf1a test_canonical_enrich.LabBatchFailureTests
"$HERE/pymut.sh" pf1b canonical_enrich.py pf1b test_canonical_enrich.ResourceCallsTests
