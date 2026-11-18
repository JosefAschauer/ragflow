# RC-192 Unit B review (609279e87) — in progress
- Impact: codegraph callers preprocessLaTeX -> 5 render callers + chat.test.ts (matches brief).
- Prod parity: chat.ts preprocessLaTeX body identical to ragflow_p1 HEAD except char class spelling. PASS.
- Char class: node replay, 3 backslashes + every BMP char, 0 diffs between [[\]()] and [\[\]\(\)]. PASS.
- Tests: prod __tests__ preprocessLaTeX block is a strict subset of lab's (only test-96 comment changed). Pins cover every units.md shape. PASS.
- Comment: replay confirms each sentence ((note) -> $note$, \alpha end, \big) not a closer, padding kept with backslash). PASS; "with a command" slightly narrower than code's "any backslash" (Low, optional).
- Pre-existing, already in register RC-201: \\[2pt] collapses to \[2pt].
- Codex: running.
- Codex gpt-6.1-sol (default profile): exit 0, SHIP, no defects; regex 0 mismatches over UTF-16; 19 cases parity with prod; 7 mutants killed. Tree untouched.
- FINAL VERDICT: SHIP (one optional Low comment wording note).
