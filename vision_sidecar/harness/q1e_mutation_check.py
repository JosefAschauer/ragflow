"""Q1-e1 mutation check of test_q1e_servers.py (host tool; runs the pinning tests in the lab runtime via docker).

The live tree is never mutated (it is bind-mounted into the lab app containers). The checker copies the test, the
harness files it needs and internal/forkquery/gateway.go into a temporary directory laid out like the repository,
mounts it read-only into a throwaway lab-runtime container, and mutates only that copy.
  1. Baseline: every pinning test runs on the unmutated copy and must report `Ran N` and `OK`.
  2. Each mutant applies exactly one textual replacement (asserting a single match) to the copy and runs only its
     pinning test(s) with `unittest -v`. KILLED only when the exit is non-zero, unittest prints `FAILED (` and
     `Ran N` with N the number of named tests, and every named test is reported FAIL or ERROR with a traceback frame
     inside that test method. SURVIVED when it prints `OK` with that `Ran N`. A loader error (`Failed to import test
     module`, `_FailedTest`, `unittest.loader`) or anything else (timeout 124, docker error) is INCONCLUSIVE. The copy is restored from memory after every mutant.
Exit 0: baseline green and every mutant killed; 1: a mutant survived; 2: baseline not green or a result inconclusive.
Usage: python3 q1e_mutation_check.py [M1 M2 ...]   (Q1E_MUTATION_IMAGE overrides the image, to test the checker)"""
import hashlib, os, re, shutil, subprocess, sys, tempfile
HARNESS = os.path.dirname(os.path.abspath(__file__))
SIDECAR = os.path.dirname(HARNESS)
REPO = os.path.dirname(SIDECAR)
IMAGE = os.environ.get("Q1E_MUTATION_IMAGE", "ragflow-go-lab-app:local")  # override only to test the checker
FILES = {"vision_sidecar/test_q1e_servers.py": os.path.join(SIDECAR, "test_q1e_servers.py"),
         "vision_sidecar/harness/q1e_common.py": os.path.join(HARNESS, "q1e_common.py"),
         "vision_sidecar/harness/q1e_qdrant_proxy.py": os.path.join(HARNESS, "q1e_qdrant_proxy.py"),
         "vision_sidecar/harness/q1e_model_server.py": os.path.join(HARNESS, "q1e_model_server.py"),
         # the proxy imports q1e_prodbug (the PB-3 exclusion), which runs the vendored string_utils on use
         "vision_sidecar/harness/q1e_prodbug.py": os.path.join(HARNESS, "q1e_prodbug.py"),
         "vision_sidecar/vendor/common/string_utils.py": os.path.join(SIDECAR, "vendor", "common", "string_utils.py"),
         "internal/forkquery/gateway.go": os.path.join(REPO, "internal", "forkquery", "gateway.go")}
MUTANTS = [
 ("M1 admit a write route (POST points/* prefix)", "q1e_qdrant_proxy.py",
  '("POST", re.compile(r"^/collections/%s/points$" % NAME)),', '("POST", re.compile(r"^/collections/%s/points(/.*)?$" % NAME)),',
  "AdmitRuleTests.test_every_write_route_is_refused_and_never_forwarded"),
 ("M2 PUT verb not checked for writes (PUT points admitted as POST)", "q1e_qdrant_proxy.py",
  "        if method == verb and pattern.match(path):\n            return (\"forward\", \"qdrant\")",
  "        if pattern.match(path):\n            return (\"forward\", \"qdrant\")",
  "AdmitRuleTests.test_every_write_route_is_refused_and_never_forwarded"),
 ("M3 canned index forwarded instead of answered", "q1e_qdrant_proxy.py",
  '    ("PUT", re.compile(r"^/collections/%s/index$" % NAME), INDEX_ANSWER),\n', '',
  "AdmitRuleTests.test_index_and_create_are_answered_locally"),
 ("M4 an admitted read dropped (exists)", "q1e_qdrant_proxy.py",
  '    ("GET", re.compile(r"^/collections/%s/exists$" % NAME)),\n', '',
  "AdmitRuleTests.test_every_listed_read_is_admitted"),
 ("M5 key without the path", "q1e_common.py",
  'material = "\\n".join((endpoint, method, path, query, canonical))', 'material = "\\n".join((endpoint, method, query, canonical))',
  "KeyingTests.test_empty_body_gets_on_different_paths_do_not_collide"),
 ("M6 key without the endpoint (listener)", "q1e_common.py",
  'material = "\\n".join((endpoint, method, path, query, canonical))', 'material = "\\n".join((method, path, query, canonical))',
  "ModelServerTests.test_score_on_the_two_listeners_does_not_collide"),
 ("M7 key without the query string", "q1e_common.py",
  'material = "\\n".join((endpoint, method, path, query, canonical))', 'material = "\\n".join((endpoint, method, path, canonical))',
  "KeyingTests.test_unknown_request_fails_loudly"),
 ("M8 cursor never advances (repeats answer the first recording)", "q1e_common.py",
  "        self.cursors[(store, key)] = index + 1\n", "",
  "KeyingTests.test_identical_requests_replay_in_recorded_order_then_fail_past_count"),
 ("M9 past-count answers the last recording", "q1e_common.py",
  '        if index >= len(items):\n            return None, "past_count"', '        if index >= len(items):\n            index = len(items) - 1',
  "KeyingTests.test_identical_requests_replay_in_recorded_order_then_fail_past_count"),
 ("M10 unknown answered empty 200", "q1e_common.py",
  '            if mode == "replay":\n                raise Failure(why,', '            if mode == "replay":\n                return 200, "application/json", b""\n                raise Failure(why,',
  "KeyingTests.test_unknown_request_fails_loudly"),
 ("M11 transform does not recurse into nested prefetch", "q1e_qdrant_proxy.py",
  '        node["params"] = _with_exact(node.get("params"))\n        _walk_prefetch(node.get("prefetch"))',
  '        node["params"] = _with_exact(node.get("params"))',
  "ExactTransformTests.test_transform_sets_exact_everywhere_and_keeps_the_rescore"),
 ("M12 transform ignores a single-object prefetch", "q1e_qdrant_proxy.py",
  '    elif isinstance(node, dict):\n        node["params"]', '    elif isinstance(node, dict) and False:\n        node["params"]',
  "ExactTransformTests.test_transform_sets_exact_everywhere_and_keeps_the_rescore"),
 ("M13 transform replaces params (drops the quantization rescore)", "q1e_qdrant_proxy.py",
  '    out = dict(params) if isinstance(params, dict) else {}', '    out = {}',
  "ExactTransformTests.test_transform_sets_exact_everywhere_and_keeps_the_rescore"),
 ("M14 top-level params not transformed", "q1e_qdrant_proxy.py",
  '    out["params"] = _with_exact(out.get("params"))\n    _walk', '    _walk',
  "ExactTransformTests.test_text_hybrid_and_bare_bodies"),
 ("M15 transformed body stored instead of the untouched one", "q1e_common.py",
  '                    entry["transformed"] = canonical_body(transformed)', '                    entry["transformed"] = entry["request"] = entry["request_raw"] = canonical_body(transformed)',
  "ExactTransformTests.test_proxy_stores_the_untouched_body_forwards_the_copy_and_keys_on_the_untouched"),
 ("M16 transform applied to scroll bodies too", "q1e_qdrant_proxy.py",
  '    if method != "POST" or not QUERY_PATH.match(path) or not raw:', '    if method != "POST" or not raw:',
  "ExactTransformTests.test_proxy_stores_the_untouched_body_forwards_the_copy_and_keys_on_the_untouched"),
 ("M17 no outside-window check", "q1e_common.py",
  '        if mode in WINDOWED and w is None:\n            raise Failure("outside_window"', '        if False:\n            raise Failure("outside_window"',
  "WindowTests.test_record_and_replay_outside_a_window_fail WindowTests.test_canned_answers_need_a_window_too"),
 ("M18 write store overwritten at begin", "q1e_common.py",
  '            if os.path.exists(store_path(root, store, case)):', '            if False:',
  "WindowTests.test_window_control_rules"),
 ("M19 replay reads one store for every case (k1)", "q1e_common.py",
  '                self.answers[read] = self._load(root, read, case, "read store")', '                self.answers[read] = self._load(root, read, "k1", "read store")',
  "WindowTests.test_stores_are_persisted_per_case_and_replayed_per_case"),
 ("M20 record-on-miss forwards hits", "q1e_common.py",
  '            hit, why = w.next_answer(cfg["read"], key)\n', '            hit, why = (w.next_answer(cfg["read"], key) if mode == "replay" else (None, "unknown"))\n',
  "ModelServerTests.test_record_on_miss_replays_hits_forwards_misses_and_writes_both"),
 ("M21 key on the transformed body", "q1e_common.py",
  '        canonical = canonical_body(raw)\n        key =', '        canonical = canonical_body((self.transform(method, path, raw, cfg)[0] if cfg["exact"] and self.transform else None) or raw)\n        key =',
  "ExactTransformTests.test_proxy_stores_the_untouched_body_forwards_the_copy_and_keys_on_the_untouched"),
 ("M22 no catch-all: an internal error drops the connection", "q1e_common.py",
  '                except Exception as err:  # never', '                except ZeroDivisionError as err:  # never',
  "ExactTransformTests.test_an_internal_error_is_a_loud_failure_not_a_dropped_connection"),
 ("M23 fallback answers any route, not only the listed ones", "q1e_common.py",
  '            if fb and "%s %s" % (method, path) in fb["routes"]:', '            if fb:',
  "WindowTests.test_replay_fallback_routes_answer_from_the_startup_store"),
 ("M24 slow flag never set", "q1e_common.py",
  '        if record["elapsed_ms"] > self.slow_ms:', '        if False:',
  "WindowTests.test_slow_calls_are_flagged WindowTests.test_a_failed_upstream_call_is_timed_flagged_and_carries_the_case"),
 ("M25 mode change accepted while a window is open", "q1e_common.py",
  '                    if self.window is not None:\n                        raise ValueError("window %s is open" % self.window.case)\n                    merged',
  '                    merged',
  "WindowTests.test_window_control_rules"),
 ("M26 end overwrites a store that appeared meanwhile", "q1e_common.py",
  '        os.link(tmp, path)', '        os.replace(tmp, path)',
  "WindowTests.test_end_never_overwrites_a_store_that_appeared_meanwhile"),
 ("M27 refusal answered 500 instead of 403", "q1e_common.py",
  'raise Failure("refused", decision[1], status=403)', 'raise Failure("refused", decision[1], status=500)',
  "AdmitRuleTests.test_every_write_route_is_refused_and_never_forwarded"),
 ("M28 refusal without the X-Q1e-Failure header", "q1e_common.py",
  '            if failure:\n                self.send_header(FAILURE_HEADER, failure)',
  '            if failure and failure != "refused":\n                self.send_header(FAILURE_HEADER, failure)',
  "AdmitRuleTests.test_every_write_route_is_refused_and_never_forwarded"),
 ("M29 window cleared before the stores are written", "q1e_common.py",
  '        for store, entries in sorted(w.snapshot["entries"].items()):', '        self.window = None\n        for store, entries in sorted(w.snapshot["entries"].items()):',
  "WindowTests.test_a_failed_end_keeps_the_window_and_a_retry_persists_it"),
 ("M30 stores written with ensure_ascii=False", "q1e_common.py",
  'json.dump(doc, stream, ensure_ascii=True, sort_keys=True)', 'json.dump(doc, stream, ensure_ascii=False, sort_keys=True)',
  "WindowTests.test_a_lone_surrogate_in_a_body_is_persisted_and_replayed"),
 ("M31 a failed upstream call is only logged (no case, no slow)", "q1e_common.py",
  '            self._timed({"call": "%s %s" % (method, path), "endpoint": endpoint, "class": klass, "elapsed_ms": elapsed,\n',
  '            self.log({"call": "%s %s" % (method, path), "endpoint": endpoint, "class": klass, "elapsed_ms": elapsed,\n',
  "WindowTests.test_a_failed_upstream_call_is_timed_flagged_and_carries_the_case"),
 ("M32 a client that hangs up is not recorded", "q1e_common.py",
  '                core.note_client_gone(token, self.command, split.path, err)', '                pass',
  "WindowTests.test_a_client_that_hangs_up_is_recorded_as_client_gone"),
 ("M33 control without the catch-all (a write error drops the connection)", "q1e_common.py",
  '            except Exception as err:  # never a dropped control connection', '            except ZeroDivisionError as err:  # never a dropped control connection',
  "WindowTests.test_a_failed_end_keeps_the_window_and_a_retry_persists_it"),
 ("M34 canned index answer diverges from the Go gateway literal", "q1e_qdrant_proxy.py",
  'INDEX_ANSWER = b\'{"result":{"operation_id":0,"status":"completed"}', 'INDEX_ANSWER = b\'{"result":{"operation_id":0,"status":"acknowledged"}',
  "AdmitRuleTests.test_the_canned_index_answer_is_the_go_gateways_literal"),
 ("M35 no freeze: a closing window still accepts requests", "q1e_common.py",
  '                    if w is not None and w.closing:', '                    if False:',
  "ModelServerTests.test_end_freezes_the_window_and_a_retry_publishes_the_snapshot"),
 ("M36 snapshot recomputed on every end call (snapshot set only if None)", "q1e_common.py",
  '            if w.snapshot is None:\n                summary = {', '            if True:\n                summary = {',
  "WindowTests.test_a_snapshot_frozen_during_the_drain_is_kept"),
 ("M37 end does not wait for answers in flight", "q1e_common.py",
  '                while w.inflight > 0 and time.monotonic() < deadline:', '                while False:',
  "WindowTests.test_end_waits_for_an_answer_in_flight_so_its_client_gone_lands_in_its_case"),
 ("M38 a failure is attributed to whatever window is open", "q1e_common.py",
  '        w = self._mine(token)\n        in_window', '        w = self.window\n        in_window',
  "WindowTests.test_a_client_gone_after_a_timed_out_drain_goes_to_its_own_case_late_list"),
 ("M39 a temp cleanup error fails the published store", "q1e_common.py",
  '        except OSError as err:\n            (log or', '        except ZeroDivisionError as err:\n            (log or',
  "WindowTests.test_a_temp_file_cleanup_error_never_fails_a_published_store"),
 ("M40 begin answers no counter snapshot", "q1e_common.py",
  'return 200, {"ack": case, "config": self.config, "process": self.counter_snapshot()}',
  'return 200, {"ack": case, "config": self.config}',
  "WindowTests.test_counter_snapshots_at_end_and_begin_show_a_request_between_cases"),
 ("M41 no margin timeout candidate", "q1e_common.py",
  '("margin", record["elapsed_ms"] >= self.margin_ms)', '("margin", False)',
  "WindowTests.test_timeout_candidates_are_per_call_facts_and_repeats_are_occurrence_records"),
 ("M42 server-side retry verdict reintroduced (attempt > 1 is a timeout candidate)", "q1e_common.py",
  '("error", "error" in record))\n', '("error", "error" in record), ("retry", record.get("attempt", 1) > 1))\n',
  "WindowTests.test_timeout_candidates_are_per_call_facts_and_repeats_are_occurrence_records"),
 ("M43 a second end(k) while the first drains is not refused 409", "q1e_common.py",
  '        if w.closer:\n            raise Failure("end_busy"', '        if False:\n            raise Failure("end_busy"',
  "WindowTests.test_a_second_end_while_the_first_drains_is_refused_and_the_next_window_is_intact"),
 ("M44 no window-is-w recheck after the drain wait", "q1e_common.py",
  '                    if self.window is not w:\n', '                    if False:\n',
  "WindowTests.test_a_closer_whose_window_was_replaced_during_the_drain_stops_and_never_touches_the_new_one"),
 ("M45 end clears self.window even when it is another window", "q1e_common.py",
  '        if self.window is w:\n            self.window = None', '        if True:\n            self.window = None',
  "WindowTests.test_end_clears_only_its_own_window"),
 ("M46 releases and failures matched on the case string, not the token", "q1e_common.py",
  'w.token == token else None', 'w.case == token[1] else None',
  "WindowTests.test_a_straggler_of_an_earlier_window_with_the_same_case_id_never_touches_the_new_one"),
 ("M47 an exception escaping handle() leaks the inflight slot", "q1e_common.py",
  '            except BaseException:\n                self.request_done(token)\n                raise', '            except BaseException:\n                raise',
  "WindowTests.test_an_exception_escaping_handle_releases_the_inflight_slot"),
 ("M48 411/413 refusals only counted, not recorded in the window", "q1e_common.py",
  '            self._record(token, "refused", {', '            (self.count("refused"), {',
  "WindowTests.test_chunked_and_oversize_refusals_are_failures_of_the_window"),
 ("M49 occurrence records dropped", "q1e_common.py",
  '        w.occurrences.append({', '        dict({',
  "WindowTests.test_timeout_candidates_are_per_call_facts_and_repeats_are_occurrence_records "
  "WindowTests.test_replayed_answers_and_their_failures_are_occurrence_records"),
 ("M50 replayed answers not recorded as occurrences (forwarded only)", "q1e_common.py",
  '        if w is None or not keyed:', '        if w is None or not keyed or str(keyed[0].get("source")).startswith("replay"):',
  "WindowTests.test_replayed_answers_and_their_failures_are_occurrence_records"),
 ("M51 late failures keyed by case id, not generation", "q1e_common.py",
  '    return "%s#%d" % (token[1], token[0]) if token else "-"', '    return token[1] if token else "-"',
  "WindowTests.test_a_straggler_of_an_earlier_window_with_the_same_case_id_never_touches_the_new_one"),
 ("M52 state hands out the live counters and late lists", "q1e_common.py",
  '        return json.loads(json.dumps(\n', '        return dict((\n',
  "WindowTests.test_state_is_a_copy_serialised_outside_the_lock"),
 ("M53 a KeyError while closing answers 409 control_refused", "q1e_common.py",
  '            except ValueError as err:   # request validation only',
  '            except (ValueError, KeyError) as err:   # request validation only',
  "WindowTests.test_an_internal_error_while_closing_is_a_control_error_not_a_refusal"),
]


def sha(path):
    with open(path, "rb") as stream:
        return hashlib.sha256(stream.read()).hexdigest()


def run(tmp, tests):
    cmd = ["timeout", "600", "docker", "run", "--rm", "--network", "none", "--volumes-from", "ragflow-go-app-ingestor-1",
           "--pull", "never", "--user", "0:1000", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--tmpfs", "/tmp",
           "-v", "%s:/q1emut:ro" % tmp, "-w", "/q1emut/vision_sidecar", "--entrypoint", "/lab-python/bin/python",
           IMAGE, "-B", "-m", "unittest", "-v"] + ["test_q1e_servers." + t for t in tests]
    r = subprocess.run(cmd, capture_output=True, text=True)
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
    """True when unittest -v reports `test` (Class.method) as FAIL or ERROR and its traceback has a frame inside that
    test method of test_q1e_servers.py (the failure originates in the pin, not in loading or another test)."""
    klass, method = test.split(".")
    header = re.compile(r"^(?:FAIL|ERROR): %s \((?:[\w.]+\.)?%s(?:\.%s)?\)$" % (re.escape(method), re.escape(klass),
                                                                           re.escape(method)), re.M)
    match = header.search(err)
    if not match:
        return False
    end = err.find("\n" + "=" * 70, match.end())
    block = err[match.end(): end if end != -1 else len(err)]
    return re.search(r'File "[^"]*test_q1e_servers\.py", line \d+, in %s\n' % re.escape(method), block) is not None


def main():
    only = sys.argv[1:]
    chosen = [m for m in MUTANTS if not only or m[0].split()[0] in only]
    live = {rel: sha(src) for rel, src in FILES.items()}
    sources = {}
    tmp = tempfile.mkdtemp(prefix="q1e-mutation-")
    code = 0
    try:
        os.chmod(tmp, 0o755)
        for rel, src in FILES.items():
            dst = os.path.join(tmp, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            for d in (os.path.dirname(dst), os.path.dirname(os.path.dirname(dst))):
                os.chmod(d, 0o755)
            shutil.copyfile(src, dst)
            os.chmod(dst, 0o644)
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
    return code


if __name__ == "__main__":
    sys.exit(main())
