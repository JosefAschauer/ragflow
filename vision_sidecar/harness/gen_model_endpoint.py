"""Sidecar-side oracle of the model endpoint rule (P-PARSERS T2 U10, design section 4.5, pins EP1, EP2, EP7).

`cases` (default) prints testdata/model_endpoint_cases.json: per case a base, the scheme set, and what
canonical_index._model_endpoint answers: {"host", "port"}, or {"refused": true} for a BoundaryError("model_endpoint")
and for the ValueError urlsplit raises. `nfkc` prints testdata/model_endpoint_nfkc.json: the code points c (surrogates
excluded) for which urlsplit("http://u" + c + "x@h/") raises, as inclusive ranges. Readers: Go
internal/visioncanonical/endpoint_test.go (ModelEndpoint over every case and every code point); the lab regeneration
tests in test_canonical_index.py.

It must run on the lab's Python (3.13.11): urlsplit's bracket and NFKC checks differ between versions.
    docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \
      --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar \
      --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B harness/gen_model_endpoint.py [cases|nfkc]
"""
import contextlib
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

with contextlib.redirect_stdout(sys.stderr):
    import canonical_index as ci  # noqa: E402
    from canonical import BoundaryError  # noqa: E402

HTTP = ["http"]
BOTH = ["http", "https"]
PORT_4300 = "0" * 4298 + "80"
PORT_4301 = "0" * 4299 + "80"

CASES = [
    # Plain bases, today's endpoint_test.go cases.
    (" http://h", HTTP), ("http://h\t", HTTP), ("http://H\nost:9000", HTTP), ("http://h:0", HTTP), ("HTTP://h", HTTP),
    ("http://u@h:81/x", HTTP), ("http://h:", HTTP), ("\x00http://h", HTTP), ("http://h:65535?q#f", HTTP),
    ("http://h:000080", HTTP), ("http://h:0000000", HTTP), ("http://h:0065536", HTTP), ("http://h:+80", HTTP),
    ("http://h: 80", HTTP), ("http://[::1]:5", HTTP), ("http://h:99999", HTTP), ("http://h:\uff180", HTTP),
    ("http://h:80\x00", HTTP), ("https://h", HTTP), ("http:h", HTTP), ("http://h_1", HTTP), ("http://", HTTP),
    ("http://Key.com/", HTTP), ("http://h /v1", HTTP),
    ("https://h", BOTH), ("https://h:0", BOTH), ("https://h:", BOTH), ("https://h:8443/v1", BOTH), ("http://h", BOTH),
    (" https://h", BOTH), ("ftp://h", BOTH), ("https://my_model.example", BOTH), ("https://Key.com/", BOTH),
    # The Kelvin sign (c596fb10c): Python lowercases the hostname with str.lower.
    ("http://\u212aey.com/", BOTH),
    ("http://user:pw@h:8080/v1", BOTH), ("http://u@x@h/", BOTH),
    # Brackets (D8 step 4).
    ("http://a[@h:80/v1", BOTH), ("http://u]@h/", BOTH), ("http://[h/", BOTH), ("http://h]/", BOTH),
    ("http://[::1]:80/v1", BOTH), ("http://[v1.foo]:80/", BOTH), ("http://u[]@v1.foo/", BOTH),
    ("http://u[]@example.com/", BOTH), ("http://[V1.foo]/", BOTH), ("http://x[v1.foo]/", BOTH),
    ("http://[v1.foo]x:80/", BOTH), ("http://[@v1.x]/", BOTH), ("http://[]/", BOTH), ("http://[v1.foo]:/", BOTH),
    ("http://[v1.foo]", BOTH), ("http://[v1.]/", BOTH), ("http://[vg.foo]/", BOTH), ("http://[127.0.0.1]/", BOTH),
    ("http://u[]@v1.foo:8080/", BOTH), ("http://[v1.foo]:99999/", BOTH),
    # NFKC (D8 step 5).
    ("http://u\uff0fx@h/v1", BOTH), ("http://u\uff03x@h:80/v1", BOTH), ("http://u\uff20x@h/", BOTH),
    ("http://\u00fcser@h/", BOTH), ("http://h\u00fc/", BOTH), ("http://u\u2100x@h/", BOTH),
    # Control characters (D8 step 1).
    ("http://h\r:80/", BOTH), ("http://h\t:80/", BOTH), ("http://h\n:80/", BOTH), ("http://h\x01/", BOTH),
    ("\x1f\x01 http://h/", BOTH), ("http://h%41/", BOTH),
    # Ports (D8 step 7).
    ("http://h:0/", BOTH), ("http://h:/", BOTH), ("http://h:65535/", BOTH), ("http://h:65536/", BOTH),
    ("http://h:08080/", BOTH), ("http://h:8a/", BOTH), ("http://h:\u0668/", BOTH), ("http://h:\u00b2/", BOTH),
    ("http://h:" + PORT_4300 + "/", BOTH), ("http://h:" + PORT_4301 + "/", BOTH), ("http://h:80:90/", BOTH),
]


def outcome(base, schemes):
    try:
        host, port = ci._model_endpoint({"api_base": base}, tuple(schemes))
    except BoundaryError as error:
        assert str(error) == "model_endpoint", error
        return {"refused": True}
    except ValueError:
        return {"refused": True}
    return {"host": host, "port": port}


def cases():
    out, seen = [], set()
    for base, schemes in CASES:
        assert (base, tuple(schemes)) not in seen, base
        seen.add((base, tuple(schemes)))
        out.append(dict({"base": base, "schemes": schemes}, **outcome(base, schemes)))
    return out


def raises(base):
    try:
        urlsplit(base)
    except ValueError:
        return True
    return False


def nfkc():
    ranges = []
    for code in range(0x110000):
        if 0xD800 <= code <= 0xDFFF:
            continue
        base = "http://u" + chr(code) + "x@h/"
        refused = raises(base)
        # The endpoint rule refuses exactly these: host "h" (or "u" when c ends the netloc) passes the pattern.
        assert refused == ("refused" in outcome(base, BOTH)), hex(code)
        if refused:
            if ranges and ranges[-1][1] == code - 1:
                ranges[-1][1] = code
            else:
                ranges.append([code, code])
    return {"template": "http://u{c}x@h/", "python": sys.version.split()[0], "raises": ranges}


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "cases"
    print(json.dumps(cases() if which == "cases" else nfkc(), indent=1, ensure_ascii=True))
