# P-PARSERS T2 deploy (2026-12-03, lab)

Unit: T2, the chat model in canonical parse mode. It covers keywords, questions, metadata and TOC (design
`T2_DESIGN.md`, U1-U12). Merge `ae6482b4a` (branch `p-parsers/t2` at `6e07737a9`) into `spike/go-qdrant-rc1`.

AUTH: the user said "Start at /home/jo/rf/ragflow_go/docs/develop/audits/handover_20261202c_lab_next.md" (its
"Next" item 1 names the route: design, sol review, implementer, astra pass, "then deploy and oracle"), and "I follow
the recommendations" (the lead's recommendation was to deploy on that route). "all yes" answered the lead's decision
list, not the route.

## Reviews
- Design: sol r1 and r2 (`review_t2_r1.md`, `review_t2_r2.md`). The review cap was reached.
- Code:
  - One astra pass, APPROVE WITH CHANGES (`review_t2_code_astra.md`). F1 is fixed in `6715c8d1f`: the replay's enum
    membership is Python's `in` for list, str and dict enums.
  - One sol pass on the fix, APPROVE WITH CHANGES (`review_t2_fix_sol.md`). F1-F3 are fixed in `614393feb`. The
    code-review cap was reached.
- Pins: `T2_PINS.md`. The pin gaps S3, A3 and W9 are closed in `ccafcd3a6`.

## Lead's own verification before the merge (final tree `6e07737a9`)
- Go (`docker/go-lab-test.sh`, worktree): `forkrun`, `forkindex`, `visioncanonical` (with `deepdoc/native`). All ok.
- F1 mutant: the str-enum branch of `pyIn` mutated from substring to equality. `TestReplayMetadataMatchesTheFork`
  FAILS. Killed.
- Lab image `unittest test_canonical_extras`, worktree sidecar mounted: 25 tests OK (680 s).
- Binary: a rebuild from `6e07737a9` into `build-u2adm/bin-p-parsers-t2-final` gives sha256 `2da35f01aa34ffd2…`,
  identical to the implementer's `bin-p-parsers-t2`. So the deployed binary is the reviewed tree.
  - Linker: Ubuntu LLD 20.1.8.
  - `--api`, `--ingestor` and `--admin --help` each print their usage.
- Web: `vite build --mode production` from the worktree (deps `deps-dd5208c0`, lockfile md5 `dd5208c0…`, unchanged by
  T2) into `/home/jo/rf/ragflow-go-lab/web/dist-6e07737a9`.

## Deploy window (22:00:31 to about 22:02Z)
- Preflight at 22:00:24Z:
  - `ingestion_task`: COMPLETED 176, FAILED 16, STOPPED 4; nothing queued or running.
  - Open `task` rows: 31 `artifact_enrichment` at -1, all lane-capped, plus 3 `visual_graph_due`.
  - Rows due a re-run (`"lane":{"cause":"unresolvable_model"`): 0.
- Stopped api, ingestor and admin, then merged. The merge's `internal/`, `vision_sidecar/`, `cmd/` and `web/` are
  identical to `6e07737a9`. There is no schema migration and no `manifest.json` change.
- Binary:
  - Backup of the previous binary (`340d86369ac71faf`, T1):
    `/home/jo/rf/ragflow-go-lab/backups/ragflow_server.pre-p-parsers-t2-20261203T220045Z`.
  - Swapped in with `.new` + `mv -f`, then `up -d --no-deps --pull never --force-recreate api ingestor admin`.
- Chat stub (U6, all-of matching): `compose.chat-stub.yml` was force-recreated, because `chat_stub.py` is a single-file
  bind mount. Its md5 `cd9ea189` matches the repo.
- Web: `current` now points to `dist-6e07737a9` (rollback `dist-da41bb363`), and `ragflow-go-web-web-1` was recreated.
  `GET /` returns 200 and serves `entry/js/index-imMgFkJl.js`, the new bundle's entry (`dist-da41bb363` has
  `index-DJ2q0dRU.js`).

## After the deploy
- All three app containers run `2da35f01aa34ffd2` (`/ragflow-go/bin/ragflow_server`), with 0 restarts.
- `/sidecar/canonical.py`, `canonical_bootstrap.py` and `manifest.json` md5 match the repo in all three.
- Retrieval smoke (`smoke_retrieval.txt`): Psychology, music and TCM each returned http 200 with 30 chunks.
- Log scan (`logs_*.txt`, from 22:00:45Z): 0 hits for `byte drift|traceback|panic|stack overflow` or a tab-separated
  `error` level.
- **Post-deploy parse (22:05:28 to 22:07:21Z):** the T1 figure fixture on a throwaway fork-profile dataset
  (`t2post`), under the T1 oracle user. Tenant chat and image defaults were set by SQL to a stub-backed OpenRouter row
  (as in T1's O1). The dataset profile had `image_context_size` 0 and `auto_keywords` 3. The stub default reply was
  `DESC-DEFAULT`.
  - COMPLETED, 3 chunks, in 110 s; the plan, canonical and index children were each admitted and reaped.
  - The stub got 5 requests: 2 image requests and 3 keyword requests, all answered with 200.
  - All 3 points carry `important_kwd` `["DESC-DEFAULT"]` (lab Qdrant scroll). Their `doc_type_kwd` shape (one text,
    two `table`) matches T1's `o1e/lab/text_points.json`.
  - This exercises plan, admit, parse and index on the deployed pair, with T2's chat slot live. It is not a fork
    comparison.
  - Cleanup: the dataset was deleted, the instances and providers were torn down, and the defaults were reset. The
    oracle user has 0 datasets.
- Log rescan up to 22:08Z (`logs_*.txt`, covering the parse): 0 hits.
- Open `task` rows after the deploy are unchanged (31 + 3). No re-run was expected (`enrichmentRulesVersion` 3→4
  re-arms only `failed` or `refused` causes, and all 31 rows are `lane`).

## Known divergence (recorded, accepted by design)
- Deviation 5 (`T2_PINS.md`): where the fork's `enforce_declared_keys` raises (a TypeError on a schema property or
  enum the fork cannot evaluate), the fork fails the document. The lab logs the replay error
  (`fork_document.go:282-284`), and the document ends DONE without that metadata write.
- Admission still runs before the purge (`runner.go:377` vs `:406`). The document row's reset and lease writes precede
  admission; this is pre-existing T1 behaviour (astra N2).

## Not verified yet
- The full lab-image module loop on the deployed checkout was not run. Only `test_canonical_extras` (the T2 module)
  ran, on the worktree before the merge. The sidecar tree is identical.
- **U8 oracle (O1-O4b): not run.** The harness is committed (`6e07737a9`), but the fixture `oracle_t2/make_t2_pdf.py`
  is not fit. DeepDOC detaches a lone punctuation glyph into its own box, so F-FIX fails on all four probed layouts
  (`T2_PINS.md`, U8). Next: one probe of a block with no punctuation at all, then the run. The oracle user
  `t1-oracle@lab.invalid` is deleted after it.
- Cloud mode (no LLM cache) is not exercised; only the stub is.
- Open pin gaps from the implementer: the `chat2` seed branch has no pin. `cases.py` phrase matching is checked against
  the prompt templates, not against a rendered request.
