"""Quart/werkzeug form decoding goldens for the Go route shell (Gate Q1, review q1d1_fix findings 4, 5, 8).

The fork's `POST /api/v1/retrieval` reads a multipart body through Quart's `FormDataParser` (werkzeug's
`MultipartDecoder`, `MAX_FORM_PARTS` 1000, `MAX_FORM_MEMORY_SIZE` 500000, silent) and the request's mimetype and
boundary through `werkzeug.http.parse_options_header`. The Go shell ports both
(`internal/forkquery/route/decode.go`); this generator records what the real libraries answer for hand-written
edge cases and a seeded random corpus (the part and field-size limits are pinned by Go-built bodies in
`route_test.go`), and prints `testdata/q1_form_goldens.json`, which
`internal/forkquery/route/form_goldens_test.go` asserts. Run in the lab runtime (CPython 3.13, the production
venv's Quart and werkzeug versions):

    docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 --cap-drop ALL \
      --security-opt no-new-privileges --tmpfs /tmp -w /sidecar --entrypoint /lab-python/bin/python \
      ragflow-go-lab-app:local -B harness/gen_form_goldens.py > testdata/q1_form_goldens.json
"""
import asyncio
import base64
import json
import random
import sys
from urllib.parse import unquote

from importlib.metadata import version

from quart.formparser import FormDataParser
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.http import parse_options_header

SEED = 20261009


class Body:
    """Quart's request body: one chunk, as the test client and a small request deliver it."""

    def __init__(self, data):
        self.data = data

    def __aiter__(self):
        async def chunks():
            yield self.data
        return chunks()

    def __await__(self):
        async def whole():
            return self.data
        return whole().__await__()


def parse_form(content_type, body):
    mimetype, options = parse_options_header(content_type)
    parser = FormDataParser(max_form_memory_size=500_000, max_form_parts=1000)
    try:
        form, _files = asyncio.run(parser.parse(Body(body), mimetype.lower(), len(body), options))
    except RequestEntityTooLarge:
        return {"error": 413}
    return {"form": [[name, value] for name, value in form.to_dict().items()]}


def part(lb, headers, value):
    return b"--BND" + lb + lb.join(headers) + lb + lb + value + lb


FIXED = [
    ("empty disposition", [b"Content-Disposition:"], b"x"),
    ("junk parameter", [b'Content-Disposition: form-data; name="a"; filename=""; junk'], b"x"),
    ("duplicate name", [b'Content-Disposition: form-data; name="a"; name="b"'], b"x"),
    ("unquoted name", [b"Content-Disposition: form-data; name=a"], b"x"),
    ("charset with junk", [b'Content-Disposition: form-data; name="a"', b"Content-Type: text/plain; charset=iso-8859-1; x"], b"\xe9"),
    ("non-ascii name", ['Content-Disposition: form-data; name="é"'.encode()], b"1"),
    ("name*", [b"Content-Disposition: form-data; name*=utf-8''%C3%A9"], b"1"),
    ("filename*", [b"Content-Disposition: form-data; name=\"a\"; filename*=utf-8''x.txt"], b"1"),
    ("escaped quote", [b'Content-Disposition: form-data; name="a\\"b"'], b"1"),
    ("percent quote", [b'Content-Disposition: form-data; name="a%22b"'], b"1"),
    ("space before =", [b'Content-Disposition: form-data; name ="a"'], b"1"),
    ("folded header", [b'Content-Disposition: form-data;', b' name="a"'], b"1"),
    ("non-utf8 header", [b'Content-Disposition: form-data; name="a"', b"X-Bad: \xff"], b"1"),
    ("quoted-printable stays raw", [b'Content-Disposition: form-data; name="a"', b"Content-Transfer-Encoding: quoted-printable"], b"=41"),
    ("missing disposition", [b"Content-Type: text/plain"], b"x"),
]


def fixed_cases():
    cases = []
    end = b"--BND--\r\n"
    ok = part(b"\r\n", [b'Content-Disposition: form-data; name="ok"'], b"1")
    for name, headers, value in FIXED:
        cases.append((name, "multipart/form-data; boundary=BND", ok + part(b"\r\n", headers, value) + end))
    cases += [
        ("truncated in data", "multipart/form-data; boundary=BND", ok + b'--BND\r\nContent-Disposition: form-data; name="b"\r\n\r\npartial'),
        ("truncated after a part", "multipart/form-data; boundary=BND", ok + part(b"\r\n", [b'Content-Disposition: form-data; name="b"'], b"2")),
        ("truncated in headers", "multipart/form-data; boundary=BND", ok + b"--BND\r\nContent-Disposition: form-da"),
        ("no closing boundary", "multipart/form-data; boundary=BND", ok[:-2]),
        ("preamble and epilogue", "multipart/form-data; boundary=BND", b"junk\r\n" + ok + end + b"trailing"),
        ("LF only", "multipart/form-data; boundary=BND", part(b"\n", [b'Content-Disposition: form-data; name="a"'], b"1") + b"--BND--\n"),
        ("CR only", "multipart/form-data; boundary=BND", part(b"\r", [b'Content-Disposition: form-data; name="a"'], b"1") + b"--BND--\r"),
        ("garbage", "multipart/form-data; boundary=BND", b"hello world"),
        ("no boundary", "multipart/form-data", ok + end),
        ("quoted boundary", 'multipart/form-data; boundary="BND"', ok + end),
        ("boundary with regex characters", "multipart/form-data; boundary=a.b+c", ok.replace(b"BND", b"a.b+c") + b"--a.b+c--"),
        ("non-ascii boundary", "multipart/form-data; boundary*=utf-8''%C3%A9", ok.replace(b"BND", "é".encode()) + end),
        ("boundary inside data", "multipart/form-data; boundary=BND", part(b"\r\n", [b'Content-Disposition: form-data; name="a"'], b"x\r\n--BNDjunk") + end),
        ("trailing space after boundary", "multipart/form-data; boundary=BND", ok.replace(b"--BND\r\n", b"--BND \t\r\n") + end),
        ("upper-case mimetype", "Multipart/Form-Data; boundary=BND", ok + end),
        ("boundary decoding to a quote", "multipart/form-data; boundary*=utf-8''%22", ok.replace(b"BND", b'"') + b'--"--\r\n'),
        ("empty value on the blank line's break", "multipart/form-data; boundary=BND",
         ok + b'--BND\r\nContent-Disposition: form-data; name="e"\r\n\r\n--BND\r\n' + b'Content-Disposition: form-data; name="f"\r\n\r\n2\r\n' + end),
        ("empty value on the blank line's break, LF", "multipart/form-data; boundary=BND",
         b'--BND\nContent-Disposition: form-data; name="e"\n\n--BND--\n'),
    ]
    return cases


DISPOSITIONS = [b'form-data; name="a"', b"form-data; name=a", b'form-data; name="a"; filename=""', b'form-data; name="b"; filename="f"',
                b'form-data; name="a"; junk', b'form-data;name="b"', b'form-data; name="a"; name="c"', b'form-data; NAME="c"',
                b"form-data; name*=utf-8''%C3%A9", b'form-data; name="d\\"e"', b'form-data; name="unterminated', b"", b"form-data",
                b'form-data; name=""', b"form-data; name*0=a; name*1=b", b'attachment; name="a"']
EXTRA = [b"Content-Type: text/plain; charset=iso-8859-1", b"Content-Type: text/plain; charset=us-ascii", b"Content-Type: text/plain;charset=UTF-8",
         b"Content-Type: text/plain; charset=koi8-r", b"X-Folded: a\r\n b", b"Content-Transfer-Encoding: quoted-printable", b"junk", b"X-Bad: \xff",
         b"content-disposition: form-data; name=\"dup\""]
VALUES = [b"1", b"", b"\xe9", b"\xff\xfe", b"a=3D", b"x\r\ny", b"--BNDnot", b"\r\n--BNDjunk", b"\xe2\x82", b"\xed\xa0\x80", b"\r", b"\n"]
LINE_BREAKS = [b"\r\n", b"\n", b"\r"]


def random_cases(rng, count):
    cases = []
    for index in range(count):
        lb = rng.choice(LINE_BREAKS) if rng.random() < 0.3 else b"\r\n"
        body = rng.choice([b"", b"junk" + lb, lb])
        for _ in range(rng.randint(0, 4)):
            headers = []
            if rng.random() < 0.9:
                headers.append(b"Content-Disposition: " + rng.choice(DISPOSITIONS))
            for _ in range(rng.randint(0, 2)):
                headers.insert(rng.randint(0, len(headers)), rng.choice(EXTRA))
            value = b"".join(rng.choice(VALUES) for _ in range(rng.randint(0, 3)))
            if rng.random() < 0.05:
                value += bytes(rng.randrange(256) for _ in range(rng.randint(1, 8)))
            body += b"--BND" + rng.choice([b"", b" ", b"\t"]) * (rng.random() < 0.1) + lb + lb.join(headers) + lb + lb + value + lb
        body += rng.choice([b"--BND--" + lb, b"--BND--", b"--BND--" + lb + b"epilogue", b""])
        if rng.random() < 0.2 and body:
            body = body[: rng.randrange(len(body))]
        cases.append((f"random {index}", "multipart/form-data; boundary=BND", body))
    return cases


OPTION_HEADERS = ['form-data; name="a"; filename=""; junk', "form-data;name=a", 'form-data; name="a"; name="b"',
                  'form-data; name="unterminated', " ; name=a", "form-data; NAME=a", "form-data; name*0=a; name*1=b", "x; a=1;; b=2",
                  'x;a="q\\\\"', 'x; a="b\\\\\\"c"', 'x; a="%22"', "x; a*=iso-8859-1''%E9", "x; a*=koi8-r''%E9", "x; a*=''%41",
                  "x; a*0*=utf-8''%C3; a*1*=%A9", "x; a*=utf-8'en'%FF", "x; =1", "x; a=", "x; a= 1", "x;  a=1 ; b=2  ", "", "x",
                  "\x1cmultipart/form-data; boundary=a", "x; a=é", 'x; a="é"', "x; a*=utf-8''é%41",
                  # Quotes and backslashes from percent-decoding: the three replaces run in order.
                  "x; a*=utf-8''%22%5C%5C%22%22", "x; a*=utf-8''%22%5C%2522%22", "x; a*=utf-8''%22%5C%5C%5C%22%22",
                  # An empty charset continues the previous parameter's.
                  "x; a*=utf-8''%41; b*=''%C3%A9",
                  # A value that decodes to one quote is both ends of a quoted string.
                  "x; a*=utf-8''%22", 'x; a=""', "x; a*=utf-8''%22%22"]
OPTION_PARTS = ["name", "NAME", "a*", "a*0", "a*1", "a*0*", "b", "=", " ", ";", '"', '"x"', '"x\\"y"', "x", "%22", "%41", "''", "utf-8''",
                "iso-8859-1''", "é", "\\", "a b", "\t"]


def random_options(rng, count):
    out = []
    for _ in range(count):
        out.append("form-data" + "".join(rng.choice(["; ", ";", " ; "]) + "".join(rng.choice(OPTION_PARTS) for _ in range(rng.randint(1, 4)))
                                         for _ in range(rng.randint(1, 4))))
    return out


UNQUOTE = [("%41%42", "utf-8"), ("%E9", "iso-8859-1"), ("%E9", "ascii"), ("%E9", "utf-8"), ("%C3%A9", "utf-8"), ("é%41", "utf-8"),
           ("%FF%FE%e2%82A", "utf-8"), ("%4", "utf-8"), ("%zz%41", "utf-8"), ("a%", "utf-8"), ("%e2é%82", "utf-8"), ("", "utf-8")]


def main():
    rng = random.Random(SEED)
    forms = [{"name": name, "content_type": ct, "body_b64": base64.b64encode(body).decode(), "want": parse_form(ct, body)}
             for name, ct, body in fixed_cases() + random_cases(rng, 400)]
    options = [{"header": h, "want": list(parse_options_header(h))} for h in OPTION_HEADERS + random_options(rng, 300)]
    unquotes = [{"text": t, "encoding": e, "want": unquote(t, encoding=e)} for t, e in UNQUOTE]
    json.dump({"description": __doc__.split("\n\n")[0], "python": sys.version.split()[0], "quart": version("quart"),
               "werkzeug": version("werkzeug"), "seed": SEED, "forms": forms, "options": options, "unquote": unquotes},
              sys.stdout, ensure_ascii=True, indent=1)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
