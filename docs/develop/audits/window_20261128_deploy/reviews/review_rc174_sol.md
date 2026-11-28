# RC-174/175 review (sol) — in progress
## Own pre-check (while codex runs)
- Writers: ChatDAO.Create <- ChatService.Create (validateCreateDatasetIDs, guarded); ChatDAO.UpdateByID <- updateChatREST (guarded via validateRESTDatasetIDs), DeleteChat/BulkDeleteChats (status only); UpdateManyByID 0 callers; SearchDAO.Create <- CreateSearch (empty config); SearchDAO.UpdateByID <- UpdateSearch (guarded). chat_session.go:1696 builds an in-memory chat with empty KBIDs. Routes: /chats POST/PUT/PATCH, /searches PUT only.
- ForkDatasetProfile.Create only at CreateForkDataset + labdata importer -> no later profile flip of a saved set.
- Classify vs forkRoute: same outcome (refuse) on mixed and collation shapes; name differs (fork_profile_mixed vs fork_profile / dataset_id_spelling). Single fork id in wrong case -> save says "mixed" (misleading name, same outcome).
- Search save uses stringSliceFromSearchConfig, same parser as the completion path (search.go:313).
- CANDIDATE F1: UpdateSearch (search.go:565) classifies raw submitted kb_ids with no per-dataset OperationUse check (handler search.go:274-297 does none either) -> mixed refusal leaks whether a foreign dataset id is fork-profiled; also contradicts "after access checks".
- forkRoute reader: knowledgebase LEFT JOIN fork_dataset_profile, no status filter (store.go:104-110); Classify reads profile table only. Divergence only for orphan profile rows (KB row gone) -> both refuse anyway. deleteDataset (crud.go:714) deletes the profile.
- labdata importer creates KB+profile together, does not write dialog/search.
- Tests: sqlite; collation branch not exercised at save path.
## Codex (gpt-6.2-sol, default profile) exit 0, 159k tokens — output /tmp/claude-1000/-home-jo-rf-ragflow-go/dcd32562-06e8-43da-aba9-81e87cb3fcaa/scratchpad/codex-rc174-sol.out
- C1 Medium search.go:565 kind oracle (no dataset access check before classify) — VERIFIED (handler search.go:274-297, service search.go:528-570).
- C2 Low search.go:566 trimmed-vs-stored spelling on shared Ask — VERIFIED as pre-existing; not a regression of this diff -> register.
- Writer enumeration complete (both). Save vs question rule: same outcome; name differs only.
Verdict: SHIP WITH FIXES (C1).
