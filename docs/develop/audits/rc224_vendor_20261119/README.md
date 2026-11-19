# RC-224 lab port — vendor fork `3aad236e8` (invariant 246), 2026-11-19

Register RC-224: `_strip_fallback_answer_text` collapsed every paragraph break of a referenced answer. Fix in
ragflow_p1: `cdc76e8fb` → `061b6b9dc` (sol r1) → `3aad236e8` (sol r2 closure); not deployed in prod.

Branch `lab/rc224-vendor` in the worktree `/home/jo/rf/ragflow_go-rc224` (the main checkout's `vision_sidecar` is
bind-mounted live; a vendor byte change before the recreate would kill workers).

## Unit

- Input: fork commit `3aad236e8`. Only the three RC-224 commits touch `api/db/services/vision_pipeline.py` since the
  vendored `488e7379c`; no new imports, no changed `def` signatures (`git diff 488e7379c 3aad236e8`). The fork range's
  other code changes are separate ports and not taken here: `rag/llm/chat_model.py` (RC-210/212) and
  `web/src/utils/chat.ts` with its tests (RC-201, already in the lab web since `c91758fe2`).
- `vendor_tool.py update --commit 3aad236e8 --path api/db/services/vision_pipeline.py --path
  test/unit_test/api/db/services/test_strip_fallback_answer_rc224.py`: updated 1, new 1; closure introduced 0,
  resolved 0 (residue unchanged); `tests_required` 55 files (`tests_required.txt`); the forktest runs take 53 (two
  fail collection on `api.apps` config in both trees).
- `test_vendor.py`: `RC224_COMMIT`; `PER_FILE_COMMITS` moves `vision_pipeline.py` from `488e7379c` to `3aad236e8`
  and adds the pin file.
- Failure state: any check below failing, or a recreate/verify failure → nothing merged or the merge reverted and the
  services recreated on the previous tree.

## Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py verify` | verified, 1362 files | — |
| `vendor_tool.py provenance --source ragflow_p1` | 1362 checked; 2 files at `3aad236e8` | `provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 104 passed, 8 skipped | `host_pytest.txt` |
| Lab-image `test_vendor` (worktree mounted at /sidecar) | 58 OK (4 skipped) | `lab_test_vendor.txt` |
| `forktest.sh` on `tests_required` minus 2 files failing collection on `api.apps` config (both trees), before (main checkout, without the new pin file) | 2 failed, 1554 passed | `forktest_before.txt` |
| The same, after (worktree, with the pin file) | 2 failed, 1588 passed (+34 = the RC-224 pins); same 2 failures (`test_text_sparse_inv172.py` chunk-API pair, pre-existing) | `forktest_after.txt` |
| pyright (lab config) | worktree: 6 errors, all in files this change does not touch (5 unresolved third-party imports, 1 `HTTPResponse._body` attribute error in `tools/golabinfra/probe.py`); the main checkout is 0/0; rerun there after the merge | `pyright.txt` |

Sol diff review (`review_sol_diff.md`): SHIP WITH FIXES — vendored bytes, manifest and `test_vendor.py` consistent;
no companion file needed (`dialog_service.py` is unchanged in the fork range); three record wording fixes (the
`tests_required` count, the pyright error kinds, the range's other changes), folded here.

## Deploy (2026-11-19 11:54Z)

- Preflight: 0 active ingestion tasks; `task` rows only the 3 idle `visual_graph_due` markers.
- Merge `916a35230` into the main checkout, then at once `docker compose -f docker/compose.go-app.yml up -d
  --force-recreate api ingestor admin`.
- In each container `vendor_tool.py verify` → verified; `/sidecar/manifest.json` sha256 equals the repo's
  (`67830214ef76…`); 0 restarts.
- Retrieval smoke 3/3 (Psychology, TCM, music: code 0, 30 chunks each). Logs (raw, not RTK-summarised) since the
  recreate: 0 `byte drift|traceback|panic` lines in api, ingestor, admin. pyright (main checkout) 0/0.
- Browser (`rc201_latex_20261119/smoke_render.py`, stub chat, nothing paid): PASS (0 KaTeX errors, Δ, 2+2 rows). The
  stored answer now keeps its two `\n\n` breaks (`smoke/stored_answer.txt`, before: 0); the screenshot shows the
  aligned and matrix blocks on their own lines (`smoke/answer.png`).
- Observed, pre-existing, not RC-224: `preprocessLaTeX` emits `$$…$$` on one line, which remark-math renders as
  inline-size math, so a display formula is not centred. Recorded in the handover as a candidate.
