# Main-session re-run after fix round 1 (r2, full) and fix round 2 (r3, targeted), 2026-10-14

## r2 progress
== host 13:48:34
host rc=1
== lab 13:50:56
lab rc=1
== go 14:15:56
go rc=1
== q1e3_prodbug_mutation_check.py host 14:15:56
q1e3_prodbug_mutation_check.py host rc=0
== q1e3_prodbug_mutation_check.py lab 14:16:04
q1e3_prodbug_mutation_check.py lab rc=0
== q1e3_prodbug_mutation_check.py go 14:33:07
q1e3_prodbug_mutation_check.py go rc=0
== q1e_mutation_check.py 14:33:52
q1e_mutation_check.py rc=0
== q1e2_mutation_check.py 14:36:13
q1e2_mutation_check.py rc=0
== q1e2b_mutation_check.py 14:37:32
q1e2b_mutation_check.py rc=0
== q1e3_mutation_check.py 14:38:04
q1e3_mutation_check.py rc=0
== vendor pyc: 0
== done 14:38:20

## r2 host
FAIL: test_actual_config_loader_uses_local_override_and_lock (test_canonical.BoundaryTests)
FAIL: test_endpoint_allowlist_admits_a_name_httpx_resolves_as_bytes (test_canonical_index.IndexBoundaryTests)
Ran 785 tests in 142.030s
FAILED (failures=2, skipped=158)

## r2 lab runtime (every test_*.py)
ERROR: test_effective_config_equals_the_forks (test_canonical_plan.ForkPlanTests.test_effective_config_equals_the_forks)
ERROR: test_plan_flag_equals_index_mode_decision (test_canonical_plan.ForkPlanTests.test_plan_flag_equals_index_mode_decision)
FAIL: test_a_killed_run_still_removes_the_standin (test_q1e_window.ProbesScriptTests.test_a_killed_run_still_removes_the_standin)
FAIL: test_every_lab_address_used_by_a_probe_is_required (test_q1e_window.ProbesScriptTests.test_every_lab_address_used_by_a_probe_is_required) (phase='up', var='MY')
FAIL: test_every_lab_address_used_by_a_probe_is_required (test_q1e_window.ProbesScriptTests.test_every_lab_address_used_by_a_probe_is_required) (phase='up', var='KV')
FAIL: test_every_lab_address_used_by_a_probe_is_required (test_q1e_window.ProbesScriptTests.test_every_lab_address_used_by_a_probe_is_required) (phase='up', var='MI')
FAIL: test_every_lab_address_used_by_a_probe_is_required (test_q1e_window.ProbesScriptTests.test_every_lab_address_used_by_a_probe_is_required) (phase='up', var='NA')
FAIL: test_every_lab_address_used_by_a_probe_is_required (test_q1e_window.ProbesScriptTests.test_every_lab_address_used_by_a_probe_is_required) (phase='up', var='CS')
FAIL: test_every_lab_address_used_by_a_probe_is_required (test_q1e_window.ProbesScriptTests.test_every_lab_address_used_by_a_probe_is_required) (phase='down', var='JE')
FAIL: test_every_lab_address_used_by_a_probe_is_required (test_q1e_window.ProbesScriptTests.test_every_lab_address_used_by_a_probe_is_required) (phase='down', var='CS')
FAIL: test_the_stub_lab_passes_and_the_standin_is_removed (test_q1e_window.ProbesScriptTests.test_the_stub_lab_passes_and_the_standin_is_removed) (phase='up')
FAIL: test_the_stub_lab_passes_and_the_standin_is_removed (test_q1e_window.ProbesScriptTests.test_the_stub_lab_passes_and_the_standin_is_removed) (phase='down')
FAIL: test_idle_counts_a_null_update_time_as_active (test_q1e_window.ProdRoGuardTests.test_idle_counts_a_null_update_time_as_active)
FAIL: test_the_in_tree_statements_pass_and_run_without_the_system_command (test_q1e_window.ProdRoGuardTests.test_the_in_tree_statements_pass_and_run_without_the_system_command) (q='SELECT id, provider_name FROM tenant_mod')
FAIL: test_the_in_tree_statements_pass_and_run_without_the_system_command (test_q1e_window.ProdRoGuardTests.test_the_in_tree_statements_pass_and_run_without_the_system_command) (q='SELECT id, instance_name, status, extra,')
FAIL: test_the_in_tree_statements_pass_and_run_without_the_system_command (test_q1e_window.ProdRoGuardTests.test_the_in_tree_statements_pass_and_run_without_the_system_command) (q='SELECT id, model_name, model_type, statu')
FAIL: test_the_in_tree_statements_pass_and_run_without_the_system_command (test_q1e_window.ProdRoGuardTests.test_the_in_tree_statements_pass_and_run_without_the_system_command) (q='SELECT * FROM knowledgebase WHERE id IN ')
FAIL: test_the_in_tree_statements_pass_and_run_without_the_system_command (test_q1e_window.ProdRoGuardTests.test_the_in_tree_statements_pass_and_run_without_the_system_command) (q='DESCRIBE SELECT * FROM knowledgebase WHE')
FAIL: test_the_in_tree_statements_pass_and_run_without_the_system_command (test_q1e_window.ProdRoGuardTests.test_the_in_tree_statements_pass_and_run_without_the_system_command) (q="SELECT id, JSON_EXTRACT(parser_config, '")
FAIL: test_the_in_tree_statements_pass_and_run_without_the_system_command (test_q1e_window.ProdRoGuardTests.test_the_in_tree_statements_pass_and_run_without_the_system_command) (q='SELECT id, kb_ids, similarity_threshold,')
FAIL: test_the_in_tree_statements_pass_and_run_without_the_system_command (test_q1e_window.ProdRoGuardTests.test_the_in_tree_statements_pass_and_run_without_the_system_command)
Ran 786 tests in 1497.276s
FAILED (failures=19, errors=2, skipped=4)

## r2 go (docker/go-lab-test.sh, WORDNET_DIR set)
ok  	ragflow/internal/ingestion/forkindex	0.691s
ok  	ragflow/internal/forkquery	2.565s
ok  	ragflow/internal/forkquery/labdata	1.449s
ok  	ragflow/internal/forkquery/route	10.643s
ok  	ragflow/internal/forkquery/worker	8.497s
=== RUN   TestSynonymLookupMatchesSharedGolden
--- PASS: TestSynonymLookupMatchesSharedGolden (0.09s)
ok  	ragflow/internal/service/nlp	1.695s
ok  	ragflow/internal/deepdoc/native	0.002s
ok  	ragflow/internal/deepdoc/native/croptest	0.002s

## HEAD copy: the same failures
host: test_canonical.BoundaryTests.test_actual_config_loader_uses_local_override_and_lock, test_canonical_index.IndexBoundaryTests.test_endpoint_allowlist_admits_a_name_httpx_resolves_as_bytes: FAILED (failures=2)
lab runtime: test_q1e_window test_canonical_plan: Ran 82, FAILED (failures=19, errors=2)

## r2 mutation
mut_q1e2b_mutation_check.py.log: 148 mutants; all killed: True | live tree unchanged: True 
mut_q1e2_mutation_check.py.log: 65 mutants; all killed: True | live tree unchanged: True 
mut_q1e3_mutation_check.py.log: 140 mutants; all killed: True | live tree unchanged: True 
mut_q1e3_prodbug_mutation_check.py_go.log: 8 go mutants; all killed: True | live tree unchanged: True 
mut_q1e3_prodbug_mutation_check.py_host.log: 45 mutants; all killed: True | live tree unchanged: True 
mut_q1e3_prodbug_mutation_check.py_lab.log: 25 lab mutants; all killed: True | live tree unchanged: True 
mut_q1e_mutation_check.py.log:  | live tree unchanged: True 

## r3 progress (after fix round 2)
== host 14:39:53
host rc=1
== lab 14:42:15
lab rc=0
== q1e3_prodbug_mutation_check.py host 14:42:17
q1e3_prodbug_mutation_check.py host rc=1
== q1e3_prodbug_mutation_check.py go 14:42:23
q1e3_prodbug_mutation_check.py go rc=0
== q1e_mutation_check.py 14:43:09
q1e_mutation_check.py rc=0
== q1e2_mutation_check.py 14:45:28
q1e2_mutation_check.py rc=0
== q1e2b_mutation_check.py 14:46:48
q1e2b_mutation_check.py rc=0
== q1e3_mutation_check.py 14:47:21
q1e3_mutation_check.py rc=0
== vendor pyc: 0
== done 14:47:36

## r3 host
Ran 786 tests in 140.978s
FAILED (failures=2, skipped=158)
## r3 lab runtime (test_q1e3_prodbug test_q1e3)
Ran 124 tests in 2.233s
OK

## r3 mutation
mut_host2.log: 48 mutants; all killed: True | live tree unchanged: True 
mut_q1e2b_mutation_check.py.log: 148 mutants; all killed: True | live tree unchanged: True 
mut_q1e2_mutation_check.py.log: 65 mutants; all killed: True | live tree unchanged: True 
mut_q1e3_mutation_check.py.log: 140 mutants; all killed: True | live tree unchanged: True 
mut_q1e3_prodbug_mutation_check.py_go.log: 8 go mutants; all killed: True | live tree unchanged: True 
mut_q1e3_prodbug_mutation_check.py_host.log:  | live tree unchanged: True 
mut_q1e_mutation_check.py.log:  | live tree unchanged: True 
(mut_q1e3_prodbug_mutation_check.py_host.log stopped on the R1-b anchor my F1 edit moved; re-anchored; mut_host2.log is the re-run)
