"""itsdangerous decoding goldens for the Go route shell's login_required (Gate Q1, plan q1d3 v4 C9).

The fork's `_load_user` (vendor/api/apps/__init__.py:191-215) decodes the Authorization token with
`URLSafeTimedSerializer(secret_key).loads(token)` — no `max_age`, so the token never expires by age — and uses
`str()` of the decoded value as the access token to look up. The Go shell ports that decoding
(`internal/forkquery/route/auth.go` `loadsAccessToken`); this generator records what the real itsdangerous answers for
tokens minted with a fixed secret and for hand-crafted variants of them (padding, alphabet, non-ASCII bytes, timestamp
edges, non-string payloads), and prints `testdata/q1_auth_goldens.json`, which `internal/forkquery/route/
auth_goldens_test.go` asserts. Each recorded outcome is `{"ok": true, "value": str(result)}` or `{"ok": false,
"error": <exception class>}`; every exception falls through to the fork's API-token block. Run in the lab runtime
(CPython 3.13, the production venv's itsdangerous):

    docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 --cap-drop ALL \\
      --security-opt no-new-privileges --tmpfs /tmp -w /sidecar --entrypoint /lab-python/bin/python \\
      ragflow-go-lab-app:local -B harness/gen_auth_goldens.py > testdata/q1_auth_goldens.json
"""
import json
import sys
import time
from importlib.metadata import version

from itsdangerous import Signer, TimestampSigner
from itsdangerous.encoding import base64_encode
from itsdangerous.url_safe import URLSafeTimedSerializer

SECRET = "q1d3-auth-golden-secret-0f3a9c"
OTHER_SECRET = "another-secret"
ACCESS_TOKEN = "a1b2c3d4e5f60718293a4b5c6d7e8f90"  # 32 chars, as the fork's uuid hex tokens
AGE = 48 * 3600
AHEAD = 3600
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


class Aged(TimestampSigner):
    def get_timestamp(self):
        return int(time.time()) - AGE


class Ahead(TimestampSigner):
    def get_timestamp(self):
        return int(time.time()) + AHEAD


def loads(token):
    try:
        return {"ok": True, "value": str(URLSafeTimedSerializer(secret_key=SECRET).loads(token))}
    except Exception as e:  # noqa: BLE001 - the fork's JWT block catches everything
        return {"ok": False, "error": type(e).__name__}


def age_of(token):
    _value, ts = URLSafeTimedSerializer(secret_key=SECRET).loads(token, return_timestamp=True)
    return int(time.time() - ts.timestamp())


def signed(value):
    """A token over a crafted `payload.timestamp` value, signed as the serializer's signer signs."""
    signer = URLSafeTimedSerializer(secret_key=SECRET).make_signer()
    return Signer.sign(signer, value).decode("ascii")


def split(token):
    value, sig = token.rsplit(".", 1)
    payload, ts = value.rsplit(".", 1)
    return payload, ts, sig


def main():
    s = URLSafeTimedSerializer(secret_key=SECRET)
    fresh = s.dumps(ACCESS_TOKEN)
    payload, ts, sig = split(fresh)
    aged = URLSafeTimedSerializer(secret_key=SECRET, signer=Aged).dumps(ACCESS_TOKEN)
    ahead = URLSafeTimedSerializer(secret_key=SECRET, signer=Ahead).dumps(ACCESS_TOKEN)
    assert abs(age_of(aged) - AGE) < 60, age_of(aged)
    assert abs(age_of(ahead) + AHEAD) < 60, age_of(ahead)
    assert abs(age_of(fresh)) < 60
    assert len(sig) == 27 and "=" not in sig

    last = sig[-1]
    same_top_bits = [c for c in ALPHABET if ALPHABET.index(c) >> 2 == ALPHABET.index(last) >> 2 and c != last]
    with_sig = lambda new_sig: payload + "." + ts + "." + new_sig  # noqa: E731
    with_ts = lambda new_ts: signed(payload + "." + new_ts)  # noqa: E731
    with_payload = lambda new_payload: signed(new_payload + "." + ts)  # noqa: E731
    ts_bytes = lambda n: base64_encode(n.to_bytes((n.bit_length() + 7) // 8, "big").lstrip(b"\x00")).decode()  # noqa: E731

    cases = [
        ("fresh", fresh),
        ("48 h old", aged),
        ("1 h ahead", ahead),
        ("nested Bearer", "Bearer " + fresh),
        ("tampered payload", payload[:-1] + ("A" if payload[-1] != "A" else "B") + "." + ts + "." + sig),
        ("wrong secret", URLSafeTimedSerializer(secret_key=OTHER_SECRET).dumps(ACCESS_TOKEN)),
        ("compressed payload", s.dumps("x" * 200)),
        ("signature =AAAA", with_sig(sig + "=AAAA")),
        ("signature ==AAAA", with_sig(sig + "==AAAA")),
        ("signature =", with_sig(sig + "=")),
        ("signature ==", with_sig(sig + "==")),
        ("== after 4 signature characters", with_sig(sig[:4] + "==" + sig[4:])),
        ("== after 5 signature characters", with_sig(sig[:5] + "==" + sig[5:])),
        ("= after 1 signature character", with_sig(sig[:1] + "=" + sig[1:])),
        ("standard alphabet signature", with_sig(sig.replace("-", "+").replace("_", "/"))),
        ("non-ascii suffix", with_sig(sig + "Ã©")),
        ("space inside the signature", with_sig(sig[:10] + " " + sig[10:])),
        ("signature truncated by one", with_sig(sig[:-1])),
        ("empty signature", with_sig("")),
        ("no signature separator", payload + "." + ts),
    ]
    # Named by position, not by character: the fresh signature (and so its last character) changes with the
    # minting time, and the regenerated goldens must equal the committed ones.
    cases += [("non-canonical last character %d" % (i + 1), with_sig(sig[:-1] + c))
              for i, c in enumerate(same_top_bits)]
    cases += [("trailing spaces %d" % n, fresh + " " * n) for n in range(1, 7)]
    # Whitespace an HTTP server leaves at the end of a header value (obs-text, latin-1 decoded): the fork's
    # header split keeps it on the token, and itsdangerous pads on its UTF-8 length.
    cases += [("trailing Unicode whitespace %d" % (i + 1), fresh + suffix)
              for i, suffix in enumerate(["\xa0\xa0", " \xa0\xa0", "\x85", "\x85 \xa0"])]
    cases += [
        ("empty timestamp", with_ts("")),
        ("9-byte timestamp", with_ts(base64_encode(b"\x01" * 9).decode())),
        ("timestamp 253402300799", with_ts(ts_bytes(253402300799))),
        ("timestamp 253402300800", with_ts(ts_bytes(253402300800))),
        ("timestamp 2**63", with_ts(ts_bytes(2**63))),
        ("timestamp 2**64-1", with_ts(ts_bytes(2**64 - 1))),
        ("junk-suffixed timestamp", with_ts(ts + "!!")),
        ("junk-suffixed payload", with_payload(payload + "!!")),
        ("payload NaN", s.dumps(float("nan"))),
        ("payload inf", s.dumps(float("inf"))),
        ("payload 35-digit int", s.dumps(12345678901234567890123456789012345)),
        ("payload true", s.dumps(True)),
        ("payload null", s.dumps(None)),
        ("payload list", s.dumps([1, 2])),
        ("payload dict with non-ascii", s.dumps({"a": "é"})),
        ("payload 1E5", with_payload(base64_encode(b"1E5").decode())),
        ("payload -0", with_payload(base64_encode(b"-0").decode())),
        ("payload duplicate keys", with_payload(base64_encode(b'{"a":1,"a":2}').decode())),
        ("payload 32-char dict", s.dumps({"z": 1.0, "a": True, "b": None})),
        ("payload with BOM", with_payload(base64_encode(b'\xef\xbb\xbf"x"').decode())),
        ("payload invalid utf-8", with_payload(base64_encode(b'"\xff"').decode())),
        ("payload not json", with_payload(base64_encode(b"{").decode())),
        ("payload empty", with_payload("")),
        ("payload whitespace around", with_payload(base64_encode(b' "' + ACCESS_TOKEN.encode() + b'" ').decode())),
        ("payload short string", s.dumps("short")),
        ("payload blank string", s.dumps("   ")),
        ("payload compressed marker without data", with_payload(".")),
    ]
    names = [name for name, _ in cases]
    assert len(names) == len(set(names)), "duplicate case names"
    out = {"description": __doc__.split("\n\n")[0], "python": sys.version.split()[0], "itsdangerous": version("itsdangerous"),
           "secret": SECRET, "access_token": ACCESS_TOKEN,
           "cases": [{"name": name, "token": token, "want": loads(token)} for name, token in cases]}
    json.dump(out, sys.stdout, ensure_ascii=True, indent=1)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
