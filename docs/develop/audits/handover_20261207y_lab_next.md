# Lab handover 2026-12-07y → next lab session

Supersedes `handover_20261207x_lab_next.md`. Its "Next" items 2-4 (by reference to `handover_20261207w_lab_next.md`),
07w's binding line and both files' process notes stay binding in full. This file replaces 07x "Done" and item 0.

## Done this session (WP17 step 1, D3 part 2 item 1 remainder; `audits/upstream_delta_v110_20261207/`)

- **L48 attribution settled** (`6557e4be1`). `file_folder.go:813` and `document_upload.go:327` blame at the tag to
  `d9e359d48`, which is an ancestor of `db1cd5929`: lab divergence, no candidate. The three unverified sites are
  base-present or unchanged.
- **Adjacency recheck** (`6557e4be1`). The new `d3_adjacency_check.py` uses an ordered, unstripped-subsequence test.
  The positive controls `d6fd68a88` U4 and `4572889e8` U5 fail, as they should. 22 of 23 rows pass;
  `079d05177` U5 is now `re-seat` (it wraps the v1.0.0 hydrate call). No new `yes`.
- **Route-around 2** (`c9629aba9`, corrected in the close-out commit). Engine chunk mutations, L87, L31 and the
  startup migrations. The explorer's output is `d3_routearound2.md` (families 2-3 partial); the lead's reads are in
  DESIGN "Route-around result 2". **No new `yes`.**
  - **`af492ba97` U4 stays `no`.**
    - `c9629aba9` recorded it as `yes`; the close-out reverted that.
    - Its v1.0.0.2 migration rewrites flat `parser_config` keys only in `knowledgebase`, `document` and canvas
      rows. Fork settings live in `fork_dataset_profile` and `fork_document_config`.
    - A read-only lab query found the 27 fork datasets' `knowledgebase` rows and their 116 `document` rows in
      node shape, with no flat keys. The lab marker is `v1.0.0.1`.
  - **`807b1c7c0` U5 stays `no`.** In this tree the CE `chunkversion` stub returns no open ids, and the fork result
    carries no `TenantID`. Named for D5: the delete is live in an ee build.
  - **Callee-refused or unreached.**
    - Refused by the bounded engine: the compile deletes and updates, the `SwitchChunks` revert, and the wiki
      `UpdateChunks`.
    - `DeleteWikiPages` has no CE caller.
    - `pipeline_executor` is not reached by fork documents (HEAD `ingestion_service.go:1386`).
  - **Startup migrations.** None of the new or changed migrations writes a guarded-family table (pattern grep).
- **Gates** (all exit 0):
  - `merge.py`: 738/738, 145 overrides;
  - `rescore_diff.py … d3_causes.tsv`: 13 flips, all caused;
  - `d3_sweep_check.py`: 64 sweep, 31 manual, 2 caused;
  - `d3_adjacency_check.py`.
- **Counts:** unchanged from 07x, 35 `yes` rows: P-DEPLOY 16, P-PARSERS 7, P-RFCHAT 16, P-SYNC 4, P-XLANG 2. All five
  packages are still **WAIT/ADOPT**.

## Next (lab)

0. **Two small leftovers from item 1, before item 2.** They are open in DESIGN "Route-around result 2".
   - **L30 raw engine-search callers.** New `agentic_rag` code (for example `compiled_evidence.go`
     `claimSearchRows`, `locate_search.go`) builds `enginetypes.SearchRequest` and calls engine `Search` directly,
     not nlp `Search`, so HEAD's `guardFork` does not cover it.
     - Enumerate the tag's non-test callers of the engine's `Search` outside `internal/service/nlp`, and mark which
       are new.
     - For each new caller, check whether a fork-profile dataset reaches it at HEAD-equivalent code
       (`forkQdrantRouter.Search` / `surfaceOfScope` decide the surface).
     - Apply the route-around rule.
   - **L87 by guard host.**
     - Compare the tag's callers of `validateCreateDatasetIDs` and `validateRESTDatasetIDs` with the stored
       dataset-set savers (dialog, search, canvas DSL, Dify, memory).
     - Read the chat and search savers yourself: "base-present" is still the explorer's claim.
     - The earlier token grep was case-sensitive and missed `KBIDs`.
1. **Items 2, 3 and 4 of `handover_20261207w_lab_next.md`, unchanged** (item 2 verifies the 35 `yes` rows).
   - D5 additions from this session:
     - the `807b1c7c0` ee-only delete;
     - `4572889e8` `recordParseVersion` on fork documents (its version reservation and version-row writes are
       unread);
     - `af492ba97` runs once after the merge over the fork datasets' node mirror only;
     - the L87 limit.

## Process notes

- **Advisor: 3 calls.**
  - Start.
  - Before the `807b1c7c0` flip: it stopped a premature `yes`, because the CE stub decided the row.
  - At close: it asked for the lab-row read that overturned `af492ba97`, the two undisposed engine sites, the
    migration writer class, and two overclaims in the wording.
- **Lesson.** A route-around `yes` needs the guarded data read, not only the writer. `af492ba97` looked like an L31
  bypass until the query showed that fork settings live in their own tables.
- **Explorer**: one run, about 150k tokens. Family 1 was good. Families 2-3 were thin, and some line numbers did not
  match the tag. Brief future explorers on guard-host enumeration rather than token greps.
- 07w and 07x notes stand: assert `git diff --quiet HEAD -- out_*.jsonl` before `merge.py`; the RTK `git log` trap
  is still not written to memory; `AGENTS.md` in the working tree is not ours.
- Register sweep: no fork-side defect found (audit work only; the lab query also rules out a present parser-config
  migration defect).
