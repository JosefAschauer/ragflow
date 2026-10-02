import math

from rag.utils.text_lexical import TextLexicalEncoder


def _weights(vector):
    return dict(zip(vector.indices, vector.values))


def test_symbol_surface_is_not_double_weighted_against_equivalent_alias():
    vector = TextLexicalEncoder.encode_query("alpha", [["alpha", "beta"]])
    weights = _weights(vector)
    alpha = TextLexicalEncoder._token_to_index("alpha")
    beta = TextLexicalEncoder._token_to_index("beta")

    assert weights[alpha] == weights[beta]


def test_aliases_are_deduplicated_across_structured_groups():
    once = TextLexicalEncoder.encode_query("alpha", [["alpha", "beta"]])
    repeated = TextLexicalEncoder.encode_query("alpha", [["alpha", "beta"], ["gamma", "BETA"]])

    assert _weights(repeated)[TextLexicalEncoder._token_to_index("beta")] == _weights(once)[TextLexicalEncoder._token_to_index("beta")]


def test_hash_dimensions_use_full_unsigned_uint32_range_deterministically():
    first = TextLexicalEncoder._token_to_index("木星")
    second = TextLexicalEncoder._token_to_index("木星")

    assert first == second
    assert 0 <= first <= 0xFFFFFFFF


def test_multi_token_alias_has_same_total_query_mass_as_single_token_alias():
    single = TextLexicalEncoder.encode_query("alpha", [["alpha", "beta"]])
    multi = TextLexicalEncoder.encode_query("alpha", [["alpha", "beta gamma"]])
    alpha_index = TextLexicalEncoder._token_to_index("alpha")

    single_alias_mass = sum(value for index, value in zip(single.indices, single.values) if index != alpha_index)
    multi_alias_mass = sum(value for index, value in zip(multi.indices, multi.values) if index != alpha_index)

    assert math.isclose(multi_alias_mass, single_alias_mass)


def test_alias_length_does_not_change_equivalent_sparse_document_score():
    single_query = _weights(TextLexicalEncoder.encode_query("", [["surface", "beta"]]))
    multi_query = _weights(TextLexicalEncoder.encode_query("", [["surface", "beta gamma"]]))
    single_doc = _weights(TextLexicalEncoder._encode_weighted_parts([("beta", 1.0)]))
    multi_doc = _weights(TextLexicalEncoder._encode_weighted_parts([("beta gamma", 1.0)]))

    single_score = sum(single_query.get(index, 0.0) * value for index, value in single_doc.items())
    multi_score = sum(multi_query.get(index, 0.0) * value for index, value in multi_doc.items())

    assert math.isclose(multi_score, single_score)
