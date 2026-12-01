# Lab handover 2026-12-01 (a) → next lab session

Supersedes `handover_20261130f_lab_next.md`. The runtime is unchanged: api, ingestor and admin run Go `27e0bc2b`; web
`dist-da41bb363`. This session is the only writer of the production bug register.

## Since (2026-11-30 f)

- RC-357 Qdrant probe run for prod (`audits/rc357_qdrant_probe_20261201/`, `88bebf170`). Prod took it into its design
  (`052fff38f`).
- RC-267 step 4: the lab enumeration is done and reviewed (`audits/rc267_step4_lab_enum_20261201/README.md`,
  `1c8a4ebcd`). sol r1 answered REVISE (F1-F12, all applied); sol r2 answered APPROVE WITH CHANGES (R2-1..R2-5, all
  applied). The review cap is reached.
  - Prod pin `108911185`; ragflow_p1 HEAD `052fff38f` differs in docs only.
  - Vendored-byte check of the 84 step-4 files (`hunkclass.py`): 35 apply clean, 13 are on an older base, 5 carry a
    lab change, 31 are not vendored.
  - Go has 26 production `_vision"` literal lines. Every builder uses the generation-0 or the legacy form. Gates fail
    closed on a gN name; the purge, availability and drop helpers skip it silently. Enrichment reads the name before
    the tenant lock (`forkrun/enrich.go:297-319`).
  - The boundary: Go and the vendored code each derive the name, and the gateway compares them exactly. A generation
    therefore has to reach both the Go attempt and the vendored task dict. `canonical_answer` reaches N21/N22.
  - Live lab: 9 gen-0 per-dataset vision collections, every one with a dataset row, no legacy collection.
- Registered RC-376 (lab form of RC-357: W5, W6, W8, W9 in the Go settings route) and RC-377 (Go PageRank store: a
  swallowed `ErrIndexNotFound`, a retry cannot repair, an overstated retry message). RC-375 lab reach added (the
  propagation does not reach).

## Next (lab)

1. RC-267 step 4 design, on the plan→review route (sol). It starts from enumeration §8:
   - the generation carrier: the shared `knowledgebase` column as in prod, or `fork_dataset_profile` next to
     `settings_generation`;
   - the Go name helper, the golden v2 vendoring and bind (R4/R5);
   - the vendored hunks: 35 clean, 5 lab-change files to re-apply;
   - E1-E4;
   - RC-376 together with prod RC-357 D2/D3/D5, which prod is still implementing. Expect a second vendor delta on
     `dataset_api_service.py` and `vision_rag.py`.
2. Items 2-6 of `handover_20261130f_lab_next.md` "Next" carry over unchanged (RC-370 operator decision, RC-372,
   RC-353 residuals, RC-374), and so do that handover's carried items.
3. RC-377 is a small Go fix independent of step 4, if the operator wants it first.

Waiting on others: unchanged from `handover_20261130f_lab_next.md`.
