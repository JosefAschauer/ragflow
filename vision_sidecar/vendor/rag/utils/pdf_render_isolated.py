#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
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
"""Render PDF pages in an isolated child process.

pypdfium2 — the rasterizer behind pdfplumber's ``page.to_image`` and also
used internally by Docling — keeps process-global library state and is not
safe under concurrent use from multiple components in one process. When the
task executor renders vision pages while another task's Docling conversion
is rasterizing in the same process, pdfium's state can corrupt; from then on
every ``FPDF_LoadDocument`` in that process fails with
``Failed to load document (PDFium: Success)`` until the process restarts
(observed 2026-06-11, doc d1364529: 754/754 pages failed in-task while the
same PDF rendered cleanly in a fresh interpreter).

Rendering in a short-lived *spawned* child gives each render task a private
pdfium instance and leaves the parent's pdfium (Docling) state untouched.
This module is imported by the spawn child, so it must stay light: no
executor, settings, or model imports.
"""

from __future__ import annotations

import concurrent.futures
import multiprocessing
from io import BytesIO


def render_pdf_page_range(
    binary: bytes,
    from_page: int,
    to_page: int | None,
    dpi: int,
) -> tuple[list[tuple[int, bytes, str]], int, list[tuple[int, str]]]:
    """Child-side renderer. Returns (pages, attempted, failures).

    ``pages`` is ``[(1-based page_no, PNG bytes, extracted page text)]``;
    ``failures`` is ``[(1-based page_no, error string)]`` for pages that
    could not be rendered. Document-level open failures propagate as
    exceptions (the caller owns the fail-closed wrapping).
    """
    import pdfplumber

    rendered: list[tuple[int, bytes, str]] = []
    failures: list[tuple[int, str]] = []
    attempted = 0
    with pdfplumber.open(BytesIO(binary)) as pdf:
        start_page = max(0, int(from_page or 0))
        end_page = min(int(to_page or len(pdf.pages)), len(pdf.pages))
        for page_idx in range(start_page, end_page):
            attempted += 1
            try:
                page = pdf.pages[page_idx]
                # Keep pdfplumber's post-/Rotate raster. Do NOT extra-rotate
                # landscape pages here: region crops use this image with
                # parser position_int. Portrait-ifying for the encoder happens
                # later on a copy (upright_landscape_for_encoder).
                img = page.to_image(resolution=dpi, antialias=True).annotated
                page_text = page.extract_text() or ""
                buf = BytesIO()
                img.save(buf, format="PNG")
                rendered.append((page_idx + 1, buf.getvalue(), page_text))
            except Exception as e:
                failures.append((page_idx + 1, str(e)))
    return rendered, attempted, failures


def render_pdf_pages_isolated(
    binary: bytes,
    from_page: int,
    to_page: int | None,
    dpi: int,
) -> tuple[list[tuple[int, bytes, str]], int, list[tuple[int, str]]]:
    """Run :func:`render_pdf_page_range` in a spawned single-use child.

    ``spawn`` (not ``fork``) because the executor process carries threads,
    sockets, and possibly CUDA state that must not be inherited.
    """
    ctx = multiprocessing.get_context("spawn")
    with concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=ctx) as pool:
        return pool.submit(render_pdf_page_range, binary, from_page, to_page, dpi).result()
