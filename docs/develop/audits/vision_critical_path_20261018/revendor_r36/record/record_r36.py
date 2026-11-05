"""r36: record every request sequence the query worker sends to harness/q1_fake_gateway.py while the lab-image
test_canonical_query module runs (one sequence per gateway configure, i.e. per worker request), tagged with the test
id. Bodies are truncated as internal/forkquery/testdata/recorded_requests.json does (dense vectors: first 4 values;
multivectors: first 2 rows of 4). Prints JSON [{test, requests}] on stdout; the unittest summary goes to stderr."""
import json
import sys
import unittest

sys.path.insert(0, "/sidecar")
from harness import q1_fake_gateway as fg  # noqa: E402

SEQUENCES = []
CURRENT = ["<none>"]


def truncate(node):
    if isinstance(node, dict):
        return {k: (truncate_vector(v) if k in ("query", "nearest") and isinstance(v, list) else truncate(v))
                for k, v in node.items()}
    if isinstance(node, list):
        return [truncate(item) for item in node]
    return node


def truncate_vector(value):
    if value and isinstance(value[0], list):
        return [row[:4] for row in value[:2]]
    return value[:4]


def flush(gateway):
    if gateway.requests:
        SEQUENCES.append({"test": getattr(gateway, "r36_test", CURRENT[0]), "requests": [
            {"method": r["method"], "path": r["path"], "body": truncate(r["body"])} for r in gateway.requests]})


original_configure = fg.FakeGateway.configure
original_close = fg.FakeGateway.close


def configure(self, *args, **kwargs):
    with self.lock:
        flush(self)
    original_configure(self, *args, **kwargs)
    self.r36_test = CURRENT[0]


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


suite = unittest.defaultTestLoader.loadTestsFromName("test_canonical_query")
outcome = unittest.TextTestRunner(stream=sys.stderr, verbosity=2, resultclass=Result).run(suite)
json.dump(SEQUENCES, sys.stdout)
sys.stderr.write("\nsequences %d failures %d errors %d\n" % (len(SEQUENCES), len(outcome.failures), len(outcome.errors)))
