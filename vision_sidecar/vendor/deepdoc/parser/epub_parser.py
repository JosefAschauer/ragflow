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
import secrets
import warnings
import zipfile
from collections import Counter
from io import BytesIO
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree

from bs4 import BeautifulSoup
from PIL import Image

from rag.nlp import decode_text

from .html_parser import RAGFlowHtmlParser

# OPF XML namespaces
_OPF_NS = "http://www.idpf.org/2007/opf"
_CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"

# Media types that contain readable XHTML content
_XHTML_MEDIA_TYPES = {"application/xhtml+xml", "text/html", "text/xml"}

# Image markers: private-use delimiters around a per-parse nonce and the image's ordinal.
_MARK_OPEN = "\ue000"
_MARK_CLOSE = "\ue001"

logger = logging.getLogger(__name__)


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
        """One reading-order stream of text sections and embedded images.

        Every ``<img>`` and SVG ``<image>`` of a spine item is replaced by a
        paragraph holding a unique marker (inside a table: placed just before
        the table, which stays intact), the item is parsed by
        RAGFlowHtmlParser as usual, and the sections are split at the markers.
        Returns ``(entries, report)``: entries are ``("text", section)`` or
        ``("image", image, caption)`` in reading order; ``report`` holds the
        number of images found, the not-stored count per reason and the
        message "N of M images not stored: <reason> xK, ..." (empty when all
        were stored). An item without image tags is parsed exactly as
        ``__call__`` parses it.
        """
        if binary is not None:
            if not binary:
                raise ValueError("Empty EPUB binary payload")
            zf = zipfile.ZipFile(BytesIO(binary))
        else:
            zf = zipfile.ZipFile(fnm)

        nonce = secrets.token_hex(8)
        marker_re = re.compile(re.escape(_MARK_OPEN + nonce) + r"(\d+)" + re.escape(_MARK_CLOSE))
        found = 0
        not_stored = Counter()
        try:
            html_parser = RAGFlowHtmlParser()
            entries = []
            for item_path in self._get_spine_items(zf):
                try:
                    html_bytes = zf.read(item_path)
                except KeyError:
                    continue
                if not html_bytes:
                    continue
                txt, _ = decode_text(html_bytes, document_type="HTML document")
                soup = BeautifulSoup(txt, "html.parser")
                tags = soup.find_all(["img", "image"])
                images = {}
                if tags:
                    found += len(tags)
                    # Captions are read before any marker goes in: a figcaption may hold images too.
                    planned = []
                    for tag in tags:
                        if soup.body is not None and not any(parent is soup.body for parent in tag.parents):
                            not_stored["outside body"] += 1
                            continue
                        src = tag.get("src") if tag.name == "img" else (tag.get("xlink:href") or tag.get("href"))
                        planned.append((tag, src, self._caption(tag, src)))
                    for tag, src, caption in planned:
                        image, reason = self._load_archive_image(zf, item_path, src)
                        if image is None:
                            not_stored[reason] += 1
                            continue
                        ordinal = len(images)
                        images[ordinal] = (image, caption)
                        marker = soup.new_tag("p")
                        marker.string = f" {_MARK_OPEN}{nonce}{ordinal}{_MARK_CLOSE} "
                        tables = tag.find_parents("table")
                        if tables:
                            tables[-1].insert_before(marker)
                        else:
                            tag.replace_with(marker)
                    if images:
                        txt = str(soup)
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", category=UserWarning)
                    sections = html_parser.parser_txt(txt, chunk_token_num)
                if not images:
                    entries.extend(("text", section) for section in sections if section)
                    continue
                placed = set()
                for section in sections:
                    for i, part in enumerate(marker_re.split(section)):
                        if i % 2:
                            placed.add(int(part))
                            entries.append(("image", *images[int(part)]))
                        elif part.strip():
                            entries.append(("text", part.strip()))
                lost = len(images) - len(placed)
                if lost:
                    not_stored["marker lost"] += lost
            message = ""
            if not_stored:
                reasons = ", ".join(f"{reason} x{count}" for reason, count in not_stored.items())
                message = f"{sum(not_stored.values())} of {found} images not stored: {reasons}"
            return entries, {"images": found, "not_stored": dict(not_stored), "message": message}
        finally:
            zf.close()

    @staticmethod
    def _caption(tag, src):
        """alt, else title, else the enclosing figure's figcaption; an alt or title equal to the file name (or
        its stem) is no caption."""
        name = posixpath.basename(unquote(urlparse(str(src or "")).path)).casefold()
        names = {name, posixpath.splitext(name)[0]} - {""}
        for attribute in (tag.get("alt"), tag.get("title")):
            text = " ".join(str(attribute or "").split())
            if text and text.casefold() not in names:
                return text
        figure = tag.find_parent("figure")
        figcaption = figure.find("figcaption") if figure is not None else None
        return " ".join(figcaption.get_text(" ").split()) if figcaption is not None else ""

    @staticmethod
    def _load_archive_image(zf, item_path, src):
        """``(image, None)`` or ``(None, reason)`` for the reference ``src`` of ``item_path``."""
        src = unquote(urlparse(str(src or "")).path)
        if not src:
            return None, "empty src"
        item_dir = item_path.rsplit("/", 1)[0] + "/" if "/" in item_path else ""
        candidates = [posixpath.normpath(posixpath.join(item_dir, src)), posixpath.normpath(src.lstrip("/"))]
        data = None
        for candidate in candidates:
            try:
                data = zf.read(candidate)
                break
            except KeyError:
                data = None
        if data is None:
            base = posixpath.basename(src)
            match = next((n for n in zf.namelist() if posixpath.basename(n) == base), None)
            if match is None:
                logger.warning("EPUB image reference not found in archive: %r (from %s)", src, item_path)
                return None, "not found"
            try:
                data = zf.read(match)
            except KeyError:
                return None, "not found"
        try:
            image = Image.open(BytesIO(data))
            image.load()
        except Exception as exc:
            logger.warning("EPUB image %r unreadable, skipping: %s", src, exc)
            return None, "unreadable"
        if image.width == 0 or image.height == 0:
            logger.warning("EPUB image %r has no pixels, skipping", src)
            return None, "empty image"
        return image, None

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
