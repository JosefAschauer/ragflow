"""Offline: the vendored EpubParser + naive_merge_with_images on the acceptance EPUB (chunk_token_num 128)."""
import sys

sys.path.insert(0, "/sidecar")
import lab_imports  # noqa: E402
lab_imports.activate("/lab-assets")
from deepdoc.parser import EpubParser  # noqa: E402
from rag.nlp import naive_merge_with_images  # noqa: E402

data = open(sys.argv[1], "rb").read()
sections, images = EpubParser().parse_with_images("acc.epub", data, 128)
print([len(s) for s in sections]); print("sections", len(sections), "images", sum(1 for i in images if i is not None))
pairs = [(s, "") for s, i in zip(sections, images) if s]
imgs = [i for s, i in zip(sections, images) if s]
chunks, cimgs = naive_merge_with_images(pairs, imgs, 128, "\n!?。；！？")
for c, i in zip(chunks, cimgs):
    print("chunk image=%s %s" % (None if i is None else i.size, c[:90].replace("\n", " ")))
