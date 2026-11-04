"""RC-49 reach after the fix: the patched naive EPUB branch on each book (offline, read-only).

`post_fix.py --driver BOOK...` measures each book in its own child process (peak RSS is per process). Dataset config as in
measure.py: chunk_token_num 512, delimiter "\\n", no child delimiter, image_context_size 0. P2b: the derived
`epub_vision_indexes` key the chunk-time merge attaches is set per book from its dataset (docs.tsv beside this script):
on for TCM (effective vision_adaptive_scope true), off for Psychology (unset), the production-effective values.

Per book:
  found / stored / not_stored  image tags seen, image chunks emitted, drops by reason (parse report)
  text_before / text_after     text chunks of the image-free section path (naive_merge over the parser's sections)
                               and of the patched branch (runs split at images)
  chunks                       all chunks of the patched branch
  objects / sum_jpeg / max_jpeg image chunks encoded by image2id (stub storage), their JPEG bytes
  encode_fail                  image chunks image2id refuses (fail-closed RuntimeError)
  captions                     alt / title / figcaption / preceding (nearest text, also following) / empty
  longest_empty_run            longest run of consecutive image chunks with empty text
  in_table / inline            images inside a table; images whose block has text besides the image
  decoded_mib                  sum of w*h*bands of the stored images (decoded pixels held until upload)
  rss_base_mib / rss_peak_mib  max RSS after imports and after parse + encode
  message                      the parse callback message about images
  vision_indexes               the epub_vision_indexes key the book was chunked with
"""
import asyncio
import json
import os
import resource
import subprocess
import sys

if sys.argv[1] == "--driver":
    for path in sys.argv[2:]:
        out = subprocess.run([sys.executable, "-B", __file__, path], capture_output=True, text=True)
        line = out.stdout.strip().splitlines()[-1:] or [json.dumps({"doc": path, "error": out.stderr[-300:]})]
        print(line[0], flush=True)
    sys.exit(0)

sys.path.insert(0, "/sidecar")
import lab_imports  # noqa: E402

lab_imports.activate("/lab-assets")
from deepdoc.parser import EpubParser  # noqa: E402
from deepdoc.parser.html_parser import BLOCK_TAGS  # noqa: E402
from rag.app import naive  # noqa: E402
from rag.nlp import naive_merge  # noqa: E402
from rag.utils import base64_image  # noqa: E402

MIB = 1024 * 1024
CONFIG = {"chunk_token_num": 512, "delimiter": "\n"}
# Datasets whose EPUBs vision indexes (prod fact 2 amendment, p2b_facts.md): TCM; Psychology is off.
VISION_DATASETS = {"415b04a62bad11f1b4cf95d41b044d0b"}
DATASET = dict(line.split("\t")[:2] for line in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs.tsv")).read().splitlines() if line)


def rss_mib():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def measure(path):
    data = open(path, "rb").read()
    rss_base = rss_mib()
    sources, in_table, inline = [], [0], [0]
    original = EpubParser._caption

    def recording_caption(tag, src):
        caption = original(tag, src)
        alt = " ".join(str(tag.get("alt") or "").split())
        title = " ".join(str(tag.get("title") or "").split())
        sources.append("" if not caption else "alt" if caption == alt else "title" if caption == title else "figcaption")
        in_table[0] += tag.find_parent("table") is not None
        block = next((p for p in tag.parents if p.name in BLOCK_TAGS or p.name == "body"), None)
        inline[0] += block is not None and bool(block.get_text().strip())
        return caption

    reports = []
    parse = EpubParser.parse_with_images

    def recording_parse(self, *args, **kwargs):
        entries, report = parse(self, *args, **kwargs)
        reports.append(report)
        return entries, report

    EpubParser._caption = staticmethod(recording_caption)
    EpubParser.parse_with_images = recording_parse
    messages = []
    vision_indexes = DATASET[path.rsplit("/", 1)[-1][:-5]] in VISION_DATASETS
    res = naive.chunk(path.rsplit("/", 1)[-1], binary=data, callback=lambda prog=None, msg="": messages.append(msg),
                      lang="English", parser_config=dict(CONFIG, epub_vision_indexes=vision_indexes))
    EpubParser._caption = staticmethod(original)
    EpubParser.parse_with_images = parse
    report = reports[-1]

    res.sort(key=lambda d: d["page_num_int"][0])
    images = [d for d in res if d.get("doc_type_kwd") == "image"]
    captions = {"alt": 0, "title": 0, "figcaption": 0, "preceding": 0, "empty": 0}
    run = longest = 0
    for d, source in zip(images, sources):
        text = d["content_with_weight"]
        key = source or ("preceding" if text.strip() else "empty")
        captions[key] += 1
        run = run + 1 if key == "empty" else 0
        longest = max(longest, run)
    decoded = sum(d["image"].width * d["image"].height * len(d["image"].getbands()) for d in images)

    sizes, encode_fail = [], 0
    base64_image.thread_pool_exec = lambda func, *a, **k: asyncio.sleep(0, func(*a, **k))

    def put(*, bucket, fnm, binary):
        sizes.append(len(binary))
        return True

    for i, d in enumerate(images):
        try:
            asyncio.run(base64_image.image2id(d, put, f"c{i}", "kb"))
        except RuntimeError:
            encode_fail += 1
    sections = [(s, "") for s in EpubParser()(path, data, 512) if s]
    text_before = sum(1 for ck in naive_merge(sections, 512, "\n", 0) if ck.strip())
    return dict(found=report["images"], stored=len(images), not_stored=report["not_stored"],
                text_before=text_before, text_after=len(res) - len(images), chunks=len(res),
                objects=len(sizes), sum_jpeg_mib=round(sum(sizes) / MIB, 2), max_jpeg_mib=round(max(sizes or [0]) / MIB, 3),
                encode_fail=encode_fail, captions=captions, captions_aligned=len(sources) == len(images),
                longest_empty_run=longest, in_table=in_table[0], inline=inline[0],
                decoded_mib=round(decoded / MIB, 1), rss_base_mib=rss_base, rss_peak_mib=rss_mib(),
                message=next((m for m in messages if "images" in m), ""), vision_indexes=vision_indexes)


path = sys.argv[1]
print(json.dumps({"doc": path.rsplit("/", 1)[-1][:-5], **measure(path)}), flush=True)
