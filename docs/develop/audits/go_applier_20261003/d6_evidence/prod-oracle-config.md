# Production configuration of the D6 oracles (read-only, rf-mysql-1 rag_flow, 2026-10-06)
Read with SELECT only (operator, 2026-10-06: read-only access to production is always permitted). The D6 record inferred these from points; this is the stored configuration.
```
id	kb_id	parser_id	create_date	update_date	process_begin_at	process_duration	chunk_num	run	progress
a01897d88c2011f183980f225967c07d	44a6b4348c2011f183980f225967c07d	naive	2026-07-30 14:11:58	2026-07-31 01:56:07	2026-07-30 14:34:44	40883.8	723	3	1
b30afb8817bd11f192c52fc662030096	a1da760e17bd11f192c52fc662030096	naive	2026-03-04 11:31:34	2026-03-09 15:45:25	2026-03-09 15:44:15	70.9342	44	3	1
```
```
*************************** 1. row ***************************
           id: a01897d88c2011f183980f225967c07d
parser_config: {"table_context_size": 0, "image_context_size": 0, "enable_vision_rag": true, "vision_retrieval_id": "jinaai/jina-embeddings-v4@default@HuggingFace", "tenant_vision_retrieval_id": null, "vision_sparse_mode": "sentence_transformers", "vision_sparse_model_id": "naver/splade-v3-distilbert", "vision_batch_size": 8, "vision_page_dpi": 144, "vision_candidate_k": 128, "vision_topk": 20, "vision_sparse_topk": 24, "vision_rrf_k": 60, "vision_rrf_weights": "0.25,0.10,0.65", "vision_answer_expansion": false, "layout_recognize": "DeepDOC", "chunk_token_num": 512, "delimiter": "\n", "auto_keywords": 0, "auto_questions": 0, "html4excel": false, "topn_tags": 3, "graphrag": {"use_graphrag": true, "entity_types": ["organization", "person", "geo", "event", "category"], "method": "light", "batch_chunk_token_size": 4096, "retry_attempts": 2, "retry_backoff_seconds": 2.0, "retry_backoff_max_seconds": 60.0, "build_subgraph_timeout_per_chunk_seconds": 300, "build_subgraph_min_timeout_seconds": 600, "merge_timeout_seconds": 180, "resolution_timeout_seconds": 1800, "community_timeout_seconds": 1800, "lock_acquire_timeout_seconds": 600}, "parent_child": {"use_parent_child": false, "children_delimiter": "\n"}, "children_delimiter": "", "llm_id": "qwen3.7-max@default@Tongyi-Qianwen", "vision_quantization": "int8", "vision_token_pool": "none"}
*************************** 2. row ***************************
           id: b30afb8817bd11f192c52fc662030096
parser_config: {"table_context_size":60,"image_context_size":60,"layout_recognize":"Docling","chunk_token_num":513,"delimiter":"\n","auto_keywords":0,"auto_questions":0,"html4excel":false,"topn_tags":3,"graphrag":{"use_graphrag":true,"entity_types":["organization","person","geo","event","category"],"method":"light"},"llm_id":"Qwen/Qwen3-VL-8B-Instruct-FP8___VLLM@default@VLLM","task_page_size":121,"enable_children":false,"children_delimiter":"","toc_extraction":true,"image_table_context_window":60,"mineru_parse_method":"auto","mineru_formula_enable":true,"mineru_table_enable":true,"mineru_lang":"English","entity_types":[],"pages":[[1,1024]],"metadata":[],"enable_metadata":false}
```
Tasks per document (page ranges, last update):
```
doc_id	tasks	first_from	last_to	span	first_done	last_done
a01897d88c2011f183980f225967c07d	59	0	708	12	2026-07-31 00:42:14	2026-07-31 01:56:07
b30afb8817bd11f192c52fc662030096	1	0	38	38	2026-03-09 15:45:25	2026-03-09 15:45:25
```
Production code revision: `ragflow_test` bind-mounts the `/home/jo/rf/ragflow_p1` working tree at `/ragflow-src`, so the indexing revision is the tree's state at those dates. Its reflog starts at a clone on 2026-09-03, so git cannot recover it.
