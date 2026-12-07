# Lab handover 2026-12-07zzz → next lab session

This file supersedes `handover_20261207zz_lab_next.md`. The following stay binding in full:
- 07w's binding line and the process notes of 07w, 07x, 07y, 07z and 07zz;
- 07w "Next" items 3 and 4;
- 07y's D5 additions, and the ones that 07z and 07zz added.

This file replaces 07zz "Done" and "Next".

## Done this session (WP17 step 1, 07w item 2 part 5; `audits/upstream_delta_v110_20261207/`)

**07w item 2 is closed.** The DESIGN entry is "Part 5: the two limits closed".

### Commits

- `bcbe84754`, part 5:
  - New `d3_rdel_dellines.py`, with its output `d3_rdel_dellines.tsv`. For each commit it lists the deleted
    non-stub, non-test Go lines that blame places at v1.0.0 (`-C -C`), plus every `!ee` stub file.
  - Four explorers read the stub bodies and hunks; their tables are in `d3_rdel_hunks.md`.
  - The 21 `new-hook-unverified` keys are now 20 `new-hook` and 1 `unit` (`0976cf30e` U4). The class is retired
    in `d3_rdel_check.py`.
  - **New `yes`: `0976cf30e` U5_INGEST (R-del).**
    - `DeleteDocumentGraph` loses its v1.0.0 dataset check. The replacing hook `checkDocumentGraphWrite` has a CE
      stub that returns nil.
    - At the tag, the route checks authentication only.
    - HEAD routes it at `router.go:449`, and no lab gate covers it.
  - New `d3_rename_followups.tsv` (item 1b).
    - There are four post-rename commits: `22ea6f46d`, `deb00e3c6` and `753c8f94e` on `user_delete.go`, and
      `a18c60ba1` on `datasetartifact/service.go`. They were merged by hand.
    - No verdict changes, so teaching `d3_labconflict.py` to follow renames is not needed.
- `963f9eff0`, the advisor's close checks:
  - New `d3_rdel_permlines.tsv`: the 42 deleted permission lines, each with its CE counterpart at `43ee1ef65`. The
    split: 36 paired, 2 operation arguments, 2 not checks, 1 in-place policy change outside R-del, and 1 the
    `yes`.
  - This corrects part 5's "41 of 42 paired".
  - Two things the agents had only claimed are now verified:
    - `2205244c4`'s delete-all still checks each session (`chat_session.go:331`);
    - the four `d913e2dab` handler dataset checks run in the services those handlers call.

### Counts and checks

- **24 `yes`**: P-DEPLOY 6, P-PARSERS 6, P-RFCHAT 15, P-SYNC 2, P-XLANG 2. All five packages are still
  **WAIT/ADOPT**.
- Checks, all exit 0:
  - the `out_*.jsonl` assert;
  - `d3_overrides.py`: 170;
  - `merge.py`: 738/738, 170 overrides;
  - `rescore_diff.py … d3_causes.tsv`: 23 flips, all caused. The `0976cf30e` U5 row returned to its 12-01 value,
    and its cause line was dropped;
  - `d3_sweep_check.py`;
  - `d3_rdel_check.py`: 65/65;
  - `d3_sites.py`, run from the repository root: `d3_sites.tsv` unchanged;
  - `d3_adjacency_check.py`: 22 rows, 0 failing.

## Next (lab)

1. **07w item 3, unchanged.** The 185 non-`replaces` changes in `rescore_diff.tsv` (112 `lab_conflict`, 73 `kind`)
   still need causes, by check or by rule.
2. **07w item 4, D5 `REPORT.md`.** On top of the 07w, 07y, 07z and 07zz D5 lists, it now also names:
   - **must-keep for step 2:** the lab keeps a CE permission check on document-graph delete. Merging `0976cf30e`
     as written leaves `DELETE /datasets/:id/documents/:id/structure/graph` authenticated only. Reporting it
     upstream is the operator's call; raise it with them.
   - **access changes at the tag** (DESIGN part 5, "D5 additions"):
     - `2205244c4`: session create checks `Use`; GetSession checks `Update`; delete-all checks each session. The
       claim that CE tenant members lose session reads is **unverified**.
     - `d913e2dab`:
       - the provider lookup accepts any same-tenant provider;
       - credential masks are shown to every reader;
       - handler dataset checks move into the services, and run only when the document list is non-empty;
       - the claim about `CheckDocumentWrite`'s AND semantics is **unverified**.

   Then one Neon round, then WP17 step 2 (astra on the merge plan).

## Process notes

- **Advisor: 3 calls** (start, mid, close).
  - Start: a pure insertion can still refuse a v1.0.0 path, so read every stub body. Also fix the script's two
    filters: the build line sits below the licence header, so a 5-line scan missed every stub; and blame needs
    `-C -C`.
  - Mid: classify by the rule's own trigger (no-op stub ⇒ R-del). A permissive stub can be exactly how a check is
    lost, so sweep every deleted permission line.
  - Close: two pairings were the agents' claims, not checked; the sweep table lived only in the scratchpad; the
    "41 of 42" count was wrong. All were fixed in `963f9eff0`.
- **Run `d3_sites.py` from the repository root.** Run from the audit directory, git resolves its pathspecs
  relative to it, every `up_stat` silently comes out as 0, and the file churns about 2,200 lines. This session hit
  that and reverted by rerunning from the root. The note is in DESIGN "Tooling changes".
- The explorers (sonnet) were useful for the volume. Their hook-replaced and restrictive claims needed lead checks
  at the tag; one of them (the graph-delete nil hook) was the `yes`.
- The RTK trap from 07u is still not written to `feedback_shell_wait_traps.md`. This session, RTK also mangled a
  plain `diff`/`grep -c` over scratch files; use `rtk proxy` or Python for evidence comparisons.
- `AGENTS.md` in the working tree is not ours, so stage named paths only.
- **Register sweep:** audit work only.
  - The graph-delete finding is an upstream defect at the tag, not a fork-side one. Lab HEAD still has the
    v1.0.0 dataset check (`handler/dataset_artifact.go:503`, `datasetOwner`), so nothing goes to the register.
  - No prod relay arrived this session.
