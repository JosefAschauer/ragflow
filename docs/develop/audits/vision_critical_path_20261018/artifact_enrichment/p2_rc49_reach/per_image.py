"""RC-49 fix shape: every image reference loaded and encoded once, exactly as image2id would (only RGBA/P -> RGB).

Frozen pre-fix artifact: it reads the parser before RC-49 (`_IMG_REF_RE`, the old `parse_with_images`) and
does not run against the fixed tree; post_fix.py measures the fix.

Per book: refs, loaded, encode_fail (JPEG save raises), distinct (by encoded sha256), sum bytes of distinct objects,
sum bytes of all (no dedup), max single object, max side (px).
"""
import hashlib
import io
import json
import sys
import zipfile

sys.path.insert(0, "/sidecar")
import lab_imports  # noqa: E402

lab_imports.activate("/lab-assets")
from deepdoc.parser import EpubParser  # noqa: E402
from deepdoc.parser import epub_parser as ep  # noqa: E402

for path in sys.argv[1:]:
    data = open(path, "rb").read()
    zf = zipfile.ZipFile(io.BytesIO(data))
    refs = loaded = encode_fail = all_bytes = max_obj = max_side = 0
    distinct = {}
    for item in EpubParser._get_spine_items(zf):
        try:
            raw = zf.read(item)
        except KeyError:
            continue
        for m in ep._IMG_REF_RE.finditer(raw.decode("utf-8", errors="replace")):
            refs += 1
            img = EpubParser._load_archive_image(zf, item, m.group(1) or m.group(2) or "")
            if img is None:
                continue
            loaded += 1
            max_side = max(max_side, *img.size)
            enc = img.convert("RGB") if img.mode in ("RGBA", "P") else img
            buf = io.BytesIO()
            try:
                enc.save(buf, format="JPEG")
            except (OSError, ValueError):
                encode_fail += 1
                continue
            b = buf.getvalue()
            all_bytes += len(b)
            max_obj = max(max_obj, len(b))
            distinct[hashlib.sha256(b).hexdigest()] = len(b)
    zf.close()
    print(json.dumps(dict(doc=path.rsplit("/", 1)[-1][:-5], refs=refs, loaded=loaded, encode_fail=encode_fail,
                          distinct=len(distinct), sum_distinct=sum(distinct.values()), sum_all=all_bytes,
                          max_obj=max_obj, max_side=max_side)), flush=True)
