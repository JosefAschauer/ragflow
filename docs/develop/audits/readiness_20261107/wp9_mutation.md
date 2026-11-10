# WP9 mutation record (phase A: U1-U5)

Date 2026-11-10. Branch `lab/wp9-eval` (from `e82d6fa00`). Design `wp9_design.md` v2.1, pin table §5.

Method (as `wp3_mutation.md`): each Go mutant is one textual edit applied to a scratch copy of the file, overlaid
read-only on the source tree inside the offline builder (`BUILDER_EXTRA="--mount type=bind,src=<mutant>,dst=/src/<file>,readonly"
docker/go-lab-test.sh -count=1 -run <pins> <pkg>`); the worktree is never edited. Python mutants run the named test
module against a scratch copy of `vision_sidecar/` (host) or with the mutated file overlaid on `/sidecar` (lab image).
A mutant is KILLED when a named pin fails, SURVIVED when the run passes. Build root
`GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-budget`.

## U1 store root and config (`internal/forkeval`, `internal/server/config`)

Input shapes × code paths (one pin per cell):

| Shape | Path | Pin |
|---|---|---|
| no `eval_store` block | parse → zero, check → nil | `TestParseForkEvalStoreConfig`, `TestCheckStoreRoot` |
| `dir` only | defaults in the fork's layout + `eval_runs` (C3) | `TestParseForkEvalStoreConfig` |
| overrides `sub/fb.jsonl`, `./g/`, `a/../b` | joined under the root (C3) | `TestParseForkEvalStoreConfig` |
| override absolute, `../x`, `a/../../x`, `..`, `.`, `""`, non-string | parse error naming the key (C2) | `TestParseForkEvalStoreConfig` |
| `dir` missing, relative, non-string; unknown key; not a mapping | parse error | `TestParseForkEvalStoreConfig` |
| root missing / on tmpfs (`/dev/shm`, asserted) / read-only / a file | start error, named (C1) | `TestCheckStoreRoot` |
| override dir or journal dir a symlink to tmpfs or to another disk dir; not-yet-existing path below such a link | start error naming the key (C2) | `TestCheckStoreOverridesStayInsideTheRoot` |
| default `eval_runs` a symlink to tmpfs | start error `runs` (C2) | `TestCheckStoreOverridesStayInsideTheRoot` |
| journal file a symlink leaving the root | start error `feedback_path` (C2) | `TestCheckStoreOverridesStayInsideTheRoot` |
| effective dir exists as a file | start error | `TestCheckStoreOverridesStayInsideTheRoot` |
| overrides inside the root, an inner symlink staying inside, a not-yet-created dir | admitted (C3) | `TestCheckStoreOverridesInsideTheRoot` |
| an existing override dir read-only | start error | `TestCheckStoreOverridesInsideTheRoot` |
| `probe` absent / defaults / explicit | parse | `TestParseForkProbeConfig` |
| `probe` unknown key (`max_content_length`), no endpoints, bad values | parse error | `TestParseForkProbeConfig` |
| `probe` enabled without python/dir, without `query`, without `eval_store`; disabled block alone | refused / admitted | `TestParseForkProbeConfig` |
| `abstain` absent / endpoints / unknown key / bad endpoint | parse | `TestParseForkAbstainConfig` |

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M1-1 | C1 tmpfs | tmpfs magic never matches | KILLED: `TestCheckStoreRoot` |
| M1-2 | C2 | resolved-inside-root check of the effective dirs removed | KILLED: `TestCheckStoreOverridesStayInsideTheRoot` |
| M1-3 | C1 read-only | writability probe failure ignored | KILLED: `TestCheckStoreRoot` |
| M1-4 | C1 | whole check skipped | KILLED: all three `TestCheckStore*` |
| M1-5 | C2 journal | journal-file symlink check removed | KILLED: `TestCheckStoreOverridesStayInsideTheRoot` |
| M1-11 | C2 | a missing effective path is admitted without checking its ancestor | KILLED: `TestCheckStoreOverridesStayInsideTheRoot` |
| M1-14 | C2 | `eval_runs` dropped from the checked paths | KILLED: `TestCheckStoreOverridesStayInsideTheRoot` |
| M1-6 | C2 parse | absolute override admitted | KILLED: `TestParseForkEvalStoreConfig` |
| M1-7 | C2 parse | `..` escape admitted | KILLED: `TestParseForkEvalStoreConfig` |
| M1-8 | C3 | override ignored (default kept) | KILLED: `TestParseForkEvalStoreConfig` |
| M1-9 | probe needs store | constraint removed | KILLED: `TestParseForkProbeConfig` |
| M1-10 | probe endpoints | "at least one endpoint" removed | KILLED: `TestParseForkProbeConfig` |
| M1-13 | probe needs query | constraint removed | KILLED: `TestParseForkProbeConfig` |
| M1-12 | abstain strict | unknown key admitted | first run SURVIVED (the unknown key's value was not a list, so `configEndpoints` failed anyway); pin changed to a list-valued unknown key; rerun KILLED: `TestParseForkAbstainConfig` |

Not pinned in the unit tier: the call of `forkeval.CheckStore` in `startServer` (`internal/server/api/server.go`);
`startServer` needs the full service stack. Its effect is acceptance cell A-restart / deploy (an unwritable or tmpfs
root fails the API start, observable in the start log).

U1 totals: 14 mutants, 14 killed (one after a pin fix).
