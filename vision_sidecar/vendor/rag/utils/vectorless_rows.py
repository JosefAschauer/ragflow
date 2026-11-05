#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#

"""The closed set of vector-less rows (invariants 193 and 228).

Import-light on purpose: `rag.utils.text_lexical` and its migrator use it while settings initialise.
"""

# Exact (field, values) pairs. Each row is written with available_int=0 and never retrieved by similarity: its
# readers scan by kind (community reports are read as KG context by a filter scan). Qdrant needs a vector per point,
# so `QdrantConnection._make_point` gives such a row a zero dense vector, and `build_text_lexical_vector` gives it an
# empty lexical vector so it adds nothing to the collection's IDF statistics. Writers:
# - knowledge_graph_kwd: GraphRAG checkpoints (subgraph, graph), community reports (`extract_community`). The
#   structure merger's deletion markers (doc_deleted), build watermarks (kg_build_meta) and the dataset-graph meta
#   row (dataset_graph) have no writer since invariant 230; rows an older build stored stay readable and deletable.
# - compile_kwd: wiki map state and marker (`_wiki_commit_active_map_state`), Corpus2Skill nodes and tree
#   (`run_corpus2skill`), wiki state rows (refine failures, doc page sources, plan groups, MAP extracts, REDUCE
#   result, compilation plan, mode meta), the wiki page graph (`persist_wiki_page_graph`), the RAPTOR graph blob
#   and wiki commit content.
# Never add a whole namespace: a vector-less wiki page, canonical entity, draft or dataset entity is an embedding bug
# and must still be refused.
VECTORLESS_BOOKKEEPING_KINDS = (
    (
        "knowledge_graph_kwd",
        frozenset({"subgraph", "graph", "doc_deleted", "kg_build_meta", "dataset_graph", "community_report"}),
    ),
    (
        "compile_kwd",
        frozenset(
            {
                "wiki_map_state",
                "wiki_map_state_meta",
                "skill",
                "skill_all",
                "wiki_refine_failure",
                "wiki_doc_page_source",
                "wiki_plan_group",
                "wiki_map_extract",
                "wiki_reduce_result",
                "wiki_compilation_plan",
                "wiki_mode_meta",
                "wiki_entity",
                "wiki_relation",
                "raptor_graph",
                "wiki_commit_content",
            }
        ),
    ),
)


def is_vectorless_bookkeeping_row(payload: dict) -> bool:
    if not any(isinstance(payload.get(field), str) and payload[field] in values
               for field, values in VECTORLESS_BOOKKEEPING_KINDS):
        return False
    # Exactly the number 0. Retrieval excludes a row with `must_not Range(lt=1)`, which a missing value, None or a
    # string does not match, so such a row counts as available and must keep the vector guard.
    flag = payload.get("available_int", 1)
    return isinstance(flag, (int, float)) and not isinstance(flag, bool) and flag == 0
