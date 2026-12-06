# Review: t1_rerun/DESIGN.md (codex gpt-6.2-sol, default profile; findings spot-verified)
C1 VACUOUS Medium: empty exports pass (oracle_compare.py:55-80 diffs/loops over ids; 0 checked). Require 3 points / 9 vectors per side (12-02 counts).
C2 GAP Medium: pre-R1 control discriminates the symptom (page 1 -> 2) but not attribution to the pn+1 writer; identify beta by caption.
C3 GAP Medium: stub first-match (chat_stub.py:336-340) -> a prompt with both markers hits ALPHA; check raw prompt markers per figure.
C4 GAP High: hash multisets tie prompt+image pairs, not which oracle object is beta; "non-trivial pixels" does not identify the 5-bar chart. Decode beta request image, match hash in lab; claim only "crop sent to model".
C5 OK.
C6 GAP Medium: "figure points differ" passes if both figures take one marker; assert per-caption exact description.
C7 GAP High: lab log grep vacuous: canonical.py:666-669 dup2 stdout/stderr -> /dev/null, no handler configured in the child; INFO line at landscape.py:166 only visible in oracle (oracle_run.py:293). Text equality does not observe the rotation decision. Need per-page decision captured on the parser render path (pdf_parser.py:1888) + a positive rotation control.
Verdict: SHIP WITH FIXES
