// for the dataset list
// The data structures returned by the `datasets` interface and `/api/v1/datasets/{id}` are inconsistent.

import { IngestionTaskStatus, RunningStatus } from '@/constants/knowledge';
import { DataSourceKey } from '@/pages/user-setting/data-source/constant';
import { IngestionEventItem } from './ingestion';

export interface IConnector {
  id: string;
  name: string;
  status: RunningStatus;
  source: DataSourceKey;
  auto_parse?: '0' | '1';
}

export interface IDataset {
  avatar?: string;
  chunk_count: number;
  chunk_method: string;
  create_date: string;
  create_time: number;
  created_by: string;
  description?: string;
  document_count: number;
  embedding_model: string;
  embedding_model_name?: string;
  size?: number;
  graphrag_task_finish_at: string;
  graphrag_task_id: Nullable<string>;
  id: string;
  language: string;
  mindmap_task_finish_at: null;
  mindmap_task_id: Nullable<string>;
  name: string;
  nickname: string;
  pagerank: number;
  parser_config: Parserconfig;
  parser_id?: string;
  permission: string;
  pipeline_id: string;
  // Pinned dataflow canvas version (design section 5/C2). Absent or empty
  // means the dataset tracks the canvas latest version.
  pipeline_version_id?: string;
  // True when the pinned version is not the canvas latest (design D1/D2/D3).
  pipeline_version_outdated?: boolean;
  raptor_task_finish_at: string;
  raptor_task_id: string;
  similarity_threshold: number;
  status: string;
  tenant_avatar: string;
  tenant_embd_id: number;
  tenant_id: string;
  user_id?: string;
  operator_permission: number;
  token_num: number;
  update_date: string;
  update_time: number;
  // version is the dataset's own change sequence. Every recorded version — a
  // settings change, an upload, a parse, a chunk edit — advances it, and the
  // sidebar shows it beside "Updated".
  version?: number;
  keywords_similarity_weight: number;
  connectors: IConnector[];
  // Fork-profile datasets: the profile marker and the fork config the
  // settings form edits (chunk_method is then in the fork's vocabulary;
  // parser_config stays the upstream column).
  fork_profile?: string;
  fork_parser_config?: ForkParserConfig;
  // GET-only diagnostics. This must never be copied into parser_config or an
  // update request: the backend keeps parser_config strict and persistable.
  graphrag_effective_limits?: GraphRagEffectiveLimits;
}

export interface GraphRagEffectiveLimits {
  available: boolean;
  reason?: 'model_metadata_unavailable';
  context: GraphRagLimit & { registered: number; usable: number };
  completion_tokens: GraphRagLimit;
  prompt_tokens: GraphRagLimit;
  request_concurrency: GraphRagLimit;
  parallel_documents: GraphRagLimit;
  deployment_ceilings: {
    MAX_CONCURRENT_CHATS: number;
    MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK: number;
  };
  deployment_ceilings_scope: 'per_executor_process';
}

export interface GraphRagLimit {
  configured: number;
  mode: string;
  effective: number;
}

export type IDatasetFilter = {
  owner: Array<{
    id: string;
    label: string;
    count: number;
  }>;
};

interface Parserconfig {
  auto_keywords: number;
  auto_questions: number;
  children_delimiter: string;
  chunk_token_num: number;
  delimiter: string;
  from_page?: number;
  to_page?: number;
  image_context_size: number;
  layout_recognize: string;
  llm_id: string;
  metadata?: any;
  built_in_metadata?: Array<{ key: string; type: string }>;
  enable_metadata?: boolean;
  parent_child: Parentchild;
  table_context_size: number;
  tag_kb_ids?: string[];
  topn_tags: number;
  ocr?: {
    mode?: 'inherit' | 'auto' | 'explicit';
    languages?: string[];
    scan_policy?: 'auto' | 'force' | 'never';
  };
  enable_vision_rag?: boolean;
  // Artifact-group enrichment gate (RFC §9). Optional + no default: an unset gate
  // must round-trip as absent (never an explicit false) — see ParserConfig exclude_if.
  artifact_enrichment_enabled?: boolean;
  // §3c residual-VLM adjudicator model id (P2). A dedicated IMAGE2TEXT picker value —
  // the field IS the residual lane's gate (empty/unset ⇒ lane off) and requires
  // artifact_enrichment_enabled. Never the tenant default VLM.
  artifact_enrichment_vlm_model?: string;
  // P3 heading-prefix re-embed gate (RFC §10). Optional + no default — an unset gate round-trips
  // as absent (never explicit false). Independent of enrichment; off by default.
  artifact_heading_prefix_enabled?: boolean;
  vision_retrieval_id?: string;
  tenant_vision_retrieval_id?: string;
  vision_batch_size?: number;
  vision_page_dpi?: number;
  vision_use_toolkit?: boolean;
  vision_sparse_mode?: string;
  vision_sparse_model_id?: string;
  vision_quantization?: string;
  vision_token_pool?: string;
  vision_candidate_k?: number;
  vision_topk?: number;
  vision_sparse_topk?: number;
  vision_rrf_k?: number;
  vision_rrf_weights?: string;
  vision_answer_expansion?: boolean;
  vision_pool_strategy?: string;
  vision_pool_max_rows?: number;
  vision_autocrop?: boolean;
  vision_autocrop_threshold?: number;
  vision_search_stages?: number;
  vision_global_prefetch_k?: number;
  vision_score_threshold?: number;
  vision_iou_threshold?: number;
  vision_patch_percentile?: number;
  vision_patch_snap?: boolean;
}

// The fork config of a fork-profile dataset: the upstream parser config plus
// the RAPTOR and GraphRAG settings the fork parser keeps.
interface ForkParserConfig extends Parserconfig {
  graphrag?: Graphrag;
  raptor?: Raptor;
}

interface Raptor {
  clustering_method?: 'gmm' | 'ahc';
  max_cluster: number;
  max_token: number;
  prompt: string;
  random_seed: number;
  threshold: number;
  tree_builder?: 'raptor' | 'psi';
  use_raptor: boolean;
  ext?: { clustering_method: 'gmm' | 'ahc'; tree_builder: 'raptor' | 'psi' };
}

interface Parentchild {
  children_delimiter: string;
  use_parent_child: boolean;
}

interface Graphrag {
  batch_chunk_token_size?: number;
  entity_types: string[];
  method: string;
  use_graphrag: boolean;
  entity_extract_max_completion_tokens?: number;
  entity_extract_max_gleanings?: number;
  entity_extract_max_prompt_tokens?: number;
  entity_extract_max_requests_per_minute?: number;
  entity_extract_max_concurrent_requests?: number;
  entity_extract_max_parallel_documents?: number;
  entity_extract_context_window_tokens?: number;
  entity_extract_request_timeout_seconds?: number;
  entity_extract_stream?: boolean;
  entity_extract_system_prompt_prefix?: string;
  entity_extract_prompt_profile?: 'legacy' | 'compact';
  entity_extract_pre_admission_split_mode?: 'off' | 'dense';
  entity_extract_dense_source_token_budget?: number;
  entity_extract_description_consolidation_mode?: 'llm' | 'deterministic';
  provider_outage_timeout_seconds?: number;
  provider_probe_initial_seconds?: number;
  provider_probe_max_seconds?: number;
  provider_probe_timeout_seconds?: number;
  build_subgraph_idle_timeout_seconds?: number;
}

export interface IDatasetListResult {
  kbs: IDataset[];
  total: number;
}

// Types migrated from knowledge.ts

export interface IKnowledgeFileParserConfig {
  chunk_token_num: number;
  layout_recognize: boolean;
  pages: number[][];
}

export interface IKnowledgeFile {
  chunk_num: number;
  create_date: string;
  create_time: number;
  created_by: string;
  id: string;
  kb_id: string;
  location: string;
  name: string;
  parser_id: string;
  process_begin_at?: any;
  process_duration: number;
  progress: number; // parsing process
  progress_msg: string; // parsing log
  latest_ingestion_event?: IngestionEventItem | null;
  // Python backend only. The Go backend removed this field and reports
  // parsing state exclusively through ingestion_status.
  run?: RunningStatus; // parsing status
  ingestion_status?: IngestionTaskStatus;
  size: number;
  source_type: string;
  status: string; // enabled
  thumbnail?: any; // base64
  token_num: number;
  type: string;
  update_date: string;
  update_time: number;
  parser_config: IKnowledgeFileParserConfig;
  operator_permission?: number;
}

export interface ITenantInfo {
  name: string;
  parser_ids: string;
  role: string;
  tenant_id: string;
}

export type ChunkDocType = 'image' | 'table' | 'text';

export interface IChunk {
  available_int: number; // Whether to enable, 0: not enabled, 1: enabled
  chunk_id: string;
  // Version of the text shown: 0 for the parser's output, higher after edits.
  // Absent on editions that keep no chunk history.
  content_version?: number;
  content_with_weight: string;
  doc_id: string;
  doc_name: string;
  doc_type_kwd?: ChunkDocType;
  document_url?: string;
  image_id: string;
  important_kwd?: string[];
  question_kwd?: string[]; // keywords
  tag_kwd?: string[];
  positions: number[][];
  tag_feas?: Record<string, number>;
}

export interface ITestingChunk {
  id: string;
  content_ltks: string;
  content: string;
  document_id: string;
  document_keyword: string;
  image_id: string;
  important_keywords: any[];
  questions?: any[];
  dataset_id: string;
  similarity: number;
  term_similarity: number;
  vector_similarity: number;
  highlight: string;
  positions: number[][];
  doc_type_kwd: string;
}

export interface ITestingDocument {
  count: number;
  doc_id: string;
  doc_name: string;
}

export interface ITestingResult {
  chunks: ITestingChunk[];
  documents: ITestingDocument[];
  total: number;
  labels?: Record<string, number>;
}

export interface INextTestingResult {
  chunks: ITestingChunk[];
  doc_aggs: ITestingDocument[];
  total: number;
  labels?: Record<string, number>;
  isRuned?: boolean;
}

export type IRenameTag = { fromTag: string; toTag: string };

export interface IKnowledgeGraph {
  graph: Record<string, any>;
  mind_map: import('@antv/g6/lib/types').TreeData;
}

export interface IArtifact {
  slug: string;
  title: string;
  page_type?: string;
  summary?: string;
}

export interface IArtifactTopic {
  topic: string;
  title: string;
  slug: string;
  page_count?: number;
}

export interface IArtifactPage {
  slug: string;
  title: string;
  page_type: string;
  content_md_rendered: string;
  summary: string;
  entity_names: string[];
  outlinks: string[];
  related_kb_pages: string[];
  source_chunk_ids: string[];
  source_doc_ids: string[];
}

export interface IArtifactGraphEntity {
  slug: string;
  name: string;
  aliases: string[];
  description: string;
  type: string;
  weight: number;
  source_chunk_ids?: string[];
}

export interface IArtifactAlteration {
  removed: number;
  newly_uploaded: number;
  changed: number;
  removed_doc_ids: string[];
  newly_uploaded_doc_ids: string[];
  changed_doc_ids: string[];
  involved_doc_ids: string[];
  eligible_doc_ids: string[];
  retry_required?: boolean;
  retry_page_count?: number;
  retry_page_slugs?: string[];
}

export interface IArtifactGraphRelation {
  from: string;
  to: string;
  type?: string;
}

export interface IArtifactGraph {
  entities: IArtifactGraphEntity[];
  relations: IArtifactGraphRelation[];
  total_entities?: number;
  returned_entities?: number;
}

// Permission types for dataset configuration
export type DatasetTestingPermission = 'me' | 'team';
export type DatasetParsingPermission = 'me' | 'team';
