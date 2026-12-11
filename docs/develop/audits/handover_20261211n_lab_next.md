# Handover 2026-12-11n (lab session): RC-649 U1 merged; prod relays RC-643/647/669 registered

Supersedes 11m. 11k's state and "Next" items 3-5 still hold. Next free register number: **RC-678**.

## Budget and reviewers

- Reviewer rule as corrected by prod (operator, 12-11): Codex Terra `gpt-6.1-terra` for simple and routine reviews;
  **Sol/Astra are usable now** for harder and hardest work (no reset wait). Only agy Neon waits (Gemini weekly 0.89 %
  left, refresh ~12-13 02Z). agy offers no GPT/Sol model (`agy models`: Gemini + Claude only), so Sol runs via Codex.
- Fable LIMIT RULE from 11k still binds. 5h window was ~85 % and weekly ~87 % at the end of this session.

## State

- Main checkout `spike/go-qdrant-rc1`; `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`; `AGENTS.md` is the
  operator's (unstaged).
- **RC-649 U1 merged** (operator 12-11: merge with the recorded gaps): `037080610c` = `--no-ff` merge of `rc649/build`
  (`4c4c9ee052`); trial merge clean, no overlapping files. On the merged tree:
  `wp17run.sh test -run 'RC649|RemoveDocumentKeepFile' ./internal/service/document/ ./internal/service/file/` → `ok`,
  EXIT=0; full unit run (`wp17run.sh test`) of `internal/service/document`, `internal/service/file` and
  `internal/ingestion/knowledge_compile` → all `ok`, EXIT=0. Integration tier (F1c, P0a-c, R1, R8b) not re-run on the
  merged tree; it passed on the branch and the merge touched no shared file. Lab binary not
  rebuilt or deployed (design §4 queue check and `--migrate` still come first).
- Gaps binding U3/U4: RC-670, RC-671, RC-672; R2-5/R2-6 optional pins.
- Register (`68352a0b08`, `c7700601ba`): RC-643 prod enumeration r1 (class A routes, new class L); **RC-673** Go twin of
  class L (C; per-file-only gate on Go file delete and link replace, latent); RC-647 trigger list corrected (r1),
  invariant-320 sentence wrong (prod fixes); RC-674 (D); RC-669 prod twin; RC-675..677 (D). Reply sent to prod.

## Next

1. 11k "Next" items 3-5: U3 and U4 (lock/retry question; RC-672 lives in the consumer they touch; RC-670/671 gaps), U6,
   U5 (OQ16 (a), premise read first); U7 blocked (OQ11); design §4's queue check and `--migrate` before any lab
   deploy; RC-650 shape X design.
2. When prod lands the RC-643 class-L fix, port its dataset gate to RC-673's two Go sites.
3. Optionally remove worktree `/home/jo/rf/ragflow_go-rc649` and branch `rc649/build` now that they are merged (not
   done; keep until U3/U4 no longer need the U1 reports in that tree).
