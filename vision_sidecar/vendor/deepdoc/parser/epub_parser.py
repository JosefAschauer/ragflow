#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

import logging
import posixpath
import re
import warnings
import zipfile
from io import BytesIO
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree

from PIL import Image

from .html_parser import RAGFlowHtmlParser

# OPF XML namespaces
_OPF_NS = "http://www.idpf.org/2007/opf"
_CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"

# Media types that contain readable XHTML content
_XHTML_MEDIA_TYPES = {"application/xhtml+xml", "text/html", "text/xml"}

# <img src=…> and SVG <image (xlink:)href=…> references, kept in document order
# so extracted images stay aligned with their surrounding text.
_IMG_REF_RE = re.compile(
    r"<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"'][^>]*/?>"
    r"|<image\b[^>]*?\b(?:xlink:)?href\s*=\s*[\"']([^\"']+)[\"'][^>]*/?>",
    re.IGNORECASE | re.DOTALL,
)

logger = logging.getLogger(__name__)

# Resource-safety bounds for embedded-image extraction (2026-07-06, external-
# review find): hostile or degenerate EPUBs must not create memory spikes.
# These are safety ceilings against adversarial input, not quality dials —
# PIL's default decompression-bomb guard additionally rejects oversized
# pixel counts at Image.open.
_MAX_IMAGES_PER_ITEM = 128
_MAX_STACK_PER_SLOT = 8
_MAX_IMAGE_BYTES = 32 * 1024 * 1024


class RAGFlowEpubParser:
    """Parse EPUB files by extracting XHTML content in spine (reading) order
    and delegating to RAGFlowHtmlParser for chunking."""

    def __call__(self, fnm, binary=None, chunk_token_num=512):
        if binary is not None:
            if not binary:
                logger.warning(
                    "RAGFlowEpubParser received an empty EPUB binary payload for %r",
                    fnm,
                )
                raise ValueError("Empty EPUB binary payload")
            zf = zipfile.ZipFile(BytesIO(binary))
        else:
            zf = zipfile.ZipFile(fnm)

        try:
            content_items = self._get_spine_items(zf)
            all_sections = []
            html_parser = RAGFlowHtmlParser()

            for item_path in content_items:
                try:
                    html_bytes = zf.read(item_path)
                except KeyError:
                    continue
                if not html_bytes:
                    logger.debug("Skipping empty EPUB content item: %s", item_path)
                    continue
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", category=UserWarning)
                    sections = html_parser(item_path, binary=html_bytes, chunk_token_num=chunk_token_num)
                all_sections.extend(sections)

            return all_sections
        finally:
            zf.close()

    def parse_with_images(self, fnm, binary=None, chunk_token_num=512):
        """Sections plus aligned embedded images (never discarded).

        2026-07-05 (user directive): EPUB parsing must not drop embedded
        images. Each spine item is parsed ONCE exactly as the legacy path
        does (identical sections); images are then associated by text order —
        an image attaches to the section containing the text that immediately
        precedes it in the document (leading images attach to the item's
        first section). Returns ``(sections, section_images)`` shaped for
        ``naive_merge_with_images``; multiple images in one slot are stacked.
        A single unreadable image is skipped with a warning — one bad image
        must not fail a whole book's parse.
        """
        import html as _html

        if binary is not None:
            if not binary:
                raise ValueError("Empty EPUB binary payload")
            zf = zipfile.ZipFile(BytesIO(binary))
        else:
            zf = zipfile.ZipFile(fnm)

        def _plain(text: str) -> str:
            text = re.sub(r"<[^>]+>", " ", text or "")
            return re.sub(r"\s+", " ", _html.unescape(text)).strip().lower()

        try:
            content_items = self._get_spine_items(zf)
            html_parser = RAGFlowHtmlParser()
            sections: list[str] = []
            section_images: list = []

            for item_path in content_items:
                try:
                    html_bytes = zf.read(item_path)
                except KeyError:
                    continue
                if not html_bytes:
                    continue
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", category=UserWarning)
                    item_sections = html_parser(
                        item_path, binary=html_bytes, chunk_token_num=chunk_token_num
                    )
                base = len(sections)
                for section in item_sections:
                    sections.append(section)
                    section_images.append(None)
                if not item_sections:
                    continue

                html_text = html_bytes.decode("utf-8", errors="replace")
                normalized_sections = [_plain(s) for s in item_sections]
                item_image_count = 0
                for match in _IMG_REF_RE.finditer(html_text):
                    if item_image_count >= _MAX_IMAGES_PER_ITEM:
                        logger.warning("EPUB item %s exceeds %d images; remaining skipped (safety bound)", item_path, _MAX_IMAGES_PER_ITEM)
                        break
                    image = self._load_archive_image(zf, item_path, match.group(1) or match.group(2) or "")
                    if image is None:
                        continue
                    item_image_count += 1
                    tail = _plain(html_text[: match.start()])[-60:]
                    target = base  # leading image → first section of the item
                    if tail:
                        for offset in range(len(normalized_sections) - 1, -1, -1):
                            if tail in normalized_sections[offset] or normalized_sections[offset] and normalized_sections[offset][-40:] in tail:
                                target = base + offset
                                break
                    existing = section_images[target]
                    if existing is not None and getattr(existing, "_stack_count", 1) >= _MAX_STACK_PER_SLOT:
                        logger.warning("EPUB slot already stacks %d images; extra image skipped (safety bound)", _MAX_STACK_PER_SLOT)
                        continue
                    stacked = self._stack_images(existing, image) if existing else image
                    try:
                        stacked._stack_count = (getattr(existing, "_stack_count", 1) if existing else 0) + 1
                    except Exception:
                        pass
                    section_images[target] = stacked
            return sections, section_images
        finally:
            zf.close()

    @staticmethod
    def _stack_images(top, bottom):
        """Vertically stack two PIL images (multiple images in one text gap)."""
        if top is None:
            return bottom
        if bottom is None:
            return top
        width = max(top.width, bottom.width)
        canvas = Image.new("RGB", (width, top.height + bottom.height), (255, 255, 255))
        canvas.paste(top.convert("RGB") if top.mode != "RGB" else top, (0, 0))
        canvas.paste(bottom.convert("RGB") if bottom.mode != "RGB" else bottom, (0, top.height))
        return canvas

    @staticmethod
    def _load_archive_image(zf, item_path, src):
        src = unquote(urlparse(str(src or "")).path)
        if not src:
            return None
        item_dir = item_path.rsplit("/", 1)[0] + "/" if "/" in item_path else ""
        candidates = [posixpath.normpath(posixpath.join(item_dir, src)), posixpath.normpath(src.lstrip("/"))]
        names = None
        for candidate in candidates:
            try:
                data = zf.read(candidate)
                break
            except KeyError:
                data = None
        if data is None:
            if names is None:
                names = zf.namelist()
            base = posixpath.basename(src)
            match = next((n for n in names if posixpath.basename(n) == base), None)
            if match is None:
                logger.warning("EPUB image reference not found in archive: %r (from %s)", src, item_path)
                return None
            try:
                data = zf.read(match)
            except KeyError:
                return None
        if len(data) > _MAX_IMAGE_BYTES:
            logger.warning("EPUB image %r exceeds %d bytes; skipped (safety bound)", src, _MAX_IMAGE_BYTES)
            return None
        try:
            image = Image.open(BytesIO(data))
            image.load()
            return image
        except Exception as exc:
            logger.warning("EPUB image %r unreadable, skipping: %s", src, exc)
            return None

    @staticmethod
    def _get_spine_items(zf):
        """Return content file paths in spine (reading) order."""
        # 1. Find the OPF file path from META-INF/container.xml
        try:
            container_xml = zf.read("META-INF/container.xml")
        except KeyError:
            return RAGFlowEpubParser._fallback_xhtml_order(zf)

        try:
            container_root = ElementTree.fromstring(container_xml)
        except ElementTree.ParseError:
            logger.warning("Failed to parse META-INF/container.xml; falling back to XHTML order.")
            return RAGFlowEpubParser._fallback_xhtml_order(zf)

        rootfile_el = container_root.find(f".//{{{_CONTAINER_NS}}}rootfile")
        if rootfile_el is None:
            return RAGFlowEpubParser._fallback_xhtml_order(zf)

        opf_path = rootfile_el.get("full-path", "")
        if not opf_path:
            return RAGFlowEpubParser._fallback_xhtml_order(zf)

        # Base directory of the OPF file (content paths are relative to it)
        opf_dir = opf_path.rsplit("/", 1)[0] + "/" if "/" in opf_path else ""

        # 2. Parse the OPF file
        try:
            opf_xml = zf.read(opf_path)
        except KeyError:
            return RAGFlowEpubParser._fallback_xhtml_order(zf)

        try:
            opf_root = ElementTree.fromstring(opf_xml)
        except ElementTree.ParseError:
            logger.warning("Failed to parse OPF file '%s'; falling back to XHTML order.", opf_path)
            return RAGFlowEpubParser._fallback_xhtml_order(zf)

        # 3. Build id->href+mediatype map from <manifest>
        manifest = {}
        for item in opf_root.findall(f".//{{{_OPF_NS}}}item"):
            item_id = item.get("id", "")
            href = item.get("href", "")
            media_type = item.get("media-type", "")
            if item_id and href:
                manifest[item_id] = (href, media_type)

        # 4. Walk <spine> to get reading order
        spine_items = []
        for itemref in opf_root.findall(f".//{{{_OPF_NS}}}itemref"):
            idref = itemref.get("idref", "")
            if idref not in manifest:
                continue
            href, media_type = manifest[idref]
            if media_type not in _XHTML_MEDIA_TYPES:
                continue
            spine_items.append(opf_dir + href)

        return spine_items if spine_items else RAGFlowEpubParser._fallback_xhtml_order(zf)

    @staticmethod
    def _fallback_xhtml_order(zf):
        """Fallback: return all .xhtml/.html files sorted alphabetically."""
        return sorted(n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")) and not n.startswith("META-INF/"))
