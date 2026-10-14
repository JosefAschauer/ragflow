"""Q1-e2a mutation check of test_q1e_driver.py and test_q1e_window.py (host tool; sibling of q1e_mutation_check.py).
Mutants of the two shell scripts (P*, S*) run against the stub-docker tests in test_q1e_window.py.

The driver and the window are host processes on the system python3 (3.10), so the pinning tests run on that
interpreter, on a temporary copy laid out like the repository; the live tree is never mutated.
  1. Baseline: every pinning test runs on the unmutated copy and must report `Ran N` and `OK`.
  2. Each mutant applies exactly one textual replacement (asserting a single match) to the copy and runs only its
     pinning test(s) with `unittest -v`. KILLED only when the exit is non-zero, unittest prints `FAILED (` and `Ran N`
     with N the number of named tests, and every named test is reported FAIL or ERROR with a traceback frame inside
     that test method. SURVIVED when it prints `OK` with that `Ran N`. A loader error or anything else (timeout) is
     INCONCLUSIVE. The copy is restored from memory after every mutant.
Exit 0: baseline green and every mutant killed; 1: a mutant survived; 2: baseline not green or a result inconclusive.
Usage: python3 q1e2_mutation_check.py [D1 W3 ...]"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile

HARNESS = os.path.dirname(os.path.abspath(__file__))
SIDECAR = os.path.dirname(HARNESS)
FILES = {"vision_sidecar/test_q1e_driver.py": os.path.join(SIDECAR, "test_q1e_driver.py"),
         "vision_sidecar/test_q1e_window.py": os.path.join(SIDECAR, "test_q1e_window.py"),
         "vision_sidecar/harness/q1e_common.py": os.path.join(HARNESS, "q1e_common.py"),
         "vision_sidecar/harness/q1e_qdrant_proxy.py": os.path.join(HARNESS, "q1e_qdrant_proxy.py"),
         "vision_sidecar/harness/q1e_model_server.py": os.path.join(HARNESS, "q1e_model_server.py"),
         "vision_sidecar/harness/q1e_driver.py": os.path.join(HARNESS, "q1e_driver.py"),
         "vision_sidecar/harness/q1e_lab_window.py": os.path.join(HARNESS, "q1e_lab_window.py"),
         "vision_sidecar/harness/q1e_data_gates.py": os.path.join(HARNESS, "q1e_data_gates.py"),
         "vision_sidecar/harness/q1e_prod_ro.sh": os.path.join(HARNESS, "q1e_prod_ro.sh"),
         "vision_sidecar/harness/q1e_l14_window_probes.sh": os.path.join(HARNESS, "q1e_l14_window_probes.sh"),
         "vision_sidecar/vendor/conf/llm_factories.json": os.path.join(SIDECAR, "vendor", "conf", "llm_factories.json")}
# q1e_driver imports q1e_prodbug, which reads the shared F-Q-21 clause fixture (q1e3_prodbug_fix_plan.md v3)
FILES["vision_sidecar/harness/q1e_prodbug.py"] = os.path.join(HARNESS, "q1e_prodbug.py")
FILES["vision_sidecar/testdata/fq21_unembedded_clause.json"] = os.path.join(SIDECAR, "testdata",
                                                                           "fq21_unembedded_clause.json")
D = "test_q1e_driver."
W = "test_q1e_window."
MUTANTS = [
 ("D1 summary failures ignored", "q1e_driver.py",
  '    if summary.get("failures"):\n', '    if False:\n',
  D + "PhaseContractTests.test_a_failure_inside_a_window_fails_the_case"),
 ("D2 late_failures in the end answer ignored", "q1e_driver.py",
  '    if answer.get("late_failures"):\n', '    if False:\n',
  D + "ScriptedContractTests.test_late_failures_and_inflight_in_the_end_answer_fail_the_case"),
 ("D3 inflight_at_close ignored", "q1e_driver.py",
  '    if summary.get("inflight_at_close", 0) != 0:\n', '    if False:\n',
  D + "ScriptedContractTests.test_late_failures_and_inflight_in_the_end_answer_fail_the_case"),
 ("D4 no counter boundary between end(k) and begin(k+1)", "q1e_driver.py",
  '                        if delta:\n                            result["run_failures"].append({"rule": 2, "server": name, "before_case"',
  '                        if False:\n                            result["run_failures"].append({"rule": 2, "server": name, "before_case"',
  D + "ScriptedContractTests.test_a_counter_delta_between_end_and_the_next_begin_fails_the_run"),
 ("D5 no settle comparison with E_last", "q1e_driver.py",
  '                if delta:\n                    result["run_failures"].append({"rule": 2, "server": name, "after": "settle"',
  '                if False:\n                    result["run_failures"].append({"rule": 2, "server": name, "after": "settle"',
  D + "PhaseContractTests.test_a_request_after_the_last_end_fails_the_run_at_the_settle_read"),
 ("D6 late lists at the settle read ignored", "q1e_driver.py",
  '                if counts.get("late") or state.get("late"):\n', '                if False:\n',
  D + "ScriptedContractTests.test_a_late_failure_seen_at_the_settle_read_fails_the_run"),
 ("D7 end retried once after a 409 end_busy", "q1e_driver.py",
  '        status, doc = self.control.call("POST", "/_q1e/end", {"case": case})\n        if status == 200:\n',
  '        status, doc = self.control.call("POST", "/_q1e/end", {"case": case})\n        if status == 409:\n'
  '            status, doc = self.control.call("POST", "/_q1e/end", {"case": case})\n        if status == 200:\n',
  D + "ScriptedContractTests.test_end_busy_is_never_retried"),
 ("D8 end re-sent after a control timeout", "q1e_driver.py",
  '        status, doc = self.control.call("POST", "/_q1e/end", {"case": case})\n        if status == 200:\n',
  '        try:\n            status, doc = self.control.call("POST", "/_q1e/end", {"case": case})\n'
  '        except ControlTimeout:\n            status, doc = self.control.call("POST", "/_q1e/end", {"case": case})\n'
  '        if status == 200:\n',
  D + "ScriptedContractTests.test_a_control_timeout_fails_the_run_and_end_is_never_resent"),
 ("D9 end retried after a 500 control_error", "q1e_driver.py",
  '        if status == 500:\n            raise DriverAbort(',
  '        if status == 500 and len(self.control.calls) < 40:\n            return self.end(case)\n'
  '        if status == 500:\n            raise DriverAbort(',
  D + "ScriptedContractTests.test_a_control_error_aborts_without_a_retry"),
 ("D10 a control timeout not recognised (plain transport failure)", "q1e_driver.py",
  '        if r.returncode in (3, 124) or out.startswith("TIMEOUT"):\n', '        if False:\n',
  D + "ControlTransportTests.test_a_control_timeout_raises_control_timeout"),
 ("D11 an answer without chunks accepted", "q1e_driver.py",
  '    if not chunks:\n        return ["api answered code 0 without chunks"]', '    if False:\n        return []',
  D + "PhaseContractTests.test_an_api_answer_without_chunks_or_with_a_code_fails_the_case"),
 ("D12 a non-zero API code accepted", "q1e_driver.py",
  '    if (response or {}).get("http") != 200 or body.get("code") != 0:',
  '    if (response or {}).get("http") != 200:',
  D + "PhaseContractTests.test_an_api_answer_without_chunks_or_with_a_code_fails_the_case"),
 ("D13 smoke: a non-2xx occurrence accepted (existential check only)", "q1e_driver.py",
  '            if not 200 <= int(o.get("status") or 0) < 300]', '            if False]',
  D + "PhaseContractTests.test_the_smoke_requires_every_occurrence_2xx_and_each_route"),
 ("D14 smoke: /pooling not required", "q1e_driver.py",
  '    if not any(o.get("path") == "/pooling" for o in occ["model"]):', '    if False:',
  D + "PhaseContractTests.test_the_smoke_requires_pooling_and_points_query"),
 ("D15 settle shorter than DRAIN_S + the client timeout", "q1e_driver.py",
  'SETTLE_S = qc.DRAIN_S + PROD_CLIENT_TIMEOUT_S + 1', 'SETTLE_S = 1',
  D + "ControlTransportTests.test_the_driver_control_timeout_covers_the_servers_drain"),
 ("D16 store acceptance: /pooling not required", "q1e_driver.py",
  '        if ("embed", "/pooling", "visual") not in paths:', '        if False:',
  D + "PhaseContractTests.test_store_acceptance_requires_pooling_and_points_query"),
 ("D17 store acceptance: rerank exchange not required on rerank-on cases", "q1e_driver.py",
  '        if rerank_on and not has_rerank:', '        if False:',
  D + "PhaseContractTests.test_store_acceptance_names_what_is_missing"),
 ("D18 production payload carries another rerank ref", "q1e_driver.py",
  '"rerank": rerank, "fields": fields, "lab": dict(payload), "prod": dict(payload)}',
  '"rerank": rerank, "fields": fields, "lab": dict(payload),\n'
  '            "prod": dict(payload, **({"rerank_id": "98"} if rerank else {}))}',
  D + "CasesTests.test_both_sides_get_the_same_payload_with_the_dialogs_verbatim_rerank_ref"),
 ("D19 heading rule admits one-word headings", "q1e_driver.py",
  'if any(ch.isalpha() for ch in w)]) >= 2:', 'if any(ch.isalpha() for ch in w)]) >= 1:',
  D + "CasesTests.test_the_heading_rule_is_ordered_and_skips_one_word_headings"),
 ("D20 classes not turned off after the phase", "q1e_driver.py",
  '                server.mode({c: {"mode": "off"} for c in self.modes[name]})', '                pass',
  D + "PhaseContractTests.test_a_clean_run_passes_writes_the_stores_and_turns_every_class_off"),
 ("W1 L7 (ingestor start) tied to D_before (NEW-1)", "q1e_lab_window.py",
  '("L7", self.started("ingestor_stop") and', '("L7", self.done("d_before") and',
  W + "EnterLeaveTests.test_leave_after_a_refusal_once_the_ingestor_stopped_restarts_it_and_removes_state"),
 ("W2 an L6 failure stops L7", "q1e_lab_window.py",
  '                if name == "L6":       # recorded; does not stop L7', '                if False:',
  W + "EnterLeaveTests.test_a_d_mismatch_keeps_state_but_still_starts_the_ingestor"),
 ("W3 networks removed before the api is recreated without the override", "q1e_lab_window.py",
  '            ("L3", self.started("conf_change") or self.started("api_recreate"), "conf_change/api_recreate not started",\n'
  '             self.l3_api),\n'
  '            ("L4", self.started("profile_start"), "profile_start not started", self.l4_services),\n'
  '            ("L5", self.started("profile_start"), "profile_start not started", self.l5_networks),\n',
  '            ("L4", self.started("profile_start"), "profile_start not started", self.l4_services),\n'
  '            ("L5", self.started("profile_start"), "profile_start not started", self.l5_networks),\n'
  '            ("L3", self.started("conf_change") or self.started("api_recreate"), "conf_change/api_recreate not started",\n'
  '             self.l3_api),\n',
  W + "EnterLeaveTests.test_full_enter_then_leave_restores_everything_in_the_final_order"),
 ("W4 an unknown ingestion_task status accepted", "q1e_lab_window.py",
  '        if unknown:\n            problems.append("unknown', '        if False:\n            problems.append("unknown',
  W + "EnterLeaveTests.test_an_unknown_status_refuses_enter"),
 ("W5 STOPPING not treated as active", "q1e_lab_window.py",
  'ACTIVE_STATUSES = ("CREATED", "SCHEDULED", "RUNNING", "STOPPING")', 'ACTIVE_STATUSES = ("CREATED", "SCHEDULED", "RUNNING")',
  W + "EnterLeaveTests.test_each_active_status_refuses_enter_before_the_ingestor_stops"),
 ("W6 conf restored without checking the backup first", "q1e_lab_window.py",
  '        if sha256_file(bak) != self.state["conf"]["sha256"]:      # checked before the target is truncated',
  '        if False:',
  W + "EnterLeaveTests.test_conf_restore_checks_the_backup_before_truncating"),
 ("W7 a partial conf backup restored over the conf", "q1e_lab_window.py",
  '        if not self.started("conf_change"):\n            if self.done("conf_backup"):',
  '        if False:\n            if self.done("conf_backup"):',
  W + "EnterLeaveTests.test_a_partial_conf_backup_is_deleted_and_the_conf_left_untouched"),
 ("W8 state.json removed although L6 failed", "q1e_lab_window.py",
  '        if not ok:\n            self.out("leave: L6 failed', '        if False:\n            self.out("leave: L6 failed',
  W + "EnterLeaveTests.test_a_d_mismatch_keeps_state_but_still_starts_the_ingestor"),
 ("W9 a second enter not refused", "q1e_lab_window.py",
  '        if os.path.exists(self.state_path):\n            self.out("refused:',
  '        if False:\n            self.out("refused:',
  W + "EnterLeaveTests.test_a_second_enter_refuses_and_touches_nothing"),
 ("W10 the journal is never written", "q1e_lab_window.py",
  '        write_private_json(self.journal_path, journal)    # before any write (fsynced)\n', '',
  W + "EnterLeaveTests.test_full_enter_then_leave_restores_everything_in_the_final_order"),
 ("W11 the VLLM provider inserted although one exists (NEW-5)", "q1e_lab_window.py",
  '        if not provider:\n            self.ops.insert("tenant_model_provider"',
  '        if True:\n            self.ops.insert("tenant_model_provider"',
  W + "EnterLeaveTests.test_an_existing_vllm_provider_is_reused_and_never_inserted_or_deleted"),
 ("W12 llm_factory not compared in the pre-P1 check", "q1e_lab_window.py",
  'RERANK_FIELDS = ("llm_factory", "llm_name", "runtime_model_name", "max_tokens", "profile")',
  'RERANK_FIELDS = ("llm_name", "runtime_model_name", "max_tokens", "profile")',
  W + "EnterLeaveTests.test_a_reranker_that_differs_from_production_refuses_enter"),
 ("W13 conf written to a new inode", "q1e_lab_window.py",
  '    with open(path, "r+b") as stream:\n        stream.seek(0)\n        stream.write(data)',
  '    os.remove(path)\n    with open(path, "w+b") as stream:\n        stream.seek(0)\n        stream.write(data)',
  W + "EnterLeaveTests.test_full_enter_then_leave_restores_everything_in_the_final_order"),
 ("W14 quiescence not re-checked after the ingestor stop", "q1e_lab_window.py",
  '        if problems:\n            raise StepFailed("after the ingestor stop: "',
  '        if False:\n            raise StepFailed("after the ingestor stop: "',
  W + "EnterLeaveTests.test_leave_after_a_refusal_once_the_ingestor_stopped_restarts_it_and_removes_state"),
 ("W15 production idle result ignored", "q1e_lab_window.py",
  '        if rc != 0:\n            problems.append("production is not idle',
  '        if False:\n            problems.append("production is not idle',
  W + "EnterLeaveTests.test_leave_after_an_early_refusal_skips_every_undo_and_removes_state"),
 ("W16 L1 does not delete the inserted rows", "q1e_lab_window.py",
  '        for item in reversed(journal["inserts"]):\n            self.ops.delete(item["table"], [item["id"]])\n', '',
  W + "EnterLeaveTests.test_full_enter_then_leave_restores_everything_in_the_final_order"),
 ("W17 stored_key treats a non-JSON key as no key", "q1e_lab_window.py",
  '    except ValueError:\n        return True\n    if not isinstance(parsed, dict):',
  '    except ValueError:\n        return False\n    if not isinstance(parsed, dict):',
  W + "ConfAndRerankTests.test_stored_key_follows_route_models_go"),
 # ---- fix round 1 (review_q1e2a.md)
 ("D21 P1: a non-2xx store entry accepted (finding 4)", "q1e_driver.py",
  'all(not a["store_problems"] and not a["non2xx"] and not a["occurrence_non2xx"]',
  'all(not a["store_problems"] and not a["occurrence_non2xx"]',
  D + "P1AcceptanceTests.test_a_non_2xx_store_entry_alone_fails_p1"),
 ("D22 P1: a non-2xx end(k) occurrence accepted (finding 4)", "q1e_driver.py",
  'all(not a["store_problems"] and not a["non2xx"] and not a["occurrence_non2xx"]',
  'all(not a["store_problems"] and not a["non2xx"]',
  D + "P1AcceptanceTests.test_a_non_2xx_occurrence_alone_fails_p1"),
 ("D23 entered_run ignores leave steps (finding 12)", "q1e_driver.py",
  '    if any(re.match(r"L\\d+$", name) for name in steps):\n        return None\n', '',
  D + "CasesTests.test_entered_run_refuses_a_window_a_leave_has_touched"),
 ("W18 inspect: a docker error read as an absent container (finding 3)", "q1e_lab_window.py",
  '        if rc != 0 and self.absent_or_raise(name, rc, err):\n            return None',
  '        if rc != 0:\n            return None',
  W + "RealOpsTests.test_inspect_is_tri_state"),
 ("W19 network_exists: a docker error read as an absent network (finding 3)", "q1e_lab_window.py",
  '        return rc == 0 or not self.absent_or_raise(name, rc, err)', '        return rc == 0',
  W + "RealOpsTests.test_network_exists_is_tri_state"),
 ("W20 L8: no stand-in assertion before the probes (finding 6)", "q1e_lab_window.py",
  '        if left:\n            problems.append("L14 stand-in containers left: %s" % left)\n', '',
  W + "EnterLeaveTests.test_a_leftover_standin_fails_l8_before_the_probes"),
 ("W21 L8: no stand-in assertion after the down probes (finding 6)", "q1e_lab_window.py",
  '        if left:\n            raise StepFailed("L14 probes down left stand-in containers: %s" % left)', '        pass',
  W + "EnterLeaveTests.test_a_standin_left_by_the_down_probes_fails_l8"),
 ("W22 a retried L6 digests with the ingestor running (finding 7)", "q1e_lab_window.py",
  '            if running:\n                self.ops.stop(INGESTOR)', '            if False:\n                self.ops.stop(INGESTOR)',
  W + "EnterLeaveTests.test_a_retried_l6_stops_the_ingestor_again_and_restarts_it"),
 ("W30 a retried L6 clears L7-L9 only after its quiescence check passes (finding 7)", "q1e_lab_window.py",
  '            for name in ("L7", "L8", "L9"):     # first, so L7 restarts the ingestor whatever happens below\n'
  '                e = self.entry(name)\n                if e:\n                    e["done"] = None\n            self.save()\n'
  '            if running:\n                self.ops.stop(INGESTOR)\n                restopped = True\n'
  '            statuses, problems = self.quiescence()\n            if problems:\n'
  '                raise StepFailed("before the retried digest: " + "; ".join(problems))\n',
  '            if running:\n                self.ops.stop(INGESTOR)\n                restopped = True\n'
  '            statuses, problems = self.quiescence()\n            if problems:\n'
  '                raise StepFailed("before the retried digest: " + "; ".join(problems))\n'
  '            for name in ("L7", "L8", "L9"):\n'
  '                e = self.entry(name)\n                if e:\n                    e["done"] = None\n            self.save()\n',
  W + "EnterLeaveTests.test_a_retried_l6_that_fails_quiescence_still_restarts_the_ingestor"),
 ("W32 a retried L6 decides from L7 done only (review fix1 C)", "q1e_lab_window.py",
  '        if running or self.started("L7"):', '        if self.done("L7"):',
  W + "EnterLeaveTests.test_an_l6_retry_after_l7_lost_its_done_flag_still_stops_the_ingestor"),
 ("W31 standins: a docker error read as no stand-in (finding 6)", "q1e_lab_window.py",
  '        if rc != 0:\n            raise StepFailed("docker ps failed', '        if False:\n            raise StepFailed("docker ps failed',
  W + "RealOpsTests.test_standins_lists_only_prefixed_names_and_fails_on_a_docker_error"),
 ("W23 no precondition on an existing conf backup (finding 11)", "q1e_lab_window.py",
  '        if os.path.exists(self.backup_path()):     # an earlier run', '        if False:     # an earlier run',
  W + "EnterLeaveTests.test_an_existing_backup_of_the_run_refuses_enter_and_is_kept"),
 ("W24 the journal written after the first DB write (report item: journal before write)", "q1e_lab_window.py",
  '        write_private_json(self.journal_path, journal)    # before any write (fsynced)\n'
  '        self.ops.set_extra("tenant_model_instance", DEFAULT_INSTANCE, journal["updates"][0]["new"])\n',
  '        self.ops.set_extra("tenant_model_instance", DEFAULT_INSTANCE, journal["updates"][0]["new"])\n'
  '        write_private_json(self.journal_path, journal)    # before any write (fsynced)\n',
  W + "EnterLeaveTests.test_full_enter_then_leave_restores_everything_in_the_final_order"),
 ("W25 L3 skipped when only conf_change started (report item 12)", "q1e_lab_window.py",
  '            ("L3", self.started("conf_change") or self.started("api_recreate"),',
  '            ("L3", self.started("api_recreate"),',
  W + "EnterLeaveTests.test_l3_runs_when_only_conf_change_started"),
 ("W26 the dump password on the mysqldump argv (finding 2)", "q1e_lab_window.py",
  """DUMP_SH = ('MYSQL_PWD="$(cat "$MYSQL_ROOT_PASSWORD_FILE")" exec mysqldump -uroot --single-transaction --routines '""",
  """DUMP_SH = ('exec mysqldump -uroot -p"$(cat "$MYSQL_ROOT_PASSWORD_FILE")" --single-transaction --routines '""",
  W + "RealOpsTests.test_the_dump_password_never_reaches_an_argv"),
 ("W27 group_concat_max_len set in another session than the column list (finding 8)", "q1e_lab_window.py",
  '        for line in self.lab_sql("SET SESSION group_concat_max_len = 1048576;\\n"\n                                 "SELECT',
  '        for line in self.lab_sql(""\n                                 "SELECT',
  W + "RealOpsTests.test_the_column_list_query_runs_with_the_raised_group_concat_limit"),
 ("W28 a missing or unreadable MinIO directory skipped silently (finding 9)", "q1e_lab_window.py",
  'os.walk(root, onerror=unreadable)', 'os.walk(root)',
  W + "RealOpsTests.test_minio_digest_fails_on_a_missing_root_or_an_unreadable_directory"),
 ("W29 L10 removes state.json before the archive dir is fsynced (finding 13)", "q1e_lab_window.py",
  '        fsync_dir(archive)                      # the archived record is durable before state.json goes\n', '',
  W + "EnterLeaveTests.test_l10_makes_the_archive_durable_before_removing_state"),
 ("P1 prod_ro: a backslash client command admitted (finding 1)", "q1e_prod_ro.sh",
  """  case "$q" in *'\\'*) refuse "no backslash (mysql client commands)";; esac\n""", '',
  W + "ProdRoGuardTests.test_non_read_statements_are_refused_before_any_docker_call"),
 ("P2 prod_ro: INTO OUTFILE/DUMPFILE admitted (finding 1)", "q1e_prod_ro.sh",
  '  case "$low" in *"into outfile"*|*"into dumpfile"*) refuse "file write";; esac\n', '',
  W + "ProdRoGuardTests.test_non_read_statements_are_refused_before_any_docker_call"),
 ("P5 prod_ro: SQL comments admitted (review fix1 A)", "q1e_prod_ro.sh",
  "  case \"$q\" in *'/*'*|*'#'*|*'--'*) refuse \"no SQL comments (they would split the keywords checked below)\";; esac\n", '',
  W + "ProdRoGuardTests.test_non_read_statements_are_refused_before_any_docker_call"),
 ("P3 prod_ro: the mysql system command left enabled (finding 1)", "q1e_prod_ro.sh",
  '--batch --skip-system-command --init-command', '--batch --init-command',
  W + "ProdRoGuardTests.test_the_in_tree_statements_pass_and_run_without_the_system_command"),
 ("P4 prod_ro: the stale match not NULL-safe (finding 10)", "q1e_prod_ro.sh",
  'AND (update_time IS NULL OR (id, update_time) NOT IN ($STALE))), 0) AS active',
  'AND (id, update_time) NOT IN ($STALE)), 0) AS active',
  W + "ProdRoGuardTests.test_idle_counts_a_null_update_time_as_active"),
 ("S5 probes: a failed gateway inspect with partial output accepted (review fix1 B)", "q1e_l14_window_probes.sh",
  '  || { echo "gateway network inspect failed"; echo "result=FAIL (discovery)"; exit 1; }', '  || true',
  W + "ProbesScriptTests.test_a_partial_discovery_with_a_failed_inspect_fails"),
 ("S1 probes: an empty production discovery accepted (finding 5)", "q1e_l14_window_probes.sh",
  '[ "${#PROD_IPS[@]}" -gt 0 ] ||', 'true ||',
  W + "ProbesScriptTests.test_an_empty_discovery_fails_before_any_probe"),
 ("S2 probes: an empty gateway discovery accepted (finding 5)", "q1e_l14_window_probes.sh",
  '[ "${#GATEWAYS[@]}" -gt 0 ] ||', 'true ||',
  W + "ProbesScriptTests.test_an_empty_discovery_fails_before_any_probe"),
 ("S3 probes: lab store and chat-stub addresses not required (finding 5)", "q1e_l14_window_probes.sh",
  '  for v in M1 M2 FE FR FEP FRP LP API_Q1E API_LAB QD MY KV MI NA JE CS; do',
  '  for v in M1 M2 FE FR FEP FRP LP API_Q1E API_LAB QD JE; do',
  W + "ProbesScriptTests.test_every_lab_address_used_by_a_probe_is_required"),
 ("S4 probes: no stand-in cleanup trap (finding 6)", "q1e_l14_window_probes.sh",
  """trap '$T docker rm -f "$STANDIN" >/dev/null 2>&1' EXIT\n""", '',
  W + "ProbesScriptTests.test_a_killed_run_still_removes_the_standin"),
]


def sha(path):
    with open(path, "rb") as stream:
        return hashlib.sha256(stream.read()).hexdigest()


def run(tmp, tests):
    cmd = ["timeout", "600", sys.executable, "-B", "-m", "unittest", "-v"] + tests
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=os.path.join(tmp, "vision_sidecar"))
    err = r.stderr
    ran = re.search(r"^Ran (\d+) tests? in", err, re.M)
    ran = int(ran.group(1)) if ran else None
    tail = " | ".join(l for l in err.strip().splitlines() if l.startswith(("FAILED", "OK", "Ran")))
    if any(marker in err for marker in ("Failed to import test module", "_FailedTest", "unittest.loader")):
        return "INCONCLUSIVE", r, tail + " | loader error"
    if r.returncode == 0 and ran == len(tests) and re.search(r"^OK\b", err, re.M):
        return "GREEN", r, tail
    if r.returncode != 0 and ran == len(tests) and re.search(r"^FAILED \(", err, re.M) and \
            all(failed_inside(err, t) for t in tests):
        return "KILLED", r, tail
    return "INCONCLUSIVE", r, tail


def failed_inside(err, test):
    """True when unittest -v reports `test` (module.Class.method) as FAIL or ERROR (a subTest too) and its traceback
    has a frame inside that test method of that module."""
    module, klass, method = test.split(".")
    header = re.compile(r"^(?:FAIL|ERROR): %s \((?:[\w.]+\.)?%s(?:\.%s)?\)(?: \(.*\))?$"
                        % (re.escape(method), re.escape(klass), re.escape(method)), re.M)
    for match in header.finditer(err):
        end = err.find("\n" + "=" * 70, match.end())
        block = err[match.end(): end if end != -1 else len(err)]
        if re.search(r'File "[^"]*%s\.py", line \d+, in %s\n' % (re.escape(module), re.escape(method)), block):
            return True
    return False


def main():
    only = sys.argv[1:]
    chosen = [m for m in MUTANTS if not only or m[0].split()[0] in only]
    live = {rel: sha(src) for rel, src in FILES.items()}
    sources = {}
    tmp = tempfile.mkdtemp(prefix="q1e2-mutation-")
    code = 0
    try:
        for rel, src in FILES.items():
            dst = os.path.join(tmp, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
            with open(dst, encoding="utf-8") as stream:
                sources[rel] = stream.read()
        tests = sorted({t for m in chosen for t in m[4].split()})
        state, r, tail = run(tmp, tests)
        print("%-74s %s exit=%d %s" % ("BASELINE (%d pinning tests, unmutated copy)" % len(tests), state, r.returncode, tail))
        if state != "GREEN":
            print(r.stderr[-3000:])
            return 2
        for name, f, old, new, mtests in chosen:
            rel = "vision_sidecar/harness/" + f
            dst = os.path.join(tmp, rel)
            assert sources[rel].count(old) == 1, (name, sources[rel].count(old))
            try:
                with open(dst, "w", encoding="utf-8") as stream:
                    stream.write(sources[rel].replace(old, new))
                state, r, tail = run(tmp, mtests.split())
            finally:
                with open(dst, "w", encoding="utf-8") as stream:
                    stream.write(sources[rel])
            print("%-74s %s exit=%d %s" % (name, state, r.returncode, tail))
            if state == "GREEN":
                print("   !!! MUTANT SURVIVED")
                code = max(code, 1)
            elif state == "INCONCLUSIVE":
                print("   ??? INCONCLUSIVE:", r.stderr[-1500:])
                code = 2
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        changed = [rel for rel, digest in live.items() if sha(FILES[rel]) != digest]
        print("live tree unchanged:", not changed, changed or "")
        if changed:
            code = 2
    killed = code == 0
    print("%d mutants; all killed: %s" % (len(chosen), killed))
    return code


if __name__ == "__main__":
    sys.exit(main())
