# Docling OCR language detection: lab vs production (2026-10-06)
Read-only in production (`ragflow_test`; operator, 2026-10-06: read-only access to production is always permitted): inputs in memfds, nothing written to the container. Input: O1 (first 12 pages rendered at 72 dpi) and an image-only PDF of those renders.
```
ocr_language.py sha256 prod 66d7036b… = vendor 66d7036b…
python distributions (name==version): prod 585, lab 585, diff empty
tesseract 5.3.4 both; tessdata (21 entries, 20 languages and osd): ara bul chi_sim chi_tra deu ell eng fra hin ind ita jpn kor nld osd por rus spa tur ukr vie (both)
== lab (isolated sidecar, after isolate())
src.pdf {"language": "en", "tesseract_languages": ["eng"], "source": "native_text", "confidence": 1.0, "script": "Latin", "force_full_page_ocr": false, "do_ocr": true, "sampled_pages": [1, 7, 12]}
scan.pdf {"language": "en", "tesseract_languages": ["eng"], "source": "image_script", "confidence": 1.0, "script": "Latin", "force_full_page_ocr": true, "do_ocr": true, "sampled_pages": [1, 7, 12]}
executed [{'program': '/sbin/ldconfig', 'count': 1}, {'program': '/usr/bin/tesseract', 'count': 9}, {'program': 'uname', 'count': 1}]
== production
src.pdf {"language": "en", "tesseract_languages": ["eng"], "source": "native_text", "confidence": 1.0, "script": "Latin", "force_full_page_ocr": false, "do_ocr": true, "sampled_pages": [1, 7, 12]}
scan.pdf {"language": "en", "tesseract_languages": ["eng"], "source": "image_script", "confidence": 1.0, "script": "Latin", "force_full_page_ocr": true, "do_ocr": true, "sampled_pages": [1, 7, 12]}
```
Only Latin-script input was probed; other scripts and the py3langid candidate sets for them are not exercised here.

Production probe (`docker exec -i ragflow_test /ragflow-src/.venv/bin/python -B -c "$(cat prodprobe.py)" < o1.pdf`):
```python
import ctypes, io, json, os, sys
sys.path.insert(0, "/ragflow-src")
import pdfplumber, pypdfium2
from deepdoc.parser.ocr_language import resolve_ocr_language
# Read-only probe: inputs live in memfds; pypdfium2 resolves the fd link to "/memfd:<name> (deleted)",
# so hand it the bytes for that fd path. Nothing is written to the container's filesystem.
DATA = {}
_init = pypdfium2.PdfDocument.__init__
def _memfd_init(self, input, *a, **k):
    if isinstance(input, (str, os.PathLike)) and os.fspath(input) in DATA:
        input = DATA[os.fspath(input)]
    _init(self, input, *a, **k)
pypdfium2.PdfDocument.__init__ = _memfd_init
def memfile(name, data):
    fd = ctypes.CDLL(None, use_errno=True).memfd_create(name.encode(), 0); assert fd >= 0
    os.write(fd, data); os.lseek(fd, 0, 0); path = f"/proc/self/fd/{fd}"; DATA[path] = data; return path
src = memfile("probesrc", sys.stdin.buffer.read())
with pdfplumber.open(src) as pdf:
    imgs = [p.to_image(resolution=72).original.convert("RGB") for p in pdf.pages[:12]]
buf = io.BytesIO(); imgs[0].save(buf, format="PDF", save_all=True, append_images=imgs[1:])
for name, path in (("src.pdf", src), ("scan.pdf", memfile("probescan", buf.getvalue()))):
    r = resolve_ocr_language(pdf_path=path, page_images=imgs, config={"mode": "auto"}, language_hint=None, from_page=0, to_page=12)
    print(name, json.dumps(r.to_dict(), default=str))
```

Lab probe (`docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --tmpfs /tmp … python -B /probe/probe.py`):
```python
import sys, json
sys.path.insert(0, "/sidecar")
import canonical_bootstrap as b, shutil
shutil.copy("/probe/src.pdf", "/tmp/src.pdf")
b.isolate()
sys.path.insert(0, "/sidecar/vendor")
import pdfplumber
from deepdoc.parser.ocr_language import resolve_ocr_language
with pdfplumber.open("/tmp/src.pdf") as pdf:
    imgs = [p.to_image(resolution=72).original.convert("RGB") for p in pdf.pages[:12]]
imgs[0].save("/tmp/scan.pdf", save_all=True, append_images=imgs[1:])
for name in ("src.pdf", "scan.pdf"):
    for cfg in ({"mode": "auto"}, {"mode": "auto", "scan_policy": "auto"}):
        try:
            r = resolve_ocr_language(pdf_path="/tmp/" + name, page_images=imgs, config=cfg, language_hint=None, from_page=0, to_page=12)
            print(name, json.dumps(r.to_dict(), default=str))
        except Exception as e:
            print(name, type(e).__name__, str(e)[:200])
        break
print("executed", b.executed())
```
