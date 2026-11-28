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
"""R-10 (residual of invariant 254): a symbol-map directory that cannot be listed is a failed listing, never
"no map". ``Path.glob`` answered [] for an unreadable directory. Record:
docs/develop/audits/prodbug_round4_20261025/r10_symbol_map_listing_20261128.md."""

import json
import logging
import os
from pathlib import Path

import pytest

from rag.utils import symbol_lexicon
from rag.utils.symbol_lexicon import list_symbol_map_files

_REAL_SCANDIR = os.scandir


def _unreadable(monkeypatch, *directories):
    real = _REAL_SCANDIR
    denied = {Path(d) for d in directories}

    def _scandir(path="."):
        if Path(path) in denied:
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", _scandir)


def _map(directory: Path, name: str):
    directory.mkdir(parents=True, exist_ok=True)
    payload = {"symbol_to_name": {"§": f"{name}_concept"}, "name_to_symbol": {f"{name}_concept": "§"}}
    (directory / f"{name}.json").write_text(json.dumps(payload))


def test_healthy_listing_equals_the_sorted_glob(tmp_path):
    for name in ("b.json", "a.json", ".hidden.json", "notes.txt", "c.JSON", "x.json.bak"):
        (tmp_path / name).write_text("{}")
    (tmp_path / "dir.json").mkdir()
    assert list_symbol_map_files(tmp_path) == sorted(tmp_path.glob("*.json"))


def test_missing_directory_has_no_maps(tmp_path):
    assert list_symbol_map_files(tmp_path / "absent") == []


def test_unreadable_directory_raises(monkeypatch, tmp_path):
    _map(tmp_path, "tcm")
    _unreadable(monkeypatch, tmp_path)
    with pytest.raises(PermissionError):
        list_symbol_map_files(tmp_path)


@pytest.fixture
def lexicon_dirs(monkeypatch, tmp_path):
    bundled, extra = tmp_path / "bundled", tmp_path / "extra"
    _map(bundled, "tcm")
    _map(extra, "music")
    monkeypatch.setattr(symbol_lexicon, "_default_symbol_map_dir", lambda: bundled)
    monkeypatch.setenv("RAGFLOW_SYMBOL_MAP_PATHS", str(extra))
    symbol_lexicon.get_symbol_lexicon.cache_clear()
    yield bundled, extra
    symbol_lexicon.get_symbol_lexicon.cache_clear()


def test_healthy_lexicon_is_cached_and_complete(lexicon_dirs):
    first = symbol_lexicon.get_symbol_lexicon()
    assert first.listing_errors == []
    assert {"tcm", "music"} <= set(first.known_domains)
    assert symbol_lexicon.get_symbol_lexicon() is first


@pytest.mark.parametrize("which", [0, 1], ids=["bundled_dir", "configured_dir"])
def test_failed_listing_is_recorded_and_logged(lexicon_dirs, monkeypatch, caplog, which):
    denied = lexicon_dirs[which]
    _unreadable(monkeypatch, denied)
    with caplog.at_level(logging.ERROR):
        broken = symbol_lexicon.get_symbol_lexicon()
    assert len(broken.listing_errors) == 1 and str(denied) in broken.listing_errors[0]
    assert any(str(denied) in r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR)
    # The other directory still loads (the chat path keeps its maps), and the record stays with the cached lexicon.
    assert ({"tcm", "music"} - {("tcm", "music")[which]}) <= set(broken.known_domains)
    assert symbol_lexicon.get_symbol_lexicon() is broken


def test_configured_symlink_loop_is_a_failed_listing_not_an_absent_map(lexicon_dirs, monkeypatch, tmp_path):
    loop = tmp_path / "loop"
    loop.symlink_to(loop)
    assert loop.is_dir() is False  # what the old probe read as "not a map directory"
    monkeypatch.setenv("RAGFLOW_SYMBOL_MAP_PATHS", str(loop))
    lexicon = symbol_lexicon.get_symbol_lexicon()
    assert len(lexicon.listing_errors) == 1 and str(loop) in lexicon.listing_errors[0]
    assert "tcm" in lexicon.known_domains


def test_configured_missing_path_is_a_failed_listing(lexicon_dirs, monkeypatch, tmp_path):
    monkeypatch.setenv("RAGFLOW_SYMBOL_MAP_PATHS", str(tmp_path / "absent"))
    lexicon = symbol_lexicon.get_symbol_lexicon()
    assert len(lexicon.listing_errors) == 1 and "absent" in lexicon.listing_errors[0]


def test_configured_path_under_a_file_is_a_failed_listing_not_a_map_file(lexicon_dirs, monkeypatch, tmp_path):
    """Sol code r2: ENOTDIR from a parent component is not "one map file named directly"."""
    (tmp_path / "current").write_text("not a directory")
    monkeypatch.setenv("RAGFLOW_SYMBOL_MAP_PATHS", str(tmp_path / "current" / "maps"))
    lexicon = symbol_lexicon.get_symbol_lexicon()
    assert len(lexicon.listing_errors) == 1 and "current" in lexicon.listing_errors[0]


def test_configured_map_file_still_loads(lexicon_dirs, monkeypatch):
    _, extra = lexicon_dirs
    monkeypatch.setenv("RAGFLOW_SYMBOL_MAP_PATHS", str(extra / "music.json"))
    lexicon = symbol_lexicon.get_symbol_lexicon()
    assert lexicon.listing_errors == [] and {"tcm", "music"} <= set(lexicon.known_domains)
