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
"""RC-357 U1 (pin 16 and the writer): the strict quantization reader R and the single-attempt writer.

R cells (design pin 16 plus plan S3): both vectors agree (int8 / binary / none) -> that mode; the vectors disagree ->
mismatch; an unknown config (product, a non-int8 scalar, a two-bit binary) -> mismatch; on_disk differs from the mode
-> mismatch; on_disk None with none -> none; 404 -> None; any other read error raises; a vector missing -> mismatch;
a collection-level config only -> unknown-collection-level; an explicit per-vector override over a collection-level
config -> the override's mode. Writer: one update_collection call, no existence pre-check, returns None, a raise
propagates (no retry)."""

from types import SimpleNamespace

import pytest
from qdrant_client import models

DENSE, LATE = "vision_dense", "vision_late"
INT8 = models.ScalarQuantization(scalar=models.ScalarQuantizationConfig(type=models.ScalarType.INT8, always_ram=True))
BINARY = models.BinaryQuantization(binary=models.BinaryQuantizationConfig(always_ram=True))
PRODUCT = models.ProductQuantization(product=models.ProductQuantizationConfig(compression=models.CompressionRatio.X16))


def _vec(quant=None, on_disk=None):
    return models.VectorParams(size=4, distance=models.Distance.COSINE, quantization_config=quant, on_disk=on_disk,
                               multivector_config=models.MultiVectorConfig(comparator=models.MultiVectorComparator.MAX_SIM))


def _info(dense, late, collection_quant=None):
    return SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(vectors={DENSE: dense, LATE: late}),
                                                  quantization_config=collection_quant))


def _conn(get_collection):
    from rag.utils.qdrant_conn import QdrantConnection

    conn = QdrantConnection.__new__(QdrantConnection)
    calls = []

    def _get(*args, **kwargs):
        calls.append((args, kwargs))
        return get_collection()

    conn.client = SimpleNamespace(get_collection=_get)
    conn.calls = calls
    return conn


def _state(info):
    return _conn(lambda: info).vision_quantization_state("ragflow_t_kb_vision")


@pytest.mark.parametrize("quant, on_disk, mode", [(INT8, True, "int8"), (BINARY, True, "binary"), (None, False, "none")],
                         ids=["int8", "binary", "none-explicit-false"])
def test_r_both_vectors_agree(quant, on_disk, mode):
    assert _state(_info(_vec(quant, on_disk), _vec(quant, on_disk))) == mode


def test_r_on_disk_none_with_none_reads_none():
    """sol r1 F5: a created `none` collection has on_disk=None; it means "not on disk"."""
    assert _state(_info(_vec(None, None), _vec(None, None))) == "none"


def test_r_the_vectors_disagree():
    assert _state(_info(_vec(INT8, True), _vec(BINARY, True))) == "mismatch"


@pytest.mark.parametrize("quant", [
    PRODUCT,
    models.BinaryQuantization(binary=models.BinaryQuantizationConfig(encoding=models.BinaryQuantizationEncoding.TWO_BITS)),
], ids=["product", "binary-two-bits"])
def test_r_an_unknown_config_is_a_mismatch(quant):
    assert _state(_info(_vec(quant, True), _vec(quant, True))) == "mismatch"


def test_r_fields_this_code_does_not_set_are_not_compared():
    """Control: quantile / always_ram differ from what the fork writes; the mode is still int8."""
    quant = models.ScalarQuantization(scalar=models.ScalarQuantizationConfig(type=models.ScalarType.INT8, quantile=0.9, always_ram=False))
    assert _state(_info(_vec(quant, True), _vec(quant, True))) == "int8"


def test_r_a_non_int8_scalar_is_a_mismatch():
    scalar = SimpleNamespace(scalar=SimpleNamespace(type="uint4"))
    assert _state(_info(_vec(None, True).model_copy(update={"quantization_config": scalar}),
                        _vec(None, True).model_copy(update={"quantization_config": scalar}))) == "mismatch"


@pytest.mark.parametrize("dense, late", [
    (_vec(INT8, False), _vec(INT8, False)),   # quantized but not on disk
    (_vec(None, True), _vec(None, True)),     # none but on disk
    (_vec(INT8, True), _vec(INT8, None)),     # one vector's on_disk differs
], ids=["int8-off-disk", "none-on-disk", "one-vector-off-disk"])
def test_r_on_disk_that_differs_from_the_mode_is_a_mismatch(dense, late):
    assert _state(_info(dense, late)) == "mismatch"


def test_r_a_missing_vision_vector_is_a_mismatch():
    info = SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(vectors={DENSE: _vec(INT8, True)}), quantization_config=None))
    assert _state(info) == "mismatch"


def test_r_404_is_absent():
    from qdrant_client.http.exceptions import UnexpectedResponse

    def _raise():
        raise UnexpectedResponse(status_code=404, reason_phrase="Not Found", content=b"", headers={})

    assert _conn(_raise).vision_quantization_state("ragflow_t_kb_vision") is None


@pytest.mark.parametrize("error", ["500", "network"])
def test_r_any_other_read_error_raises(error):
    from qdrant_client.http.exceptions import UnexpectedResponse

    def _raise():
        if error == "500":
            raise UnexpectedResponse(status_code=500, reason_phrase="x", content=b"", headers={})
        raise ConnectionError("qdrant down")

    with pytest.raises((UnexpectedResponse, ConnectionError)):
        _conn(_raise).vision_quantization_state("ragflow_t_kb_vision")


def test_r_reads_once_and_never_uses_index_exist():
    conn = _conn(lambda: _info(_vec(INT8, True), _vec(INT8, True)))
    conn.index_exist = lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("index_exist answers False on an error"))
    assert conn.vision_quantization_state("ragflow_t_kb_vision") == "int8"
    assert len(conn.calls) == 1


def test_r_a_collection_level_config_only_is_unknown_collection_level():
    """S3: a per-vector write cannot fix a collection-level config; C ends UNKNOWN on it."""
    assert _state(_info(_vec(None, True), _vec(None, True), collection_quant=INT8)) == "unknown-collection-level"


def test_r_an_explicit_override_over_a_collection_level_config_reads_the_override():
    assert _state(_info(_vec(BINARY, True), _vec(BINARY, True), collection_quant=INT8)) == "binary"


# --- the writer: single attempt, no pre-check, returns None -------------------------------------------------------

def _writer_conn(update):
    from rag.utils.qdrant_conn import QdrantConnection

    conn = QdrantConnection.__new__(QdrantConnection)
    conn.client = SimpleNamespace(update_collection=update)
    conn.index_exist = lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("no existence pre-check (C reads strictly)"))
    return conn


@pytest.mark.parametrize("mode, on_disk", [("int8", True), ("binary", True), ("none", False)])
def test_writer_one_call_no_precheck_returns_none(mode, on_disk):
    calls = []
    conn = _writer_conn(lambda **kw: calls.append(kw))
    assert conn.set_vision_quantization("ragflow_t_kb_vision", mode) is None
    assert len(calls) == 1
    vc = calls[0]["vectors_config"]
    assert set(vc) == {DENSE, LATE} and all(d.on_disk is on_disk for d in vc.values())


def test_writer_a_raise_propagates_after_one_attempt():
    calls = []

    def _update(**kw):
        calls.append(kw)
        raise ConnectionError("qdrant down")

    with pytest.raises(ConnectionError):
        _writer_conn(_update).set_vision_quantization("ragflow_t_kb_vision", "int8")
    assert len(calls) == 1
