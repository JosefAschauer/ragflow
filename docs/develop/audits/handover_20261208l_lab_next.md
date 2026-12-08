# Handover 2026-12-08l (lab session): WP17 U3 layer 5 round 3e staged; next is layer 6

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, HEAD `72032afa8`,
  `MERGE_HEAD` `43ee1ef65`). The working tree equals the index, which is tree `974747904`.
- **Current snapshot: `refs/wp17/u3-l5r3e` = `5083d9d7a`** (it supersedes `632851f08`; parents `72032afa8`, `v1.1.0`). Previous: `u3-l5r3d` =
  `6e39f64a6`.
- **Index danger, unchanged:** never run `merge --abort`, `reset`, `checkout`, `restore`, `stash` or `add -A` in the
  worktree. Stage by path. To recover: `git read-tree <snapshot>`.
  - Snapshot recipe: `git commit-tree <tree> -p 72032afa8 -p 43ee1ef65 -m ...`, then `git update-ref
    refs/wp17/<name> <sha> ""`.
- **Known red after 3e:**
  - `cmd/fork_abstain_test.go:41`: the tag's `HelpFlag *bool` (layer 6). `./cmd/...` stays in every compile gate as a
    known FAIL.
  - `deepdoc/native` under the `integration` tag: missing gitignored fixtures (known since 3d).
- **`tools/buildguard` is green.** It joins every later gate (Q-BG): code restored from HEAD can bring matching
  comments back.
- **Environment:** as in 08h/08k.
  - Runner: `inputs/u3/wp17run.sh`.
  - 3e gate script (adds `engine/qdrant`, `entity` and `ingestion/forkindex` to the no-tag compile):
    `u3-work/l5/r3e/run_gate.sh`.
  - Mutant runner: `u3-work/mutate.sh` with `MUT_ROOT=.../u3-work/l5/<round>`. Its summary filter misses
    `_test.go:NN:` lines, so read `mut/<id>/run.log`.
  - HEAD reads: `git -C /home/jo/rf/ragflow_go-wp17 show 72032afa8:<path>`.
- **CodeGraph:** run `codegraph sync /home/jo/rf/ragflow_go-wp17` before each sub-round. It misses interface dispatch,
  func fields and method values; back those with a literal grep (the implementer has no Serena). Never cut an
  enumeration with `head`.
- **Brief template:** `u3-work/l5/r3d/brief.md`. It has a lead baseline run first, per-item facts, decisions the lead
  settles before launch, and production mutants for tests that were never green. Subagents cannot write report
  files: the lead saves their reply into `inputs/u3/`.
- **Reviewer:** agy Neon is the default (memory `feedback_neon_default_reviewer.md`). Setup that works in this
  worktree: the U0/RV allowlist with `read_file` prefix rules, the diff in the scratchpad, and `--add-dir` for the
  worktree and the scratchpad.

## Next, in order
1. **Layer 6 and the rest,** as in 08f item 3, plus the 08g-08j additions:
   - `HelpFlag`;
   - the chatter retrieval adapter;
   - U3-end: binary `--help` and `ld.lld` in the app image;
   - U3-end: the API smoke with one agent-tool retrieval of a fork dataset (`f1-c`; also 3b's Q-TT (ii));
   - the rest-of-U3 sidecar-backed run: RV-4 (b) `TestIntegrationForkPatchRefusesAChunkMethodOutsideTheForkSet`
     (never run) plus layer 4's two fork-validator tests;
   - U14: the router comment and the `ee` route collision; the 3b tag-file records; `TestCreateUserNickname` U+2018;
     the C23 consequence.
2. **New from the 3e review** (pre-existing, `report_layer5_r3e.md` "Review"):
   - **(a)** `service/chat_duplicate_ids_test.go:128`: the comment, and possibly the test, assume the fork passes
     non-str session ids to its ORM. The vendored `chat_api.py` rejects them first (`Invalid session id …`, F-Q-17).
     Check the test's assertions against the vendor. If the lab behaviour differs, it is a parity defect: a register
     entry (the lab is the register writer).
   - **(b)** `forkquery/route/auth.go:21`: `AuthStore` claims every `_load_user` read, but it omits the beta-token
     branch (`__init__.py:176-178`). Check whether the route accepts beta auth.

## Done this session
- **Round 3e:**
  - Advisor pass, then lead-implemented.
  - Gate green.
  - Regular-tier codex review; its one Low finding was fixed and re-gated.
  - Staged by path and snapshotted.
- **Record:** `inputs/u3/report_layer5_r3e.md`. The ledger checkpoint and this handover are in one docs commit.

## Binding carried forward
- Everything in 08h "Binding carried forward", plus the 3a-3e rulings.
