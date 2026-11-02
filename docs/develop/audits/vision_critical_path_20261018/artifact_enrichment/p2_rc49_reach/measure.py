"""RC-49 reach: per EPUB, where images are lost on the vendored naive path (offline, read-only).

Frozen pre-fix artifact: it reads the parser before RC-49 (`_IMG_REF_RE`, the old `parse_with_images`) and
does not run against the fixed tree; post_fix.py measures the fix.

Counts per document (dataset config: chunk_token_num 512, delimiter "\\n", no child delimiter):
  refs        <img>/<image> references in spine items (the parser's regex)
  zero_sec    refs in items whose HTML yields no section (epub_parser `if not item_sections: continue`)
  over_cap    refs past the 128-per-item cap
  load_none   refs whose image fails to load, by reason (not_found / oversize / unreadable / other)
  stack_drop  refs dropped by the 8-per-slot stack cap (remainder)
  attached    images in section_images (sum of _stack_count)
  naive_empty images on an empty section (naive.py EPUB branch `if not section: continue`)
  merge_lost  images on a section whose text splits into no paragraph (naive_merge_with_images default path)
  tok_lost    merged chunks with an image whose text is blank (tokenize_chunks_with_images)
  encode_fail chunk images whose JPEG save raises in image2id (image2id then fails the document)
  modes/max_h chunk image modes and tallest chunk image (px)
  objects     chunk images reaching storage; max_jpeg / sum_jpeg = their JPEG bytes, encoded exactly as image2id
"""
import io
import json
import logging
import re
import sys
import zipfile

sys.path.insert(0, "/sidecar")
import lab_imports  # noqa: E402

lab_imports.activate("/lab-assets")
from deepdoc.parser import EpubParser  # noqa: E402
from deepdoc.parser import epub_parser as ep  # noqa: E402
from rag.nlp import compile_delimiter_pattern, naive_merge_with_images, normalize_text_newlines, parse_delimiter_field  # noqa: E402


class Reasons(logging.Handler):
    def __init__(self):
        super().__init__()
        self.counts = {}

    def emit(self, record):
        msg = record.getMessage()
        key = ("not_found" if "not found" in msg else "oversize" if "exceeds" in msg and "bytes" in msg
               else "unreadable" if "unreadable" in msg else "item_cap" if "images; remaining" in msg
               else "stack_cap" if "slot already" in msg else "other")
        self.counts[key] = self.counts.get(key, 0) + 1


def measure(path):
    data = open(path, "rb").read()
    zf = zipfile.ZipFile(io.BytesIO(data))
    parser = EpubParser()
    html_parser = ep.RAGFlowHtmlParser()
    refs = zero_sec = over_cap = 0
    for item in parser._get_spine_items(zf):
        try:
            raw = zf.read(item)
        except KeyError:
            continue
        if not raw:
            continue
        n = len(list(ep._IMG_REF_RE.finditer(raw.decode("utf-8", errors="replace"))))
        refs += n
        if not html_parser(item, binary=raw, chunk_token_num=512):
            zero_sec += n
        else:
            over_cap += max(0, n - ep._MAX_IMAGES_PER_ITEM)
    zf.close()

    handler = Reasons()
    ep.logger.addHandler(handler)
    ep.logger.setLevel(logging.WARNING)
    sections, images = parser.parse_with_images(path, data, 512)
    ep.logger.removeHandler(handler)
    attached = sum(getattr(i, "_stack_count", 1) for i in images if i is not None)
    load_none = handler.counts.get("not_found", 0) + handler.counts.get("oversize", 0) + handler.counts.get("unreadable", 0)

    naive_empty = sum(getattr(i, "_stack_count", 1) for s, i in zip(sections, images) if i is not None and not s)
    texts = [(s, "") for s, i in zip(sections, images) if s]
    imgs = [i for s, i in zip(sections, images) if s]
    dels = compile_delimiter_pattern(parse_delimiter_field("\n"))
    merge_lost = 0
    for (text, _), image in zip(texts, imgs):
        if image is None:
            continue
        parts = [p for p in re.split(r"(%s)" % dels, normalize_text_newlines(text), flags=re.DOTALL) if p and not re.fullmatch(dels, p)]
        if not parts:
            merge_lost += getattr(image, "_stack_count", 1)
    objects = tok_lost = max_jpeg = sum_jpeg = encode_fail = max_h = 0
    modes = {}
    if any(i is not None for i in imgs):
        chunks, cimgs = naive_merge_with_images(texts, imgs, 512, "\n", 0)
        for ck, im in zip(chunks, cimgs):
            if im is None:
                continue
            if not ck.strip():
                tok_lost += 1
                continue
            modes[im.mode] = modes.get(im.mode, 0) + 1
            max_h = max(max_h, im.size[1])
            enc = im.convert("RGB") if im.mode in ("RGBA", "P") else im  # exactly image2id's conversion
            buf = io.BytesIO()
            try:
                enc.save(buf, format="JPEG")
            except (OSError, ValueError):
                encode_fail += 1
                continue
            size = len(buf.getvalue())
            objects += 1
            sum_jpeg += size
            max_jpeg = max(max_jpeg, size)
    stack_drop = refs - zero_sec - over_cap - load_none - attached
    return dict(refs=refs, zero_sec=zero_sec, over_cap=over_cap, load_none=load_none, reasons=handler.counts,
                stack_drop=stack_drop, attached=attached, naive_empty=naive_empty, merge_lost=merge_lost,
                tok_lost=tok_lost, encode_fail=encode_fail, modes=modes, max_h=max_h, objects=objects, max_jpeg=max_jpeg, sum_jpeg=sum_jpeg)


for p in sys.argv[1:]:
    try:
        print(json.dumps({"doc": p.rsplit("/", 1)[-1][:-5], **measure(p)}), flush=True)
    except Exception as exc:  # report per document, keep going
        print(json.dumps({"doc": p.rsplit("/", 1)[-1][:-5], "error": repr(exc)[:300]}), flush=True)
