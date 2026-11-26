"""RC-247 U-G: record the request sequences the query worker sends to harness/q1_fake_gateway.py while
test_canonical_query.StagesThreeTests runs in the lab image (the r36 recorder's method,
vision_critical_path_20261018/revendor_r36/record/record_r36.py: one sequence per gateway, tagged with the test id;
bodies truncated by the fake's own `truncated`). Prints the golden file
internal/forkquery/testdata/rc247_stages3_requests.json on stdout; the unittest summary goes to stderr."""
import json
import sys
import unittest

sys.path.insert(0, "/sidecar")
from harness import q1_fake_gateway as fg  # noqa: E402

CASES = {
    "test_canonical_query.StagesThreeTests.test_with_global_splits_stage_one_and_returns_points_with_and_without_it":
        "with_global",
    "test_canonical_query.StagesThreeTests.test_without_global_sends_the_two_stage_body": "without_global",
}
PROVENANCE = (
    "Recorded 2026-11-26 (RC-247 lab port, unit U-G): every request the query worker (vision_sidecar/canonical_query.py "
    "with the vendored fork at 121177aa2, rag/utils/qdrant_conn.py _query_points_multivector) sent to "
    "harness/q1_fake_gateway.py in image ragflow-go-lab-app:local (--network none), driven by "
    "test_canonical_query.StagesThreeTests on a fresh worker per case: KBV at vision_search_stages 3 with the TCM "
    "fixture's vision_use_toolkit true. with_global: KBV's per-dataset collection has vision_global (fake flag "
    "vision_global), so it gets the split stage 1 (S23s) after its schema read; the legacy tenant collection has none "
    "and gets S19. without_global: neither has it, both get S19. Recorder: "
    "docs/develop/audits/rc247_lab_port_20261126/record_g/record_rc247.py. Bodies are verbatim except numeric "
    "vectors (first 4 values; multivectors first 2 rows of 4), as recorded_requests.json.")
SEQUENCES = {}
CURRENT = ["<none>"]


def flush(gateway):
    if gateway.requests:
        test = getattr(gateway, "rc247_test", CURRENT[0])
        if test in SEQUENCES:
            raise SystemExit("two gateway sequences for %s" % test)
        SEQUENCES[test] = [{"method": r["method"], "path": r["path"], "body": fg.truncated(r["body"])}
                           for r in gateway.requests]


original_configure = fg.FakeGateway.configure
original_close = fg.FakeGateway.close


def configure(self, *args, **kwargs):
    with self.lock:
        flush(self)
    original_configure(self, *args, **kwargs)
    self.rc247_test = CURRENT[0]


def close(self):
    with self.lock:
        flush(self)
        self.requests = []
    return original_close(self)


fg.FakeGateway.configure = configure
fg.FakeGateway.close = close


class Result(unittest.TextTestResult):
    def startTest(self, test):
        CURRENT[0] = test.id()
        super().startTest(test)


suite = unittest.defaultTestLoader.loadTestsFromName("test_canonical_query.StagesThreeTests")
outcome = unittest.TextTestRunner(stream=sys.stderr, verbosity=2, resultclass=Result).run(suite)
if sorted(SEQUENCES) != sorted(CASES):
    raise SystemExit("recorded %s, want %s" % (sorted(SEQUENCES), sorted(CASES)))
json.dump({"provenance": PROVENANCE, "cases": {CASES[test]: SEQUENCES[test] for test in sorted(CASES)}},
          sys.stdout, indent=1)
sys.stdout.write("\n")
sys.stderr.write("\nsequences %d failures %d errors %d\n" % (len(SEQUENCES), len(outcome.failures), len(outcome.errors)))
