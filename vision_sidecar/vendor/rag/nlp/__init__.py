#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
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

import copy
import json
import logging
import re
from collections import Counter, defaultdict
from enum import Enum

import chardet
import roman_numbers as r
from cn2an import cn2an
from PIL import Image
from word2number import w2n

from common.token_utils import num_tokens_from_string
from common.string_utils import strip_markup

# Re-exported below for backwards compatibility; the canonical parser lives
# in ``rag.nlp.delim``.
from rag.nlp.delim import (
    DEFAULT_DELIMITER,
    compile_delimiter_pattern,
    has_wrapped_delimiter,
    normalize_text_newlines,
    parse_delimiter_field,
)

__all__ = ["rag_tokenizer"]

all_codecs = [
    "utf-8",
    "gb2312",
    "gbk",
    "utf_16",
    "ascii",
    "big5",
    "big5hkscs",
    "cp037",
    "cp273",
    "cp424",
    "cp437",
    "cp500",
    "cp720",
    "cp737",
    "cp775",
    "cp850",
    "cp852",
    "cp855",
    "cp856",
    "cp857",
    "cp858",
    "cp860",
    "cp861",
    "cp862",
    "cp863",
    "cp864",
    "cp865",
    "cp866",
    "cp869",
    "cp874",
    "cp875",
    "cp932",
    "cp949",
    "cp950",
    "cp1006",
    "cp1026",
    "cp1125",
    "cp1140",
    "cp1250",
    "cp1251",
    "cp1252",
    "cp1253",
    "cp1254",
    "cp1255",
    "cp1256",
    "cp1257",
    "cp1258",
    "euc_jp",
    "euc_jis_2004",
    "euc_jisx0213",
    "euc_kr",
    "gb18030",
    "hz",
    "iso2022_jp",
    "iso2022_jp_1",
    "iso2022_jp_2",
    "iso2022_jp_2004",
    "iso2022_jp_3",
    "iso2022_jp_ext",
    "iso2022_kr",
    "latin_1",
    "iso8859_2",
    "iso8859_3",
    "iso8859_4",
    "iso8859_5",
    "iso8859_6",
    "iso8859_7",
    "iso8859_8",
    "iso8859_9",
    "iso8859_10",
    "iso8859_11",
    "iso8859_13",
    "iso8859_14",
    "iso8859_15",
    "iso8859_16",
    "johab",
    "koi8_r",
    "koi8_t",
    "koi8_u",
    "kz1048",
    "mac_cyrillic",
    "mac_greek",
    "mac_iceland",
    "mac_latin2",
    "mac_roman",
    "mac_turkish",
    "ptcp154",
    "shift_jis",
    "shift_jis_2004",
    "shift_jisx0213",
    "utf_32",
    "utf_32_be",
    "utf_32_le",
    "utf_16_be",
    "utf_16_le",
    "utf_7",
    "windows-1250",
    "windows-1251",
    "windows-1252",
    "windows-1253",
    "windows-1254",
    "windows-1255",
    "windows-1256",
    "windows-1257",
    "windows-1258",
    "latin-2",
]


def find_codec(blob):
    sample = blob[:1024]

    # A blob that decodes as UTF-8 is UTF-8; nothing else needs to be guessed.
    # Check this first because chardet can report a confident single-byte guess
    # for short UTF-8 text, and callers decode with errors="ignore", so a wrong
    # codec is silently lossy instead of raising. The second decode covers a
    # multi-byte character that the 1024-byte sample cuts in half.
    try:
        sample.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        try:
            blob.decode("utf-8")
            return "utf-8"
        except UnicodeDecodeError:
            pass

    detected = chardet.detect(sample)
    encoding = detected["encoding"]
    if encoding:
        # Honor the detection whenever it decodes the sample. The loop below
        # returns the first codec that does not raise, and legacy single-byte
        # codecs (cp037, utf_16) decode arbitrary bytes without error, so a
        # low-confidence detection still beats the loop's first non-raising hit.
        try:
            sample.decode(encoding)
            return encoding
        except (UnicodeDecodeError, LookupError) as e:
            logging.debug("find_codec: detection %r (%.2f) did not decode the sample: %s", encoding, detected["confidence"] or 0.0, e)

    for c in all_codecs:
        try:
            sample.decode(c)
            return c
        except Exception:
            pass
        try:
            blob.decode(c)
            return c
        except Exception:
            pass

    return "utf-8"


def decode_text(blob, document_type="text"):
    """Decode document bytes without silently accepting weak codec guesses."""
    bom_codecs = (
        (b"\x00\x00\xfe\xff", "utf-32-be"),
        (b"\xff\xfe\x00\x00", "utf-32-le"),
        (b"\xfe\xff", "utf-16-be"),
        (b"\xff\xfe", "utf-16-le"),
        (b"\xef\xbb\xbf", "utf-8-sig"),
    )
    for bom, encoding in bom_codecs:
        if blob.startswith(bom):
            return blob.decode(encoding), encoding

    try:
        return blob.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass

    detected = chardet.detect(blob[:1024])
    encoding = detected.get("encoding")
    confidence = detected.get("confidence") or 0.0
    if encoding and encoding.lower().replace("-", "") in {"gb2312", "gbk"}:
        encoding = "gb18030"
    if not encoding or confidence < 0.8:
        raise UnicodeError(f"Unable to reliably detect {document_type} encoding (confidence={confidence:.2f})")
    try:
        return blob.decode(encoding), encoding
    except (LookupError, UnicodeDecodeError) as exc:
        raise UnicodeError(f"Unable to decode {document_type} as {encoding}") from exc


QUESTION_PATTERN = [
    r"第([零一二三四五六七八九十百0-9]+)问",
    r"第([零一二三四五六七八九十百0-9]+)条",
    r"[\(（]([零一二三四五六七八九十百]+)[\)）]",
    r"第([0-9]+)问",
    r"第([0-9]+)条",
    r"([0-9]{1,2})[\. 、]",
    r"([零一二三四五六七八九十百]+)[ 、]",
    r"[\(（]([0-9]{1,2})[\)）]",
    r"QUESTION (ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN)",
    r"QUESTION (I+V?|VI*|XI|IX|X)",
    r"QUESTION ([0-9]+)",
]


def has_qbullet(reg, box, last_box, last_index, last_bull, bull_x0_list):
    section, last_section = box["text"], last_box["text"]
    q_reg = r"(\w|\W)*?(?:？|\?|\n|$)+"
    full_reg = reg + q_reg
    has_bull = re.match(full_reg, section)
    index_str = None
    if has_bull:
        if "x0" not in last_box:
            last_box["x0"] = box["x0"]
        if "top" not in last_box:
            last_box["top"] = box["top"]
        if last_bull and box["x0"] - last_box["x0"] > 10:
            return None, last_index
        if not last_bull and box["x0"] >= last_box["x0"] and box["top"] - last_box["top"] < 20:
            return None, last_index
        avg_bull_x0 = 0
        if bull_x0_list:
            avg_bull_x0 = sum(bull_x0_list) / len(bull_x0_list)
        else:
            avg_bull_x0 = box["x0"]
        if box["x0"] - avg_bull_x0 > 10:
            return None, last_index
        index_str = has_bull.group(1)
        index = index_int(index_str)
        if last_section[-1] == ":" or last_section[-1] == "：":
            return None, last_index
        if not last_index or index >= last_index:
            bull_x0_list.append(box["x0"])
            return has_bull, index
        if section[-1] == "?" or section[-1] == "？":
            bull_x0_list.append(box["x0"])
            return has_bull, index
        if box["layout_type"] == "title":
            bull_x0_list.append(box["x0"])
            return has_bull, index
        pure_section = section.lstrip(re.match(reg, section).group()).lower()
        ask_reg = r"(what|when|where|how|why|which|who|whose|为什么|为啥|哪)"
        if re.match(ask_reg, pure_section):
            bull_x0_list.append(box["x0"])
            return has_bull, index
    return None, last_index


def index_int(index_str):
    res = -1
    try:
        res = int(index_str)
    except ValueError:
        try:
            res = w2n.word_to_num(index_str)
        except ValueError:
            try:
                res = cn2an(index_str)
            except ValueError:
                try:
                    res = r.number(index_str)
                except ValueError:
                    return -1
    return res


def qbullets_category(sections):
    global QUESTION_PATTERN
    hits = [0] * len(QUESTION_PATTERN)
    for i, pro in enumerate(QUESTION_PATTERN):
        for sec in sections:
            if re.match(pro, sec) and not not_bullet(sec):
                hits[i] += 1
                break
    maximum = 0
    res = -1
    for i, h in enumerate(hits):
        if h <= maximum:
            continue
        res = i
        maximum = h
    return res, QUESTION_PATTERN[res]


BULLET_PATTERN = [
    [
        r"第[零一二三四五六七八九十百0-9]+(分?编|部分)",
        r"第[零一二三四五六七八九十百0-9]+章",
        r"第[零一二三四五六七八九十百0-9]+节",
        r"第[零一二三四五六七八九十百0-9]+条",
        r"[\(（][零一二三四五六七八九十百]+[\)）]",
    ],
    [
        r"第[0-9]+章",
        r"第[0-9]+节",
        r"[0-9]{,2}[\. 、]",
        r"[0-9]{,2}\.[0-9]{,2}[^a-zA-Z/%~-]",
        r"[0-9]{,2}\.[0-9]{,2}\.[0-9]{,2}",
        r"[0-9]{,2}\.[0-9]{,2}\.[0-9]{,2}\.[0-9]{,2}",
    ],
    [
        r"第[零一二三四五六七八九十百0-9]+章",
        r"第[零一二三四五六七八九十百0-9]+节",
        r"[零一二三四五六七八九十百]+[ 、]",
        r"[\(（][零一二三四五六七八九十百]+[\)）]",
        r"[\(（][0-9]{,2}[\)）]",
    ],
    [r"PART (ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN)", r"Chapter (I+V?|VI*|XI|IX|X)", r"Section [0-9]+", r"Article [0-9]+"],
    [
        r"^#[^#]",
        r"^##[^#]",
        r"^###.*",
        r"^####.*",
        r"^#####.*",
        r"^######.*",
    ],
]


def random_choices(arr, k):
    """k evenly spaced items of arr (kept name for callers).

    Fork (F-D6-2): a deterministic stride sample. random.choices made the same document
    parse differently between runs (language checks in book.py and qa.py)."""
    k = min(len(arr), k)
    if k <= 0:
        return []
    return [arr[(i * len(arr)) // k] for i in range(k)]


def not_bullet(line):
    patt = [r"0", r"[0-9]+ +[0-9~个只-]", r"[0-9]+\.{2,}", r"[0-9]+(\.[0-9]+){2,}[的中]"]
    return any([re.match(r, line) for r in patt])


def bullets_category(sections):
    global BULLET_PATTERN
    hits = [0] * len(BULLET_PATTERN)
    for i, pro in enumerate(BULLET_PATTERN):
        for sec in sections:
            sec = sec.strip()
            for p in pro:
                if re.match(p, sec) and not not_bullet(sec):
                    hits[i] += 1
                    break
    maximum = 0
    res = -1
    for i, h in enumerate(hits):
        if h <= maximum:
            continue
        res = i
        maximum = h
    return res


def is_english(texts):
    if not texts:
        return False

    pattern = re.compile(r"[`a-zA-Z0-9\s.,':;/\"?<>!\(\)\-]+")

    if isinstance(texts, str):
        texts = [texts]
    elif isinstance(texts, list):
        texts = [t for t in texts if isinstance(t, str) and t.strip()]
    else:
        return False

    if not texts:
        return False

    eng = sum(1 for t in texts if pattern.fullmatch(t.strip()))
    return (eng / len(texts)) > 0.8


def is_chinese(text):
    if not text:
        return False
    chinese = 0
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            chinese += 1
    if chinese / len(text) > 0.2:
        return True
    return False


def tokenize(d, txt, eng, language="English"):
    from . import rag_tokenizer

    rag_tokenizer.tokenizer.set_language(language)
    d["content_with_weight"] = txt
    # BM25 terms must not contain markup. The old inline regex covered only
    # table|td|caption|tr|th — `tbody`, `thead`, `div`, `span`, `colspan` were
    # indexed as searchable terms. strip_markup handles the whole element set.
    t = strip_markup(txt)
    d["content_ltks"] = rag_tokenizer.tokenize(t)
    d["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(d["content_ltks"])


def split_with_pattern(d, pattern: str, content: str, eng, language="English") -> list:
    docs = []

    # Validate and compile regex pattern before use
    try:
        compiled_pattern = re.compile(r"(%s)" % pattern, flags=re.DOTALL)
    except re.error as e:
        logging.warning(f"Invalid delimiter regex pattern '{pattern}': {e}. Falling back to no split.")
        # Fallback: return content as single chunk
        dd = copy.deepcopy(d)
        tokenize(dd, content, eng, language=language)
        return [dd]

    txts = [txt for txt in compiled_pattern.split(content)]
    for j in range(0, len(txts), 2):
        txt = txts[j]
        if not txt:
            continue
        if j + 1 < len(txts):
            txt += txts[j + 1]
        dd = copy.deepcopy(d)
        tokenize(dd, txt, eng, language=language)
        docs.append(dd)
    return docs


_POSITION_TAG_PATTERN = re.compile(r"@@([0-9-]+)\t([0-9.\t]+)##")


def _normalize_source_block_positions(raw_positions):
    normalized = []
    if not isinstance(raw_positions, (list, tuple)):
        return normalized
    for pos in raw_positions:
        if not isinstance(pos, (list, tuple)) or len(pos) < 5:
            continue
        try:
            page_num = int(pos[0])
            left = float(pos[1])
            right = float(pos[2])
            top = float(pos[3])
            bottom = float(pos[4])
        except Exception:
            continue
        normalized.append((page_num, left, right, top, bottom))
    return normalized


def _extract_source_block_positions_from_text(text: str, pdf_parser=None):
    positions = []
    if pdf_parser and hasattr(pdf_parser, "extract_positions"):
        try:
            extracted = pdf_parser.extract_positions(text)
        except Exception:
            extracted = []
        for pos in extracted or []:
            if not isinstance(pos, (list, tuple)) or len(pos) < 5:
                continue
            pages = pos[0]
            if isinstance(pages, list):
                if not pages:
                    continue
                page_num = int(pages[0]) + 1
            else:
                page_num = int(pages) + 1
            positions.append((page_num, float(pos[1]), float(pos[2]), float(pos[3]), float(pos[4])))
        if positions:
            return positions

    for match in _POSITION_TAG_PATTERN.finditer(text or ""):
        raw_pages, raw_coords = match.groups()
        coords = [part for part in raw_coords.split("\t") if part != ""]
        if len(coords) < 4:
            continue
        try:
            page_num = int(str(raw_pages).split("-")[0])
            left, right, top, bottom = [float(value) for value in coords[:4]]
        except Exception:
            continue
        positions.append((page_num, left, right, top, bottom))
    return positions


def _serialize_source_block_positions(positions):
    tags = []
    for pos in _normalize_source_block_positions(positions):
        page_num, left, right, top, bottom = pos
        tags.append(f"@@{int(page_num)}\t{left:.1f}\t{right:.1f}\t{top:.1f}\t{bottom:.1f}##")
    return "".join(tags)


def normalize_source_blocks(sections, pdf_parser=None, section_labels=None, section_flow_ords=None, section_self_refs=None):
    blocks = []
    if not sections:
        return blocks
    # R5 leg 2: element labels aligned with the section list (e.g. from
    # DoclingParser.section_labels). Only consulted when a section carries no
    # inline layout of its own.
    if section_labels is not None and len(section_labels) != len(sections):
        section_labels = None
    # Artifact-enrichment reading-order walk (RFC §3a): Docling flow ordinal /
    # self_ref parallel lists, index-aligned with ``sections`` (like
    # section_labels). Copied onto each block dict so the ordinal survives to
    # ``tokenize_chunks``. Absent / length-mismatched -> left off the block ->
    # the doc is left ungrouped (missing-field rule), never mis-ordered. Only
    # the Docling naive path supplies these; other parsers pass None.
    if section_flow_ords is not None and len(section_flow_ords) != len(sections):
        section_flow_ords = None
    if section_self_refs is not None and len(section_self_refs) != len(sections):
        section_self_refs = None

    def clean_text(raw_text: str) -> str:
        if pdf_parser and hasattr(pdf_parser, "remove_tag"):
            try:
                return pdf_parser.remove_tag(raw_text)
            except Exception:
                pass
        return _POSITION_TAG_PATTERN.sub("", raw_text or "")

    for idx, section in enumerate(sections):
        if isinstance(section, str):
            text = section
            layout = ""
            raw_position_source = section
        elif isinstance(section, (list, tuple)):
            if not section:
                continue
            text = section[0]
            layout = ""
            raw_position_source = None
            if len(section) == 2:
                second = section[1]
                if isinstance(second, str) and "@@" in second and "##" in second:
                    raw_position_source = second
                else:
                    layout = second or ""
                    raw_position_source = text
            else:
                layout = section[1] or ""
                raw_position_source = section[2]
        else:
            continue

        raw_text = text or ""
        if isinstance(raw_position_source, str) and raw_position_source and raw_position_source is not raw_text:
            raw_text = f"{raw_text}{raw_position_source}"

        positions = []
        if isinstance(raw_position_source, (list, tuple)):
            positions = _normalize_source_block_positions(raw_position_source)
        else:
            positions = _extract_source_block_positions_from_text(str(raw_text), pdf_parser)

        cleaned = re.sub(r"\s+", " ", (clean_text(str(raw_text)) or "")).strip()
        if not cleaned and not positions:
            continue

        if not layout and section_labels is not None:
            layout = section_labels[idx]

        block = {
            "id": f"block-{idx}",
            "text": cleaned,
            "raw_text": str(raw_text),
            "layout": str(layout or ""),
            "positions": [(int(page_num), int(left), int(right), int(top), int(bottom)) for page_num, left, right, top, bottom in positions],
        }
        if section_flow_ords is not None:
            flow_ord = section_flow_ords[idx]
            if flow_ord is not None:
                block["flow_ord"] = int(flow_ord)
        if section_self_refs is not None:
            self_ref = section_self_refs[idx]
            if self_ref:
                block["self_ref"] = str(self_ref)
        blocks.append(block)

    return merge_adjacent_source_blocks(blocks)


_TABLE_LIKE_LAYOUTS = frozenset({"table", "figure", "picture", "image"})
_HEADER_LIKE_LAYOUTS = frozenset({"", "text", "section_header", "caption", "title"})
_SOURCE_BLOCK_HEADER_MAX_CHARS = 160
_SOURCE_BLOCK_HEADER_MAX_WORDS = 12
_SOURCE_BLOCK_MAX_GAP = 16


def _source_block_page_bbox(block: dict) -> tuple[int, int, int, int, int] | None:
    positions = block.get("positions") or []
    page_groups: dict[int, list] = {}
    for pos in positions:
        if not isinstance(pos, (list, tuple)) or len(pos) < 5:
            continue
        try:
            page = int(pos[0])
            page_groups.setdefault(page, []).append(pos)
        except (TypeError, ValueError):
            continue
    if len(page_groups) != 1:
        return None
    page, items = next(iter(page_groups.items()))
    left = min(int(p[1]) for p in items)
    right = max(int(p[2]) for p in items)
    top = min(int(p[3]) for p in items)
    bottom = max(int(p[4]) for p in items)
    if right <= left or bottom <= top:
        return None
    return page, left, right, top, bottom


def _looks_like_source_block_header(text: str) -> bool:
    stripped = (text or "").strip()
    if not stripped or len(stripped) > _SOURCE_BLOCK_HEADER_MAX_CHARS:
        return False
    if stripped.endswith((".", "!", "?", "。", "！", "？")):
        return False
    return len(stripped.split()) <= _SOURCE_BLOCK_HEADER_MAX_WORDS


def _intervals_adjacent(a0, a1, b0, b1, max_gap) -> tuple[bool, bool]:
    lo_a, hi_a = (a0, a1) if a0 <= a1 else (a1, a0)
    lo_b, hi_b = (b0, b1) if b0 <= b1 else (b1, b0)
    if hi_a < lo_b:
        gap = lo_b - hi_a
    elif hi_b < lo_a:
        gap = lo_a - hi_b
    else:
        gap = 0
    inter = max(0, min(hi_a, hi_b) - max(lo_a, lo_b))
    denom = min(hi_a - lo_a, hi_b - lo_b) or 1
    return gap <= max_gap, (inter / denom) >= 0.25


def _fold_source_block_ordinals(host: dict, cand: dict) -> None:
    """Artifact-enrichment reading-order walk (RFC §3a, M3): when a
    header/caption block is absorbed into a table/figure host, fold its reading
    order onto the host so the absorbed element does not lose its join key.
    The host takes the EARLIER ``flow_ord`` (guarded: min over present values
    only — ``min(None, n)`` would raise) and accumulates every ``self_ref`` into
    ``self_refs`` (the member key uses this list). No-op when neither carries an
    ordinal (non-Docling parsers)."""
    ords = [o for o in (host.get("flow_ord"), cand.get("flow_ord")) if o is not None]
    if ords:
        host["flow_ord"] = min(ords)
    refs = list(host.get("self_refs") or ([host["self_ref"]] if host.get("self_ref") else []))
    for ref in (cand.get("self_refs") or ([cand["self_ref"]] if cand.get("self_ref") else [])):
        if ref and ref not in refs:
            refs.append(ref)
    if refs:
        host["self_refs"] = refs


def merge_adjacent_source_blocks(blocks: list[dict]) -> list[dict]:
    """Absorb a short header/caption into the adjacent table/figure block.

    After-parse and live parse share this: Docling (and DeepDOC) often emit
    ``Magnoliae Flos`` as its own text/section_header block one line above a
    table. The table header belongs to the same region as the table body.
    Idempotent on already-merged blocks.
    """
    if len(blocks) < 2:
        return blocks
    absorbed: set[int] = set()
    merged = [dict(block) if isinstance(block, dict) else block for block in blocks]
    for i, host in enumerate(merged):
        if not isinstance(host, dict):
            continue
        if str(host.get("layout") or "").strip().lower() not in _TABLE_LIKE_LAYOUTS:
            continue
        host_box = _source_block_page_bbox(host)
        if host_box is None:
            continue
        host_page, hl, hr, ht, hb = host_box
        for j, cand in enumerate(merged):
            if i == j or j in absorbed or not isinstance(cand, dict):
                continue
            layout = str(cand.get("layout") or "").strip().lower()
            if layout not in _HEADER_LIKE_LAYOUTS:
                continue
            text = str(cand.get("text") or "").strip()
            if not _looks_like_source_block_header(text):
                continue
            cand_box = _source_block_page_bbox(cand)
            if cand_box is None or cand_box[0] != host_page:
                continue
            _, cl, cr, ct, cb = cand_box
            y_ok, x_ov = _intervals_adjacent(ht, hb, ct, cb, _SOURCE_BLOCK_MAX_GAP)
            x_ok, y_ov = _intervals_adjacent(hl, hr, cl, cr, _SOURCE_BLOCK_MAX_GAP)
            if not ((y_ok and x_ov) or (x_ok and y_ov)):
                continue
            host_text = str(host.get("text") or "").strip()
            host_h = abs(hb - ht)
            # Large tables only absorb a title already in their text. Sliver
            # rows (the Magnoliae Flos case) may absorb an adjacent stub header.
            if text and text not in host_text and host_h > 140:
                continue
            if text and text not in host_text:
                host["text"] = f"{text} {host_text}".strip()
            raw_bits = [str(cand.get("raw_text") or "").strip(), str(host.get("raw_text") or "").strip()]
            host["raw_text"] = "\n".join(bit for bit in raw_bits if bit)
            host_pos = list(host.get("positions") or [])
            host_pos.extend(cand.get("positions") or [])
            host["positions"] = host_pos
            _fold_source_block_ordinals(host, cand)
            merged[i] = host
            absorbed.add(j)
    return [block for idx, block in enumerate(merged) if idx not in absorbed]


def _load_chunk_source_blocks(chunk: dict) -> list[dict]:
    raw = chunk.get("source_blocks_json")
    if raw:
        try:
            blocks = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            blocks = []
        if isinstance(blocks, list):
            return [dict(b) for b in blocks if isinstance(b, dict)]
    return []


def _synthetic_table_block(chunk: dict) -> dict | None:
    """A tokenize_table chunk often has positions + an image but no source_blocks."""
    layout = str(chunk.get("doc_type_kwd") or "").strip().lower()
    text = str(chunk.get("content_with_weight") or "")
    if layout in {"image", "figure", "picture"}:
        return None
    if layout not in _TABLE_LIKE_LAYOUTS:
        lowered = text.lower()
        if "<tr" in lowered or "<table" in lowered:
            layout = "table"
        else:
            return None
    positions = []
    for pos in chunk.get("position_int") or []:
        if isinstance(pos, (list, tuple)) and len(pos) >= 5:
            try:
                positions.append((int(pos[0]), int(pos[1]), int(pos[2]), int(pos[3]), int(pos[4])))
            except (TypeError, ValueError):
                continue
    if not positions:
        return None
    return {
        "id": f"table-{chunk.get('id') or 'chunk'}",
        "text": str(chunk.get("content_with_weight") or "").strip(),
        "raw_text": str(chunk.get("content_with_weight") or ""),
        "layout": "table" if layout == "table" else layout,
        "positions": positions,
    }


def repair_chunk_source_blocks(chunks: list[dict]) -> tuple[list[dict], int]:
    """Merge header/table source_blocks across already-indexed chunks.

    Does not reparse the PDF. A ``tokenize_table`` chunk with no
    ``source_blocks_json`` is treated as a table host via ``position_int``.
    Adjacent stub headers on other chunks are absorbed into that host.
    Returns (chunks, number of chunks whose ``source_blocks_json`` changed).
    """
    if not chunks:
        return chunks, 0
    owned: list[list[dict]] = []
    flat: list[dict] = []
    for i, chunk in enumerate(chunks):
        if not isinstance(chunk, dict):
            owned.append([])
            continue
        blocks = _load_chunk_source_blocks(chunk)
        if not any(str(b.get("layout") or "").strip().lower() in _TABLE_LIKE_LAYOUTS for b in blocks):
            synthetic = _synthetic_table_block(chunk)
            if synthetic is not None:
                blocks.append(synthetic)
        owned.append(blocks)
        for block in blocks:
            tagged = dict(block)
            tagged["_owner"] = i
            flat.append(tagged)
    merged = merge_adjacent_source_blocks(flat)
    by_owner: dict[int, list[dict]] = {i: [] for i in range(len(chunks))}
    for block in merged:
        if not isinstance(block, dict):
            continue
        owner = block.pop("_owner", None)
        if not isinstance(owner, int) or owner not in by_owner:
            continue
        by_owner[owner].append(block)

    changed = 0
    out = []
    for i, chunk in enumerate(chunks):
        if not isinstance(chunk, dict):
            out.append(chunk)
            continue
        new_blocks = by_owner.get(i) or []
        old_blocks = owned[i]
        new_cmp = [{k: v for k, v in b.items() if k != "_owner"} for b in new_blocks]
        old_cmp = [{k: v for k, v in b.items() if k != "_owner"} for b in old_blocks]
        if new_cmp == old_cmp:
            out.append(chunk)
            continue
        # Adding only a synthetic clone of the chunk itself is not a repair.
        chunk_text = str(chunk.get("content_with_weight") or "").strip()
        only_synthetic = (
            not old_cmp
            and new_cmp
            and all(str(b.get("id") or "").startswith("table-") for b in new_cmp)
            and all((b.get("text") or "").strip() == chunk_text for b in new_cmp)
        )
        if only_synthetic:
            out.append(chunk)
            continue
        updated = dict(chunk)
        updated["source_blocks_json"] = json.dumps(new_cmp, ensure_ascii=False)
        out.append(updated)
        changed += 1
    return out, changed


def build_source_block_chunk(source_blocks):
    if not source_blocks:
        return None

    normalized_blocks = []
    raw_parts = []
    text_parts = []
    for block in source_blocks:
        if not isinstance(block, dict):
            continue
        text = re.sub(r"\s+", " ", str(block.get("text") or "")).strip()
        positions = _normalize_source_block_positions(block.get("positions") or [])
        raw_text = str(block.get("raw_text") or "").strip()
        if not raw_text:
            raw_text = text + _serialize_source_block_positions(positions)
        if not text and not positions:
            continue
        normalized_blocks.append(
            {
                "id": str(block.get("id") or f"block-{len(normalized_blocks)}"),
                "text": text,
                "layout": str(block.get("layout") or ""),
                "positions": [(int(page_num), int(left), int(right), int(top), int(bottom)) for page_num, left, right, top, bottom in positions],
                "raw_text": raw_text,
            }
        )
        if text:
            text_parts.append(text)
        if raw_text:
            raw_parts.append(raw_text)

    if not normalized_blocks:
        return None

    return {
        "text": "\n".join(text_parts).strip(),
        "raw_text": "\n".join(raw_parts).strip(),
        "source_blocks": normalized_blocks,
    }


def attach_source_blocks_to_chunks(chunks, source_blocks):
    """Attach parser source blocks to already-merged chunk strings WITHOUT
    changing chunk boundaries (R5 leg 1, 2026-07-03).

    ``naive_merge`` output retains each section's inline position tags
    (``@@page\tcoords##``); a block belongs to a chunk when any of the block's
    position tags appears in the chunk's raw text (tag strings are unique per
    section: page + coordinates). Tag-less blocks fall back to a cleaned-text
    substring match. Returns dict chunks in the shape ``tokenize_chunks``
    already accepts (``{"text", "raw_text", "source_blocks"}``); chunks that
    match no block stay plain strings. With merge overlap a block may attach
    to two adjacent chunks — provenance, not duplication.
    """
    if not chunks or not source_blocks:
        return chunks
    block_keys = []
    for block in source_blocks:
        if not isinstance(block, dict):
            continue
        raw_text = str(block.get("raw_text") or "")
        tags = [match.group(0) for match in _POSITION_TAG_PATTERN.finditer(raw_text)]
        cleaned = re.sub(r"\s+", " ", str(block.get("text") or "")).strip()
        block_keys.append((block, tags, cleaned))

    attached = []
    for chunk in chunks:
        if not isinstance(chunk, str):
            attached.append(chunk)
            continue
        chunk_clean = re.sub(r"\s+", " ", _POSITION_TAG_PATTERN.sub("", chunk)).strip()
        matched = []
        for block, tags, cleaned in block_keys:
            # Artifact-enrichment reading-order walk (RFC §3a): mark HOW each
            # block matched. A position-tag match is contiguous with the chunk;
            # a substring (tag-less) match can attach a block anywhere in the
            # doc, so its flow_ord is NOT a reliable chunk ordinal. The
            # marker is a per-chunk copy (never mutate the shared block dict —
            # a block can attach to several chunks). tokenize_chunks derives
            # chunk_order_int from matched_by_tag=True blocks only; substring
            # blocks stay for crop provenance.
            if tags:
                if any(tag in chunk for tag in tags):
                    matched.append({**block, "matched_by_tag": True})
            elif cleaned and cleaned in chunk_clean:
                matched.append({**block, "matched_by_tag": False})
        if matched:
            attached.append({"text": chunk, "raw_text": chunk, "source_blocks": matched})
        else:
            attached.append(chunk)
    return attached


def tokenize_chunks(chunks, doc, eng, pdf_parser=None, child_delimiters_pattern=None, language="English"):
    res = []
    # wrap up as es documents
    for ii, ck in enumerate(chunks):
        source_blocks = None
        raw_chunk = ck
        if isinstance(ck, dict):
            source_blocks = ck.get("source_blocks") or []
            raw_chunk = ck.get("raw_text") or ck.get("text") or ""
            ck = ck.get("text") or ""

        if len((ck or "").strip()) == 0:
            continue
        logging.debug(f"-- {ck}")
        d = copy.deepcopy(doc)
        if pdf_parser:
            try:
                d["image"], poss = pdf_parser.crop(raw_chunk, need_position=True)
                add_positions(d, poss)
                ck = pdf_parser.remove_tag(raw_chunk)
            except NotImplementedError:
                pass
        else:
            add_positions(d, [[ii] * 5])

        if source_blocks:
            serializable_blocks = []
            for block in source_blocks:
                if not isinstance(block, dict):
                    continue
                sblock = {
                    "id": str(block.get("id") or ""),
                    "text": str(block.get("text") or ""),
                    "layout": str(block.get("layout") or ""),
                    "positions": [list(pos) for pos in _normalize_source_block_positions(block.get("positions") or [])],
                }
                # Artifact-enrichment reading-order walk (RFC §3a): carry the
                # Docling flow ordinal / self_ref / tag-match marker inside the
                # source_blocks_json blob. Existing consumers (vision
                # _parse_source_blocks, dialog fetch) rebuild only
                # id/text/layout/positions, so these extra keys round-trip
                # harmlessly; the group minter (later slice) reads self_ref for
                # the member key. self_refs (list) appears on absorbed hosts.
                if block.get("flow_ord") is not None:
                    sblock["flow_ord"] = int(block["flow_ord"])
                if block.get("self_ref"):
                    sblock["self_ref"] = str(block["self_ref"])
                if block.get("self_refs"):
                    sblock["self_refs"] = [str(r) for r in block["self_refs"] if r]
                if "matched_by_tag" in block:
                    sblock["matched_by_tag"] = bool(block["matched_by_tag"])
                serializable_blocks.append(sblock)
            if serializable_blocks:
                d["source_blocks_json"] = json.dumps(serializable_blocks, ensure_ascii=False)

        if child_delimiters_pattern:
            # Non-empty children_delimiter clones `d` into every split child
            # (split_with_pattern). Leaving chunk_order_int / chunk_sub_ord_int
            # UNSET here keeps such docs ungrouped (RFC §3a) — otherwise every
            # child would share one settle key. Do not set the ords in this
            # branch.
            d["mom_with_weight"] = ck.removeprefix("\n")
            res.extend(split_with_pattern(d, child_delimiters_pattern, ck, eng, language=language))
            continue

        # Artifact-enrichment reading-order walk (RFC §3a): the chunk's document
        # flow ordinal comes from source blocks matched by POSITION TAG only
        # (substring matches are non-contiguous -> distant ordinal). Written
        # ONLY on this non-child path and ONLY when a tag-matched flow_ord
        # exists (Docling docs); non-Docling / tag-less chunks leave both unset
        # -> ungrouped (missing-field rule). chunk_sub_ord_int = ii is the
        # non-resetting sub-ordinal for sibling paragraphs sharing a flow_ord.
        if source_blocks:
            tag_flow_ords = [b["flow_ord"] for b in source_blocks if isinstance(b, dict) and b.get("matched_by_tag") and b.get("flow_ord") is not None]
            if tag_flow_ords:
                d["chunk_order_int"] = min(tag_flow_ords)
                d["chunk_sub_ord_int"] = ii

        tokenize(d, ck, eng, language=language)
        res.append(d)
    return res


def tokenize_chunks_with_positions(chunks_with_pos, doc, eng, child_delimiters_pattern=None, language="English"):
    """Tokenize chunks that already carry real positions (Excel sheet/row).

    chunks_with_pos: iterable of (text, position) where position is a 5-tuple
    suitable for add_positions (first component 0-based).
    """
    res = []
    for ck, pos in chunks_with_pos:
        if not ck or not str(ck).strip():
            continue
        d = copy.deepcopy(doc)
        add_positions(d, [pos])
        if child_delimiters_pattern:
            d["mom_with_weight"] = ck.removeprefix("\n")
            res.extend(split_with_pattern(d, child_delimiters_pattern, ck, eng, language=language))
            continue
        tokenize(d, ck, eng, language=language)
        res.append(d)
    return res


def doc_tokenize_chunks_with_images(chunks, doc, eng, child_delimiters_pattern=None, batch_size=10, language="English"):
    res = []
    for ii, ck in enumerate(chunks):
        text = ck.get("context_above", "") + ck.get("text") + ck.get("context_below", "")
        if len(text.strip()) == 0:
            continue
        logging.debug(f"-- {ck}")
        d = copy.deepcopy(doc)
        if ck.get("image"):
            d["image"] = ck.get("image")
        add_positions(d, [[ii] * 5])

        if ck.get("ck_type") == "text":
            if child_delimiters_pattern:
                d["mom_with_weight"] = text.removeprefix("\n")
                res.extend(split_with_pattern(d, child_delimiters_pattern, text, eng, language=language))
                continue
        elif ck.get("ck_type") == "image":
            d["doc_type_kwd"] = "image"
        elif ck.get("ck_type") == "table":
            d["doc_type_kwd"] = "table"
        tokenize(d, text, eng, language=language)
        res.append(d)
    return res


def tokenize_chunks_with_images(chunks, doc, eng, images, child_delimiters_pattern=None, language="English"):
    res = []
    # wrap up as es documents
    for ii, (ck, image) in enumerate(zip(chunks, images)):
        if len(ck.strip()) == 0:
            continue
        logging.debug(f"-- {ck}")
        d = copy.deepcopy(doc)
        d["image"] = image
        add_positions(d, [[ii] * 5])
        if child_delimiters_pattern:
            d["mom_with_weight"] = ck.removeprefix("\n")
            res.extend(split_with_pattern(d, child_delimiters_pattern, ck, eng, language=language))
            continue
        tokenize(d, ck, eng, language=language)
        res.append(d)
    return res


def unpack_table_artifact(table):
    if not isinstance(table, (tuple, list)) or len(table) not in (2, 3):
        raise ValueError(f"Invalid parsed table artifact shape: {type(table).__name__}")
    content, positions = table[0], table[1]
    metadata = table[2] if len(table) == 3 and isinstance(table[2], dict) else {}
    return content, positions, metadata


def _apply_table_artifact_metadata(chunk: dict, metadata: dict, language: str) -> None:
    label = str(metadata.get("artifact_label") or "")
    if not label:
        return
    from . import rag_tokenizer

    chunk["artifact_label"] = label
    chunk["artifact_relation"] = str(metadata.get("artifact_relation") or "")
    chunk["artifact_relation_ver"] = int(metadata.get("artifact_relation_ver") or 1)
    if metadata.get("artifact_boundary_json"):
        chunk["artifact_boundary_json"] = metadata["artifact_boundary_json"]
    display_position_holder: dict = {}
    add_positions(display_position_holder, metadata.get("display_positions") or [])
    chunk["display_position_int"] = [list(pos) for pos in display_position_holder.get("position_int", [])]
    if metadata.get("display_image") is not None:
        chunk["display_image"] = metadata["display_image"]
    # Make the companion searchable without mutating content_with_weight, which
    # is part of the stable chunk/image identity.
    rag_tokenizer.tokenizer.set_language(language)
    label_tokens = rag_tokenizer.tokenize(label)
    chunk["content_ltks"] = " ".join(bit for bit in (chunk.get("content_ltks", ""), label_tokens) if bit)
    chunk["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(chunk["content_ltks"])


def _apply_navigation_kind(chunk: dict, metadata: dict) -> None:
    """Invariant 160: carry the parser's navigation label (TOC / back-of-book index) onto the chunk."""
    from rag.utils.vision_rag import NAVIGATION_KIND_FIELD

    kind = metadata.get("navigation_kind")
    if kind:
        chunk[NAVIGATION_KIND_FIELD] = str(kind)


def _apply_table_flow_ordinals(chunk: dict, metadata: dict, sub_ord: int) -> None:
    """Artifact-enrichment reading-order walk (RFC §3a): copy the Docling flow
    ordinal / self_ref for a table or picture onto the chunk.

    GATED: a missing ``docling_flow_ord`` (every non-Docling producer —
    qa/table/manual/paper/book/mineru) leaves the fields UNSET, never 0/None, so
    those chunks keep their existing sort order and stay ungrouped. Runs on BOTH
    tokenize_table branches (string=one table chunk, list=batched picture) with
    the right ``sub_ord`` (0 for the string branch, ``i // batch_size`` for the
    list branch — never a constant 0 across batches). Set independently of
    ``_apply_table_artifact_metadata`` (which returns early on an empty
    ``artifact_label``, e.g. every unlabeled picture including Fig. 24.2)."""
    flow_ord = metadata.get("docling_flow_ord")
    if flow_ord is None:
        return
    chunk["chunk_order_int"] = int(flow_ord)
    chunk["chunk_sub_ord_int"] = int(sub_ord)
    self_ref = metadata.get("docling_self_ref")
    if self_ref:
        chunk["docling_self_ref"] = str(self_ref)


def tokenize_table(tbls, doc, eng, batch_size=10, language="English"):
    res = []
    # add tables
    for table in tbls:
        (img, rows), poss, artifact_metadata = unpack_table_artifact(table)
        if not rows:
            continue
        # Media producers use strings for tables and lists for figures. Keep
        # that contract explicit instead of guessing the type from HTML tags.
        if isinstance(rows, str):
            d = copy.deepcopy(doc)
            tokenize(d, rows, eng, language=language)
            d["content_with_weight"] = rows
            d["doc_type_kwd"] = "table"
            if img is not None:
                d["image"] = img
            if poss:
                add_positions(d, poss)
            _apply_table_artifact_metadata(d, artifact_metadata, language)
            _apply_table_flow_ordinals(d, artifact_metadata, 0)
            _apply_navigation_kind(d, artifact_metadata)
            res.append(d)
            continue
        lang_key = (language or "English").strip().lower()
        de = "； " if lang_key in {"chinese", "japanese"} else "; "
        for i in range(0, len(rows), batch_size):
            d = copy.deepcopy(doc)
            r = de.join(rows[i : i + batch_size])
            tokenize(d, r, eng, language=language)
            d["doc_type_kwd"] = "image"
            if img is not None:
                d["image"] = img
            add_positions(d, poss)
            _apply_table_artifact_metadata(d, artifact_metadata, language)
            _apply_table_flow_ordinals(d, artifact_metadata, i // batch_size)
            _apply_navigation_kind(d, artifact_metadata)
            res.append(d)
    return res


def attach_media_context(chunks, table_context_size=0, image_context_size=0):
    """
    Attach surrounding text chunk content to media chunks (table/image).
    Best-effort ordering: if positional info exists on any chunk, use it to
    order chunks before collecting context; otherwise keep original order.
    """
    from . import rag_tokenizer

    if not chunks or (table_context_size <= 0 and image_context_size <= 0):
        return chunks

    def is_image_chunk(ck):
        if ck.get("doc_type_kwd") == "image":
            return True

        text_val = ck.get("content_with_weight") if isinstance(ck.get("content_with_weight"), str) else ck.get("text")
        has_text = isinstance(text_val, str) and text_val.strip()
        return bool(ck.get("image")) and not has_text

    def is_table_chunk(ck):
        return ck.get("doc_type_kwd") == "table"

    def is_text_chunk(ck):
        return not is_image_chunk(ck) and not is_table_chunk(ck)

    def get_text(ck):
        if isinstance(ck.get("content_with_weight"), str):
            return ck["content_with_weight"]
        if isinstance(ck.get("text"), str):
            return ck["text"]
        return ""

    def split_sentences(text):
        pattern = r"([.。！？!?；;：:\n])"
        parts = re.split(pattern, text)
        sentences = []
        buf = ""
        for p in parts:
            if not p:
                continue
            if re.fullmatch(pattern, p):
                buf += p
                sentences.append(buf)
                buf = ""
            else:
                buf += p
        if buf:
            sentences.append(buf)
        return sentences

    def get_bounds_by_page(ck):
        bounds = {}
        try:
            if ck.get("position_int"):
                for pos in ck["position_int"]:
                    if not pos or len(pos) < 5:
                        continue
                    pn, _, _, top, bottom = pos
                    if pn is None or top is None:
                        continue
                    top_val = float(top)
                    bottom_val = float(bottom) if bottom is not None else top_val
                    if bottom_val < top_val:
                        top_val, bottom_val = bottom_val, top_val
                    pn = int(pn)
                    if pn in bounds:
                        bounds[pn] = (min(bounds[pn][0], top_val), max(bounds[pn][1], bottom_val))
                    else:
                        bounds[pn] = (top_val, bottom_val)
            else:
                pn = None
                if ck.get("page_num_int"):
                    pn = ck["page_num_int"][0]
                elif ck.get("page_number") is not None:
                    pn = ck.get("page_number")
                if pn is None:
                    return bounds
                top = None
                if ck.get("top_int"):
                    top = ck["top_int"][0]
                elif ck.get("top") is not None:
                    top = ck.get("top")
                if top is None:
                    return bounds
                bottom = ck.get("bottom")
                pn = int(pn)
                top_val = float(top)
                bottom_val = float(bottom) if bottom is not None else top_val
                if bottom_val < top_val:
                    top_val, bottom_val = bottom_val, top_val
                bounds[pn] = (top_val, bottom_val)
        except Exception:
            return {}
        return bounds

    def trim_to_tokens(text, token_budget, from_tail=False):
        if token_budget <= 0 or not text:
            return ""
        sentences = split_sentences(text)
        if not sentences:
            return ""

        collected = []
        remaining = token_budget
        seq = reversed(sentences) if from_tail else sentences
        for s in seq:
            tks = num_tokens_from_string(s)
            if tks <= 0:
                continue
            if tks > remaining:
                collected.append(s)
                break
            collected.append(s)
            remaining -= tks

        if from_tail:
            collected = list(reversed(collected))
        return "".join(collected)

    def find_mid_sentence_index(sentences):
        if not sentences:
            return 0
        total = sum(max(0, num_tokens_from_string(s)) for s in sentences)
        if total <= 0:
            return max(0, len(sentences) // 2)
        target = total / 2.0
        best_idx = 0
        best_diff = None
        cum = 0
        for i, s in enumerate(sentences):
            cum += max(0, num_tokens_from_string(s))
            diff = abs(cum - target)
            if best_diff is None or diff < best_diff:
                best_diff = diff
                best_idx = i
        return best_idx

    def collect_context_from_sentences(sentences, boundary_idx, token_budget):
        prev_ctx = []
        remaining_prev = token_budget
        for s in reversed(sentences[: boundary_idx + 1]):
            if remaining_prev <= 0:
                break
            tks = num_tokens_from_string(s)
            if tks <= 0:
                continue
            if tks > remaining_prev:
                s = trim_to_tokens(s, remaining_prev, from_tail=True)
                tks = num_tokens_from_string(s)
            prev_ctx.append(s)
            remaining_prev -= tks
        prev_ctx.reverse()

        next_ctx = []
        remaining_next = token_budget
        for s in sentences[boundary_idx + 1 :]:
            if remaining_next <= 0:
                break
            tks = num_tokens_from_string(s)
            if tks <= 0:
                continue
            if tks > remaining_next:
                s = trim_to_tokens(s, remaining_next, from_tail=False)
                tks = num_tokens_from_string(s)
            next_ctx.append(s)
            remaining_next -= tks
        return prev_ctx, next_ctx

    def extract_position(ck):
        pn = None
        top = None
        left = None
        try:
            if ck.get("page_num_int"):
                pn = ck["page_num_int"][0]
            elif ck.get("page_number") is not None:
                pn = ck.get("page_number")

            if ck.get("top_int"):
                top = ck["top_int"][0]
            elif ck.get("top") is not None:
                top = ck.get("top")

            if ck.get("position_int"):
                left = ck["position_int"][0][1]
            elif ck.get("x0") is not None:
                left = ck.get("x0")
        except Exception:
            pn = top = left = None
        return pn, top, left

    indexed = list(enumerate(chunks))
    positioned_indices = []
    unpositioned_indices = []
    for idx, ck in indexed:
        pn, top, left = extract_position(ck)
        if pn is not None and top is not None:
            positioned_indices.append((idx, pn, top, left if left is not None else 0))
        else:
            unpositioned_indices.append(idx)

    if positioned_indices:
        positioned_indices.sort(key=lambda x: (int(x[1]), int(x[2]), int(x[3]), x[0]))
        ordered_indices = [i for i, _, _, _ in positioned_indices] + unpositioned_indices
    else:
        ordered_indices = [idx for idx, _ in indexed]

    text_bounds = []
    for idx, ck in indexed:
        if not is_text_chunk(ck):
            continue
        bounds = get_bounds_by_page(ck)
        if bounds:
            text_bounds.append((idx, bounds))

    for sorted_pos, idx in enumerate(ordered_indices):
        ck = chunks[idx]
        token_budget = image_context_size if is_image_chunk(ck) else table_context_size if is_table_chunk(ck) else 0
        if token_budget <= 0:
            continue

        prev_ctx = []
        next_ctx = []
        media_bounds = get_bounds_by_page(ck)
        best_idx = None
        best_dist = None
        candidate_count = 0
        if media_bounds and text_bounds:
            for text_idx, bounds in text_bounds:
                for pn, (t_top, t_bottom) in bounds.items():
                    if pn not in media_bounds:
                        continue
                    m_top, m_bottom = media_bounds[pn]
                    if m_bottom < t_top or m_top > t_bottom:
                        continue
                    candidate_count += 1
                    m_mid = (m_top + m_bottom) / 2.0
                    t_mid = (t_top + t_bottom) / 2.0
                    dist = abs(m_mid - t_mid)
                    if best_dist is None or dist < best_dist:
                        best_dist = dist
                        best_idx = text_idx
        if best_idx is None and media_bounds:
            media_page = min(media_bounds.keys())
            page_order = []
            for ordered_idx in ordered_indices:
                pn, _, _ = extract_position(chunks[ordered_idx])
                if pn == media_page:
                    page_order.append(ordered_idx)
            if page_order and idx in page_order:
                pos_in_page = page_order.index(idx)
                if pos_in_page == 0:
                    for neighbor in page_order[pos_in_page + 1 :]:
                        if is_text_chunk(chunks[neighbor]):
                            best_idx = neighbor
                            break
                elif pos_in_page == len(page_order) - 1:
                    for neighbor in reversed(page_order[:pos_in_page]):
                        if is_text_chunk(chunks[neighbor]):
                            best_idx = neighbor
                            break
        if best_idx is not None:
            base_text = get_text(chunks[best_idx])
            sentences = split_sentences(base_text)
            if sentences:
                boundary_idx = find_mid_sentence_index(sentences)
                prev_ctx, next_ctx = collect_context_from_sentences(sentences, boundary_idx, token_budget)

        if not prev_ctx and not next_ctx:
            continue

        self_text = get_text(ck)
        pieces = [*prev_ctx]
        if self_text:
            pieces.append(self_text)
        pieces.extend(next_ctx)
        combined = "\n".join(pieces)

        original = ck.get("content_with_weight")
        if "content_with_weight" in ck:
            ck["content_with_weight"] = combined
        elif "text" in ck:
            original = ck.get("text")
            ck["text"] = combined

        if combined != original:
            if "content_ltks" in ck:
                ck["content_ltks"] = rag_tokenizer.tokenize(combined)
            if "content_sm_ltks" in ck:
                ck["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(ck.get("content_ltks", rag_tokenizer.tokenize(combined)))

    if positioned_indices:
        chunks[:] = [chunks[i] for i in ordered_indices]

    return chunks


def context_section_page_offset(pdf_parser, from_page) -> int:
    """Page offset that maps ``pdf_parser``'s sections to the media base (global 0-based).

    A parser whose sections are window-local declares it with an opt-in
    ``context_section_page_offset(from_page)`` method; every other parser keeps 0.
    """
    method = getattr(pdf_parser, "context_section_page_offset", None)
    if method is None:
        return 0
    return method(from_page)


def append_context2table_image4pdf(sections: list, tabls: list, table_context_size=0, return_context=False, section_page_offset: int = 0):
    from deepdoc.parser import PdfParser

    if table_context_size <= 0:
        return [] if return_context else tabls

    page_bucket = defaultdict(list)
    for i, item in enumerate(sections):
        if isinstance(item, (tuple, list)):
            if len(item) > 2:
                txt, _sec_id, poss = item[0], item[1], item[2]
            else:
                txt = item[0] if item else ""
                poss = item[1] if len(item) > 1 else ""
        else:
            txt = item
            poss = ""
        # Normal: (text, "@@...##") from naive parser -> poss is a position tag string.
        # Manual: (text, sec_id, poss_list) -> poss is a list of (page, left, right, top, bottom).
        # Paper: (text_with_@@tag, layoutno) -> poss is layoutno; parse from txt when it contains @@ tags.
        if isinstance(poss, list):
            poss = poss
        elif isinstance(poss, str):
            if "@@" not in poss and isinstance(txt, str) and "@@" in txt:
                poss = txt
            poss = PdfParser.extract_positions(poss)
        else:
            if isinstance(txt, str) and "@@" in txt:
                poss = PdfParser.extract_positions(txt)
            else:
                poss = []
        if isinstance(txt, str) and "@@" in txt:
            txt = re.sub(r"@@[0-9-]+\t[0-9.\t]+##", "", txt).strip()
        for page, left, right, top, bottom in poss:
            if isinstance(page, list):
                page = page[0] if page else 0
            page += section_page_offset
            page_bucket[page].append(((left, right, top, bottom), txt))

    def upper_context(page, i):
        txt = ""
        if page not in page_bucket:
            i = -1
        while num_tokens_from_string(txt) < table_context_size:
            if i < 0:
                page -= 1
                if page < 0 or page not in page_bucket:
                    break
                i = len(page_bucket[page]) - 1
            blks = page_bucket[page]
            (_, _, _, _), cnt = blks[i]
            txts = re.split(r"([。!?？；！\n]|\. )", cnt, flags=re.DOTALL)[::-1]
            for j in range(0, len(txts), 2):
                txt = (txts[j + 1] if j + 1 < len(txts) else "") + txts[j] + txt
                if num_tokens_from_string(txt) > table_context_size:
                    break
            i -= 1
        return txt

    def lower_context(page, i):
        txt = ""
        if page not in page_bucket:
            return txt
        while num_tokens_from_string(txt) < table_context_size:
            if i >= len(page_bucket[page]):
                page += 1
                if page not in page_bucket:
                    break
                i = 0
            blks = page_bucket[page]
            (_, _, _, _), cnt = blks[i]
            txts = re.split(r"([。!?？；！\n]|\. )", cnt, flags=re.DOTALL)
            for j in range(0, len(txts), 2):
                txt += txts[j] + (txts[j + 1] if j + 1 < len(txts) else "")
                if num_tokens_from_string(txt) > table_context_size:
                    break
            i += 1
        return txt

    res = []
    contexts = []
    for table in tabls:
        (img, tb), poss, artifact_metadata = unpack_table_artifact(table)
        # MinerU is expected to provide page_idx and bbox, but production
        # fallbacks may still yield media without positions. Preserve it.
        if not poss:
            packed = ((img, tb), poss)
            if artifact_metadata:
                packed = (*packed, artifact_metadata)
            res.append(packed)
            if return_context:
                contexts.append(("", ""))
            continue

        page, left, right, top, bott = poss[0]
        _page, _left, _right, _top, _bott = poss[-1]
        # Context extraction needs text, but list payloads identify images for
        # tokenize_table; restore that shape before returning the media block.
        image_rows = tb if isinstance(tb, list) else None
        if image_rows is not None:
            tb = "\n".join(image_rows)

        i = 0
        blks = page_bucket.get(page, [])
        _tb = tb
        # One context per media item: the fallback below runs only when the
        # loop appended none, even if that context came back empty.
        found = False
        while i < len(blks):
            if i + 1 >= len(blks):
                if _page > page:
                    page += 1
                    i = 0
                    blks = page_bucket.get(page, [])
                    continue
                upper = upper_context(page, i)
                lower = lower_context(page + 1, 0)
                tb = upper + tb + lower
                contexts.append((upper.strip(), lower.strip()))
                found = True
                break
            (_, _, t, b), txt = blks[i]
            if b > top:
                break
            (_, _, _t, _b), _txt = blks[i + 1]
            if _t < _bott:
                i += 1
                continue

            upper = upper_context(page, i)
            lower = lower_context(page, i)
            tb = upper + tb + lower
            contexts.append((upper.strip(), lower.strip()))
            found = True
            break

        if not found:
            upper = upper_context(page, -1)
            lower = lower_context(page + 1, 0)
            tb = upper + tb + lower
            contexts.append((upper.strip(), lower.strip()))
        if len(contexts) < len(res) + 1:
            contexts.append(("", ""))
        if image_rows is not None:
            tb = image_rows if tb == _tb else [tb]
        packed = ((img, tb), poss)
        if artifact_metadata:
            packed = (*packed, artifact_metadata)
        res.append(packed)
    return contexts if return_context else res


def add_positions(d, poss):
    if not poss:
        return
    page_num_int = []
    position_int = []
    top_int = []
    for pn, left, right, top, bottom in poss:
        page_num_int.append(int(pn + 1))
        top_int.append(int(top))
        position_int.append((int(pn + 1), int(left), int(right), int(top), int(bottom)))
    d["page_num_int"] = page_num_int
    d["position_int"] = position_int
    d["top_int"] = top_int


def remove_contents_table(sections, eng=False):
    i = 0
    while i < len(sections):

        def get(i):
            nonlocal sections
            return (sections[i] if isinstance(sections[i], str) else sections[i][0]).strip()

        if not re.match(r"(contents|目录|目次|table of contents|致谢|acknowledge)$", re.sub(r"( | |\u3000)+", "", get(i).split("@@")[0], flags=re.IGNORECASE)):
            i += 1
            continue
        sections.pop(i)
        if i >= len(sections):
            break
        prefix = get(i)[:3] if not eng else " ".join(get(i).split()[:2])
        while not prefix:
            sections.pop(i)
            if i >= len(sections):
                break
            prefix = get(i)[:3] if not eng else " ".join(get(i).split()[:2])
        sections.pop(i)
        if i >= len(sections) or not prefix:
            break
        for j in range(i, min(i + 128, len(sections))):
            if not re.match(prefix, get(j)):
                continue
            for _ in range(i, j):
                sections.pop(i)
            break


def make_colon_as_title(sections):
    if not sections:
        return []
    if isinstance(sections[0], str):
        return sections
    i = 0
    while i < len(sections):
        txt, layout = sections[i]
        i += 1
        txt = txt.split("@")[0].strip()
        if not txt:
            continue
        if txt[-1] not in ":：":
            continue
        txt = txt[::-1]
        arr = re.split(r"([。？！!?;；]| \.)", txt)
        if len(arr) < 2 or len(arr[1]) < 32:
            continue
        sections.insert(i - 1, (arr[0][::-1], "title"))
        i += 1


def title_frequency(bull, sections):
    bullets_size = len(BULLET_PATTERN[bull])
    levels = [bullets_size + 1 for _ in range(len(sections))]
    if not sections or bull < 0:
        return bullets_size + 1, levels

    for i, (txt, layout) in enumerate(sections):
        for j, p in enumerate(BULLET_PATTERN[bull]):
            if re.match(p, txt.strip()) and not not_bullet(txt):
                levels[i] = j
                break
        else:
            if re.search(r"(title|head)", layout) and not not_title(txt.split("@")[0]):
                levels[i] = bullets_size
    most_level = bullets_size + 1
    for level, c in sorted(Counter(levels).items(), key=lambda x: x[1] * -1):
        if level <= bullets_size:
            most_level = level
            break
    return most_level, levels


def not_title(txt):
    if re.match(r"第[零一二三四五六七八九十百0-9]+条", txt):
        return False
    if len(txt.split()) > 12 or (txt.find(" ") < 0 and len(txt) >= 32):
        return True
    return re.search(r"[,;，。；！!]", txt)


def tree_merge(bull, sections, depth):
    if not sections or bull < 0:
        return sections
    if isinstance(sections[0], str):
        sections = [(s, "") for s in sections]

    # filter out position information in pdf sections
    sections = [(t, o) for t, o in sections if t and len(t.split("@")[0].strip()) > 1 and not re.match(r"[0-9]+$", t.split("@")[0].strip())]

    def get_level(bull, section):
        text, layout = section
        text = re.sub(r"\u3000", " ", text).strip()

        for i, title in enumerate(BULLET_PATTERN[bull]):
            if re.match(title, text.strip()) and not not_bullet(text):
                return i + 1, text
        if re.search(r"(title|head)", layout) and not not_title(text):
            return len(BULLET_PATTERN[bull]) + 1, text
        else:
            return len(BULLET_PATTERN[bull]) + 2, text

    level_set = set()
    lines = []
    for section in sections:
        level, text = get_level(bull, section)
        if not text.strip("\n"):
            continue

        lines.append((level, text))
        level_set.add(level)

    sorted_levels = sorted(list(level_set))

    if depth <= len(sorted_levels):
        target_level = sorted_levels[depth - 1]
    else:
        target_level = sorted_levels[-1]

    if target_level == len(BULLET_PATTERN[bull]) + 2:
        target_level = sorted_levels[-2] if len(sorted_levels) > 1 else sorted_levels[0]

    root = Node(level=0, depth=target_level, texts=[])
    root.build_tree(lines)

    return [element for element in root.get_tree() if element]


def hierarchical_merge(bull, sections, depth):
    if not sections or bull < 0:
        return []
    if isinstance(sections[0], str):
        sections = [(s, "") for s in sections]
    sections = [(t, o) for t, o in sections if t and len(t.split("@")[0].strip()) > 1 and not re.match(r"[0-9]+$", t.split("@")[0].strip())]
    bullets_size = len(BULLET_PATTERN[bull])
    levels = [[] for _ in range(bullets_size + 2)]

    for i, (txt, layout) in enumerate(sections):
        for j, p in enumerate(BULLET_PATTERN[bull]):
            if re.match(p, txt.strip()):
                levels[j].append(i)
                break
        else:
            if re.search(r"(title|head)", layout) and not not_title(txt):
                levels[bullets_size].append(i)
            else:
                levels[bullets_size + 1].append(i)
    sections = [t for t, _ in sections]

    # for s in sections: print("--", s)

    def binary_search(arr, target):
        if not arr:
            return -1
        if target > arr[-1]:
            return len(arr) - 1
        if target < arr[0]:
            return -1
        s, e = 0, len(arr)
        while e - s > 1:
            i = (e + s) // 2
            if target > arr[i]:
                s = i
                continue
            elif target < arr[i]:
                e = i
                continue
            else:
                assert False
        return s

    cks = []
    readed = [False] * len(sections)
    levels = levels[::-1]
    for i, arr in enumerate(levels[:depth]):
        for j in arr:
            if readed[j]:
                continue
            readed[j] = True
            cks.append([j])
            if i + 1 == len(levels) - 1:
                continue
            for ii in range(i + 1, len(levels)):
                jj = binary_search(levels[ii], j)
                if jj < 0:
                    continue
                if levels[ii][jj] > cks[-1][-1]:
                    cks[-1].pop(-1)
                cks[-1].append(levels[ii][jj])
            for ii in cks[-1]:
                readed[ii] = True

    if not cks:
        return cks

    for i in range(len(cks)):
        cks[i] = [sections[j] for j in cks[i][::-1]]
        logging.debug("\n* ".join(cks[i]))

    res = [[]]
    num = [0]
    for ck in cks:
        if len(ck) == 1:
            n = num_tokens_from_string(re.sub(r"@@[0-9]+.*", "", ck[0]))
            if n + num[-1] < 218:
                res[-1].append(ck[0])
                num[-1] += n
                continue
            res.append(ck)
            num.append(n)
            continue
        res.append(ck)
        num.append(218)

    return res


def _compute_overlap_prefix(prev_text, overlapped_percent):
    """Return (overlap_text, overlap_token_count) carved from the tail of ``prev_text``.

    ``prev_text`` is treated as if HTML/PDF markup has been stripped, so the carve
    index is computed against the visible characters, matching the existing
    behaviour of ``RAGFlowPdfParser.remove_tag`` callers above.
    """
    visible = re.sub(r"@@[\t0-9.-]+?##", "", prev_text or "")
    if not visible:
        return "", 0
    overlap_start = int(len(visible) * (100 - overlapped_percent) / 100.0)
    overlap_text = visible[overlap_start:]
    return overlap_text, num_tokens_from_string(overlap_text)


class MergeStrategy(Enum):
    """How ``merge_paragraphs`` groups delimiter-split paragraphs into chunks.

    ``OVER_CAP`` (default) greedily accumulates adjacent paragraphs while the
    projected total stays within ``token_size``; when the next paragraph would
    exceed ``token_size``, it is still merged (one boundary overflow is allowed),
    then the chunk is closed. ``UNDER_CAP`` only merges when the projected total
    still fits the soft ``token_size`` target and never overflows. Switching
    strategy is a single enum value — no logic change elsewhere.
    """

    UNDER_CAP = "under_cap"
    OVER_CAP = "over_cap"


def _merge_paragraph_groups(paragraphs, token_size, strategy, size, overlapped_percent=0):
    """Return index groups of ``paragraphs`` per ``strategy``.

    ``paragraphs`` are already split on the delimiter and contain no delimiter
    text. No atom-split is ever performed: a paragraph larger than ``token_size``
    becomes its own chunk. ``size(paragraph)`` returns the token count.

    The OVER_CAP merge decision uses the overlap-scaled threshold
    ``token_size * (100 - overlapped_percent) / 100`` so the grouping reserves
    room for the unconditional overlap prefix (unified JSON strategy). At
    ``overlapped_percent == 0`` the threshold equals ``token_size``, so grouping
    is identical to the prior ``prev_t + cur_t <= token_size`` rule — including
    the one-boundary-overflow close — keeping ``merge_paragraphs``/``txt_parser``
    output unchanged.
    """
    cap = token_size
    threshold = token_size * (100 - overlapped_percent) / 100.0
    n = len(paragraphs)
    groups = []

    if strategy == MergeStrategy.UNDER_CAP:
        cur = []
        cur_tokens = 0
        for i in range(n):
            p = paragraphs[i]
            if not cur:
                cur = [i]
                cur_tokens = size(p)
                if cur_tokens > cap:
                    groups.append(cur)
                    cur = []
                    cur_tokens = 0
                continue
            if cur_tokens + size(p) <= cap:
                cur.append(i)
                cur_tokens += size(p)
            else:
                groups.append(cur)
                cur = [i]
                cur_tokens = size(p)
                if cur_tokens > cap:
                    groups.append(cur)
                    cur = []
                    cur_tokens = 0
        if cur:
            groups.append(cur)
        return groups

    # OVER_CAP (default): a new chunk starts when the current chunk's running
    # token sum exceeds the (overlap-scaled) ``threshold``; an over-budget unit
    # always stands alone (#17799). The scaled threshold reserves room for the
    # unconditional overlap prefix (unified JSON strategy). At overlap=0 the
    # threshold equals ``token_size``, so grouping is identical to the prior
    # ``prev_t + cur_t <= token_size`` rule (incl. the one-boundary-overflow
    # close).
    cur, cur_t = [], 0
    for i in range(n):
        pt = size(paragraphs[i])
        if pt > cap:
            if cur:
                groups.append(cur)
            groups.append([i])
            cur, cur_t = [], 0
            continue
        if not cur:
            cur, cur_t = [i], pt
            continue
        if cur_t > threshold:
            groups.append(cur)
            cur, cur_t = [i], pt
        else:
            cur.append(i)
            cur_t += pt
    if cur:
        groups.append(cur)
    return groups


def merge_paragraphs(paragraphs, token_size, strategy=MergeStrategy.OVER_CAP, size=None, overlapped_percent=0):
    """Group delimiter-split ``paragraphs`` into chunks using ``strategy``.

    Pure function: no pos / PDF coordinate handling, no atom-split. Returns a
    list of chunks, each a list of the original paragraph strings (order and
    identity preserved). ``token_size`` is a soft target; see ``MergeStrategy``.

    ``size`` defaults to ``num_tokens_from_string`` and is resolved at call
    time (not captured at definition) so tests can monkeypatch the tokenizer
    deterministically via ``rag.nlp.num_tokens_from_string``.

    Chunking contract (refs #17799)
    --------------------------------
    * **Delimiter is a chunk boundary.** The delimiter text specified by the
      user never enters a chunk. ``naive_merge`` / ``naive_merge_with_images``
      split every section on the delimiter (except the empty-delimiter
      size-only mode) so boundary text cannot leak into a chunk.
    * **``token_size`` is a soft target + merge strategy.** There is no
      atom-split: a paragraph larger than ``token_size`` stands alone as its own
      chunk and is truncated later by the model layer.
    * **Default strategy is ``OVER_CAP``.** A migration that needs the old
      strict behaviour can opt into ``UNDER_CAP``.
    * **``OVER_CAP`` has no hard cap** (the model layer truncates oversize
      units); **``UNDER_CAP`` enforces a strict cap** and never overflows
      ``token_size``.
    """
    if size is None:
        size = num_tokens_from_string
    groups = _merge_paragraph_groups(paragraphs, token_size, strategy, size, overlapped_percent)
    return [[paragraphs[i] for i in g] for g in groups]


def _reconstruct_text_chunk(paragraphs, group):
    """Rebuild a chunk string from a ``merge_paragraphs`` group, re-attaching
    ``pos`` (PDF coordinate tag) per the historical caller convention: append
    ``pos`` to a paragraph when it is not already present in the running text.
    """
    text = ""
    for idx in group:
        ptext, ppos = paragraphs[idx]
        new_text = text + ptext
        if ppos and ptext.find(ppos) < 0 and new_text.find(ppos) < 0:
            new_text += ppos
        text = new_text
    return text


def _reconstruct_image_chunk(paragraphs, group):
    """Like ``_reconstruct_text_chunk`` but also concatenates the image of every
    merged paragraph (mirrors the previous ``concat_img`` dedupe behaviour).
    """
    text = ""
    image = None
    for idx in group:
        ptext, ppos, pimg = paragraphs[idx]
        new_text = text + ptext
        if ppos and ptext.find(ppos) < 0 and new_text.find(ppos) < 0:
            new_text += ppos
        text = new_text
        if pimg is not None:
            image = pimg if image is None else concat_img(image, pimg)
    return text, image


def _apply_overlap_unconditional(chunks, overlapped_percent):
    """Prepend an overlap prefix from the previous chunk at each new-chunk
    boundary, UNCONDITIONALLY when ``overlapped_percent > 0`` (unified JSON
    strategy). The prefix is never dropped for not fitting the budget, so
    context is continuous across every chunk boundary; a chunk may therefore
    exceed ``chunk_token_num`` by up to the overlap amount.
    """
    if overlapped_percent <= 0:
        return chunks
    out = []
    for i, c in enumerate(chunks):
        if i == 0:
            out.append(c)
            continue
        overlap_text, _ = _compute_overlap_prefix(out[-1], overlapped_percent)
        if overlap_text:
            out.append(overlap_text + c)
        else:
            out.append(c)
    return out


def naive_merge(sections: str | list, chunk_token_num=128, delimiter=DEFAULT_DELIMITER, overlapped_percent=0, strategy=MergeStrategy.OVER_CAP):
    """Split sections into chunks. Chunking contract: see ``merge_paragraphs`` (refs #17799)."""
    if not sections:
        return []
    if isinstance(sections, str):
        sections = [sections]
    if isinstance(sections[0], str):
        sections = [(s, "") for s in sections]
    # Normalize line endings so delimiter ``\n`` matches ``\r\n`` and standalone ``\r``.
    sections = [(normalize_text_newlines(s), pos) for s, pos in sections]

    # Parse the delimiter field once, via the canonical helper (#17383).
    # `has_custom` means the field contains a backtick-wrapped token — the
    # historical signal that chunk_token_num should be bypassed: each segment is
    # its own chunk.
    parsed_dels = parse_delimiter_field(delimiter)
    has_custom = has_wrapped_delimiter(delimiter)
    if has_custom:
        # Custom delimiters ignore chunk_token_num: each segment is its own chunk.
        custom_pattern = compile_delimiter_pattern(parsed_dels)
        cks = []
        for sec, pos in sections:
            split_sec = re.split(r"(%s)" % custom_pattern, sec, flags=re.DOTALL) if custom_pattern else [sec]
            for sub_sec in split_sec:
                if not sub_sec:
                    continue
                if custom_pattern and re.fullmatch(custom_pattern, sub_sec):
                    continue
                text = "\n" + sub_sec
                local_pos = pos
                if num_tokens_from_string(text) < 8:
                    local_pos = ""
                if local_pos and text.find(local_pos) < 0:
                    text += local_pos
                cks.append(text)
        return cks

    # Default path: split every section on the delimiter into paragraphs (no
    # delimiter text), then group paragraphs with the chosen merge strategy.
    # No atom-split is performed: a paragraph larger than ``chunk_token_num``
    # becomes its own chunk; the model layer truncates oversize units.
    #
    # A section is split on the delimiter whenever one is present -- even when
    # the whole section already fits ``chunk_token_num``. The delimiter is a
    # chunk boundary and its text must never leak into a chunk; only the
    # empty-delimiter (size-only) mode below skips splitting.
    dels = compile_delimiter_pattern(parsed_dels)
    paragraphs = []  # list of (text, pos)
    for sec, pos in sections:
        if not dels:
            paragraphs.append(("\n" + sec, pos))
            continue
        for sub_sec in re.split(r"(%s)" % dels, sec, flags=re.DOTALL):
            if not sub_sec or re.fullmatch(dels, sub_sec):
                continue
            paragraphs.append(("\n" + sub_sec, pos))

    groups = _merge_paragraph_groups([p[0] for p in paragraphs], chunk_token_num, strategy, num_tokens_from_string, overlapped_percent)
    cks = [_reconstruct_text_chunk(paragraphs, g) for g in groups]
    logging.debug("naive_merge: %d sections -> %d chunks (delimiter=%r)", len(sections), len(cks), delimiter)
    return _apply_overlap_unconditional(cks, overlapped_percent)


def naive_merge_with_images(texts, images, chunk_token_num=128, delimiter=DEFAULT_DELIMITER, overlapped_percent=0, strategy=MergeStrategy.OVER_CAP):
    """Split texts (with images) into chunks. Chunking contract: see ``merge_paragraphs`` (refs #17799)."""
    if not texts or len(texts) != len(images):
        return [], []

    # Parse the delimiter field once, via the canonical helper (#17383).
    # See ``naive_merge`` for the ``has_custom`` rationale.
    parsed_dels = parse_delimiter_field(delimiter)
    has_custom = has_wrapped_delimiter(delimiter)
    if has_custom:
        # Custom delimiters ignore chunk_token_num: each segment is its own chunk.
        custom_pattern = compile_delimiter_pattern(parsed_dels)
        cks, result_images = [], []
        for text, image in zip(texts, images):
            text_str = text[0] if isinstance(text, tuple) else text
            if text_str is None:
                text_str = ""
            text_str = normalize_text_newlines(text_str)
            text_pos = text[1] if isinstance(text, tuple) and len(text) > 1 else ""
            split_sec = re.split(r"(%s)" % custom_pattern, text_str) if custom_pattern else [text_str]
            for sub_sec in split_sec:
                if not sub_sec:
                    continue
                if custom_pattern and re.fullmatch(custom_pattern, sub_sec):
                    continue
                text_seg = "\n" + sub_sec
                local_pos = text_pos
                if num_tokens_from_string(text_seg) < 8:
                    local_pos = ""
                if local_pos and text_seg.find(local_pos) < 0:
                    text_seg += local_pos
                cks.append(text_seg)
                result_images.append(image)
        return cks, result_images

    # Default path: split every text on the delimiter into paragraphs (no
    # delimiter text) carrying its image, then group with the merge strategy.
    # Images of merged paragraphs are concatenated; no atom-split is performed.
    # As in ``naive_merge``, a small text is still split on the delimiter so
    # the boundary text never leaks into a chunk; only empty-delimiter skips.
    dels = compile_delimiter_pattern(parsed_dels)
    paragraphs = []  # list of (text, pos, image)
    for text, image in zip(texts, images):
        # if text is tuple, unpack it
        if isinstance(text, tuple):
            text_str = text[0] if text[0] is not None else ""
            text_pos = text[1] if len(text) > 1 else ""
        else:
            text_str = text or ""
            text_pos = ""
        text_str = normalize_text_newlines(text_str)
        if not dels:
            paragraphs.append(("\n" + text_str, text_pos, image))
            continue
        for sub_sec in re.split(r"(%s)" % dels, text_str, flags=re.DOTALL):
            if not sub_sec or re.fullmatch(dels, sub_sec):
                continue
            paragraphs.append(("\n" + sub_sec, text_pos, image))

    groups = _merge_paragraph_groups([p[0] for p in paragraphs], chunk_token_num, strategy, num_tokens_from_string, overlapped_percent)
    cks, result_images = [], []
    for g in groups:
        text, image = _reconstruct_image_chunk(paragraphs, g)
        cks.append(text)
        result_images.append(image)
    logging.debug("naive_merge_with_images: %d texts -> %d chunks (delimiter=%r)", len(texts), len(cks), delimiter)
    return _apply_overlap_unconditional(cks, overlapped_percent), result_images


def docx_question_level(p, bull=-1):
    txt = re.sub(r"\u3000", " ", p.text).strip()
    if hasattr(p.style, "name") and p.style.name and p.style.name.startswith("Heading"):
        # Heading styles are usually "Heading N", but the base "Heading" style,
        # custom "Heading"-prefixed styles, or "HeadingN" (no space) have no
        # space-separated trailing integer. Extract the level digits safely and
        # fall back to the top heading level instead of raising ValueError (#16163).
        m = re.search(r"\d+", p.style.name)
        return (int(m.group()) if m else 1), txt
    else:
        if bull < 0:
            return 0, txt
        for j, title in enumerate(BULLET_PATTERN[bull]):
            if re.match(title, txt):
                return j + 1, txt
    return len(BULLET_PATTERN[bull]) + 1, txt


def concat_img(img1, img2):
    from rag.utils.lazy_image import LazyImage, ensure_pil_image

    # Same image must not stack with itself (the LazyImage branch would otherwise
    # concatenate its blob list); mirrors the PIL branch's same-reference guard.
    if img1 is img2:
        return img1

    if (img1 is None or isinstance(img1, LazyImage)) and (img2 is None or isinstance(img2, LazyImage)):
        if img1 and not img2:
            return img1
        if not img1 and img2:
            return img2
        if not img1 and not img2:
            return None
        return LazyImage.merge(img1, img2)

    img1 = ensure_pil_image(img1) or img1
    img2 = ensure_pil_image(img2) or img2
    if img1 and not img2:
        return img1
    if not img1 and img2:
        return img2
    if not img1 and not img2:
        return None

    if img1 is img2:
        return img1

    if isinstance(img1, Image.Image) and isinstance(img2, Image.Image):
        pixel_data1 = img1.tobytes()
        pixel_data2 = img2.tobytes()
        if pixel_data1 == pixel_data2:
            return img1

    width1, height1 = img1.size
    width2, height2 = img2.size

    new_width = max(width1, width2)
    new_height = height1 + height2
    new_image = Image.new("RGB", (new_width, new_height))

    new_image.paste(img1, (0, 0))
    new_image.paste(img2, (0, height1))
    return new_image


def _build_cks(sections, delimiter):
    cks = []
    tables = []
    images = []

    # Parse the delimiter field once, via the canonical helper (#17383).
    # Split on every parsed delimiter (bare and wrapped). `has_custom`
    # only controls whether _merge_cks bypasses chunk_token_num (wrapped
    # token present in the original field).
    parsed_dels = parse_delimiter_field(delimiter)
    has_custom = has_wrapped_delimiter(delimiter)
    split_pattern = compile_delimiter_pattern(parsed_dels)
    pattern = r"(%s)" % split_pattern if split_pattern else ""

    seg = ""
    for text, image, table in sections:
        # normalize text: ensure string and prepend newline for continuity
        if not text:
            text = ""
        else:
            text = "\n" + normalize_text_newlines(str(text))

        if table:
            # table chunk
            ck_text = text + str(table)
            idx = len(cks)
            cks.append(
                {
                    "text": ck_text,
                    "image": image,
                    "ck_type": "table",
                    "tk_nums": num_tokens_from_string(ck_text),
                }
            )
            tables.append(idx)
            continue

        if image:
            # image chunk (text kept as-is for context)
            idx = len(cks)
            cks.append(
                {
                    "text": text,
                    "image": image,
                    "ck_type": "image",
                    "tk_nums": num_tokens_from_string(text),
                }
            )
            images.append(idx)
            continue

        # pure text chunk(s) — split on every parsed delimiter when present
        if split_pattern:
            split_sec = re.split(pattern, text)
            for sub_sec in split_sec:
                if not sub_sec:
                    continue

                # ① matched delimiter (exact capture; do not strip — wrapped
                # whitespace delimiters such as `` ` ` `` or `\n` must match here)
                if re.fullmatch(split_pattern, sub_sec):
                    if seg and seg.strip():
                        s = seg.strip()
                        cks.append(
                            {
                                "text": s,
                                "image": None,
                                "ck_type": "text",
                                "tk_nums": num_tokens_from_string(s),
                            }
                        )
                    seg = ""
                    continue

                # ② empty or whitespace-only ordinary segment → flush current buffer
                if not sub_sec.strip():
                    if seg and seg.strip():
                        s = seg.strip()
                        cks.append(
                            {
                                "text": s,
                                "image": None,
                                "ck_type": "text",
                                "tk_nums": num_tokens_from_string(s),
                            }
                        )
                    seg = ""
                    continue

                # ③ normal text content → accumulate
                seg += sub_sec
        else:
            if text and text.strip():
                t = text.strip()
                cks.append(
                    {
                        "text": t,
                        "image": None,
                        "ck_type": "text",
                        "tk_nums": num_tokens_from_string(t),
                    }
                )

    # final flush after loop (only when delimiters were used for splitting)
    if split_pattern and seg and seg.strip():
        s = seg.strip()
        cks.append(
            {
                "text": s,
                "image": None,
                "ck_type": "text",
                "tk_nums": num_tokens_from_string(s),
            }
        )

    return cks, tables, images, has_custom


def _add_context(cks, idx, context_size):
    if cks[idx]["ck_type"] not in ("image", "table"):
        return

    prev = idx - 1
    after = idx + 1
    remain_above = context_size
    remain_below = context_size

    cks[idx]["context_above"] = ""
    cks[idx]["context_below"] = ""

    split_pat = r"([。!?？；！\n]|\. )"

    picked_above = []
    picked_below = []

    def take_sentences_from_end(cnt, need_tokens):
        txts = re.split(split_pat, cnt, flags=re.DOTALL)
        sents = []
        for j in range(0, len(txts), 2):
            sents.append(txts[j] + (txts[j + 1] if j + 1 < len(txts) else ""))
        acc = ""
        for s in reversed(sents):
            acc = s + acc
            if num_tokens_from_string(acc) >= need_tokens:
                break
        return acc

    def take_sentences_from_start(cnt, need_tokens):
        txts = re.split(split_pat, cnt, flags=re.DOTALL)
        acc = ""
        for j in range(0, len(txts), 2):
            acc += txts[j] + (txts[j + 1] if j + 1 < len(txts) else "")
            if num_tokens_from_string(acc) >= need_tokens:
                break
        return acc

    # above
    parts_above = []
    while prev >= 0 and remain_above > 0:
        if cks[prev]["ck_type"] == "text":
            tk = cks[prev]["tk_nums"]
            if tk >= remain_above:
                piece = take_sentences_from_end(cks[prev]["text"], remain_above)
                parts_above.insert(0, piece)
                picked_above.append((prev, "tail", remain_above, tk, piece[:80]))
                remain_above = 0
                break
            else:
                parts_above.insert(0, cks[prev]["text"])
                picked_above.append((prev, "full", remain_above, tk, (cks[prev]["text"] or "")[:80]))
                remain_above -= tk
        prev -= 1

    # below
    parts_below = []
    while after < len(cks) and remain_below > 0:
        if cks[after]["ck_type"] == "text":
            tk = cks[after]["tk_nums"]
            if tk >= remain_below:
                piece = take_sentences_from_start(cks[after]["text"], remain_below)
                parts_below.append(piece)
                picked_below.append((after, "head", remain_below, tk, piece[:80]))
                remain_below = 0
                break
            else:
                parts_below.append(cks[after]["text"])
                picked_below.append((after, "full", remain_below, tk, (cks[after]["text"] or "")[:80]))
                remain_below -= tk
        after += 1

    cks[idx]["context_above"] = "".join(parts_above) if parts_above else ""
    cks[idx]["context_below"] = "".join(parts_below) if parts_below else ""


def _merge_cks(cks, chunk_token_num, has_custom):
    merged = []
    image_idxs = []
    prev_text_ck = -1

    for i in range(len(cks)):
        ck_type = cks[i]["ck_type"]

        if ck_type != "text":
            merged.append(cks[i])
            if ck_type == "image":
                image_idxs.append(len(merged) - 1)
            continue

        if prev_text_ck < 0 or merged[prev_text_ck]["tk_nums"] >= chunk_token_num or has_custom:
            merged.append(cks[i])
            prev_text_ck = len(merged) - 1
            continue

        merged[prev_text_ck]["text"] = (merged[prev_text_ck].get("text") or "") + (cks[i].get("text") or "")
        merged[prev_text_ck]["tk_nums"] = merged[prev_text_ck].get("tk_nums", 0) + cks[i].get("tk_nums", 0)

    return merged, image_idxs


def naive_merge_docx(
    sections,
    chunk_token_num=128,
    delimiter=DEFAULT_DELIMITER,
    table_context_size=0,
    image_context_size=0,
):
    if not sections:
        return [], []

    cks, tables, images, has_custom = _build_cks(sections, delimiter)

    if table_context_size > 0:
        for i in tables:
            _add_context(cks, i, table_context_size)

    if image_context_size > 0:
        for i in images:
            _add_context(cks, i, image_context_size)

    merged_cks, merged_image_idx = _merge_cks(cks, chunk_token_num, has_custom)

    return merged_cks, merged_image_idx


def extract_between(text: str, start_tag: str, end_tag: str) -> list[str]:
    pattern = re.escape(start_tag) + r"(.*?)" + re.escape(end_tag)
    return re.findall(pattern, text, flags=re.DOTALL)


class Node:
    def __init__(self, level, depth=-1, texts=None):
        self.level = level
        self.depth = depth
        self.texts = texts or []
        self.children = []

    def add_child(self, child_node):
        self.children.append(child_node)

    def get_children(self):
        return self.children

    def get_level(self):
        return self.level

    def get_texts(self):
        return self.texts

    def set_texts(self, texts):
        self.texts = texts

    def add_text(self, text):
        self.texts.append(text)

    def clear_text(self):
        self.texts = []

    def __repr__(self):
        return f"Node(level={self.level}, texts={self.texts}, children={len(self.children)})"

    def build_tree(self, lines):
        stack = [self]
        for level, text in lines:
            if self.depth != -1 and level > self.depth:
                # Beyond target depth: merge content into the current leaf instead of creating deeper nodes
                stack[-1].add_text(text)
                continue

            # Move up until we find the proper parent whose level is strictly smaller than current
            while len(stack) > 1 and level <= stack[-1].get_level():
                stack.pop()

            node = Node(level=level, texts=[text])
            # Attach as child of current parent and descend
            stack[-1].add_child(node)
            stack.append(node)

        return self

    def get_tree(self):
        tree_list = []
        self._dfs(self, tree_list, [])
        return tree_list

    def _dfs(self, node, tree_list, titles):
        level = node.get_level()
        texts = node.get_texts()
        child = node.get_children()

        if level == 0 and texts:
            tree_list.append("\n".join(titles + texts))

        # Titles within configured depth are accumulated into the current path
        if 1 <= level <= self.depth:
            path_titles = titles + texts
        else:
            path_titles = titles

        # Body outside the depth limit becomes its own chunk under the current title path
        if level > self.depth and texts:
            tree_list.append("\n".join(path_titles + texts))

        # A leaf title within depth emits its title path as a chunk (header-only section)
        elif not child and (1 <= level <= self.depth):
            tree_list.append("\n".join(path_titles))

        # Recurse into children with the updated title path
        for c in child:
            self._dfs(c, tree_list, path_titles)
