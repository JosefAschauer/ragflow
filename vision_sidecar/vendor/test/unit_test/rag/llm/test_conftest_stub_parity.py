"""The conftest's bare-env fallback stub must track the real rag.llm exactly.

The stub's light constants are AST-extracted from rag/llm/__init__.py, so
they cannot drift by construction — this pin proves the extraction really
yields the same values the real module exposes (it runs where the real
import works, i.e. the container). A hand-written copy failed exactly this
way: its SupportedLiteLLMProvider lacked newer members → 17 standalone
failures (2026-07-17).
"""

import rag.llm as real_llm

from test.unit_test.rag.llm.conftest import _LIGHT_CONSTANTS, _light_namespace_from_source


def test_stub_light_constants_match_real_module():
    namespace = _light_namespace_from_source()

    stub_enum = namespace["SupportedLiteLLMProvider"]
    real_enum = real_llm.SupportedLiteLLMProvider
    assert {m.name: m.value for m in stub_enum} == {m.name: m.value for m in real_enum}

    for name in _LIGHT_CONSTANTS:
        stub_value = {str(k): v for k, v in namespace[name].items()}
        real_value = {str(k): v for k, v in getattr(real_llm, name).items()}
        assert stub_value == real_value, name
