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

import os
from enum import Enum, IntEnum
from enum import StrEnum

SERVICE_CONF = "service_conf.yaml"
RAG_FLOW_SERVICE_NAME = "ragflow"
SANDBOX_ARTIFACT_BUCKET = os.environ.get("SANDBOX_ARTIFACT_BUCKET", "sandbox-artifacts")
SANDBOX_ARTIFACT_EXPIRE_DAYS = int(os.environ.get("SANDBOX_ARTIFACT_EXPIRE_DAYS", "7"))


class CustomEnum(Enum):
    @classmethod
    def valid(cls, value):
        try:
            cls(value)
            return True
        except BaseException:
            return False

    @classmethod
    def values(cls):
        return [member.value for member in cls.__members__.values()]

    @classmethod
    def names(cls):
        return [member.name for member in cls.__members__.values()]


class RetCode(IntEnum, CustomEnum):
    SUCCESS = 0
    NOT_EFFECTIVE = 10
    EXCEPTION_ERROR = 100
    ARGUMENT_ERROR = 101
    DATA_ERROR = 102
    OPERATING_ERROR = 103
    CONNECTION_ERROR = 105
    RUNNING = 106
    PERMISSION_ERROR = 108
    AUTHENTICATION_ERROR = 109
    BAD_REQUEST = 400
    UNAUTHORIZED = 401
    SERVER_ERROR = 500
    FORBIDDEN = 403
    NOT_FOUND = 404
    CONFLICT = 409


class StatusEnum(Enum):
    VALID = "1"
    INVALID = "0"


class ActiveStatusEnum(Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    UNSUPPORTED = "unsupported"


class ModelVerifyStatusEnum(Enum):
    SUCCESS = "success"
    FAIL = "fail"
    UNKNOWN = "unknown"


class ActiveEnum(Enum):
    ACTIVE = "1"
    INACTIVE = "0"


class LLMType(StrEnum):
    CHAT = "chat"
    EMBEDDING = "embedding"
    VISION_RETRIEVAL = "vision_retrieval"
    VISION_RERANK = "vision_rerank"
    # Keep the persisted legacy names addressable while the 0.27 model APIs
    # expose their canonical ASR/VISION equivalents.
    SPEECH2TEXT = "speech2text"
    IMAGE2TEXT = "image2text"
    ASR = "asr"
    VISION = "vision"
    RERANK = "rerank"
    TTS = "tts"
    OCR = "ocr"


class ModelTypeBinary(Enum):
    CHAT = 0b0000001  # 1 << 0 = 1
    EMBEDDING = 0b0000010  # 1 << 1 = 2
    ASR = 0b0000100  # 1 << 2 = 4
    VISION = 0b0001000  # 1 << 3 = 8
    RERANK = 0b0010000  # 1 << 4 = 16
    TTS = 0b0100000  # 1 << 5 = 32
    OCR = 0b1000000  # 1 << 6 = 64
    VISION_RETRIEVAL = 0b10000000  # 1 << 7 = 128
    VISION_RERANK = 0b100000000  # 1 << 8 = 256


class TaskStatus(StrEnum):
    UNSTART = "0"
    RUNNING = "1"
    CANCEL = "2"
    DONE = "3"
    FAIL = "4"
    SCHEDULE = "5"


VALID_TASK_STATUS = {TaskStatus.UNSTART, TaskStatus.RUNNING, TaskStatus.CANCEL, TaskStatus.DONE, TaskStatus.FAIL, TaskStatus.SCHEDULE}


class ConnectorTaskType(StrEnum):
    SYNC = "sync"
    PRUNE = "prune"


class ParserType(StrEnum):
    PRESENTATION = "presentation"
    LAWS = "laws"
    MANUAL = "manual"
    PAPER = "paper"
    RESUME = "resume"
    BOOK = "book"
    QA = "qa"
    TABLE = "table"
    NAIVE = "naive"
    PICTURE = "picture"
    ONE = "one"
    AUDIO = "audio"
    EMAIL = "email"
    KG = "knowledge_graph"
    TAG = "tag"


class FileSource(StrEnum):
    LOCAL = ""
    KNOWLEDGEBASE = "knowledgebase"
    RSS = "rss"
    SITEMAP = "sitemap"
    S3 = "s3"
    NOTION = "notion"
    REST_API = "rest_api"
    XQUIK = "xquik"
    DISCORD = "discord"
    CONFLUENCE = "confluence"
    GMAIL = "gmail"
    GOOGLE_DRIVE = "google_drive"
    JIRA = "jira"
    SHAREPOINT = "sharepoint"
    SLACK = "slack"
    TEAMS = "teams"
    WEBDAV = "webdav"
    MOODLE = "moodle"
    DROPBOX = "dropbox"
    BOX = "box"
    R2 = "r2"
    OCI_STORAGE = "oci_storage"
    GOOGLE_CLOUD_STORAGE = "google_cloud_storage"
    AIRTABLE = "airtable"
    ASANA = "asana"
    GITHUB = "github"
    GITLAB = "gitlab"
    IMAP = "imap"
    BITBUCKET = "bitbucket"
    AZURE_DEVOPS = "azure_devops"
    ZENDESK = "zendesk"
    SEAFILE = "seafile"
    MYSQL = "mysql"
    POSTGRESQL = "postgresql"
    BIGQUERY = "bigquery"
    DINGTALK_AI_TABLE = "dingtalk_ai_table"
    ONEDRIVE = "onedrive"
    OUTLOOK = "outlook"
    SALESFORCE = "salesforce"
    AZURE_BLOB = "azure_blob"


class PipelineTaskType(StrEnum):
    PARSE = "Parse"
    DOWNLOAD = "Download"
    RAPTOR = "RAPTOR"
    GRAPH_RAG = "GraphRAG"
    MINDMAP = "Mindmap"
    MEMORY = "Memory"
    # Member name kept as ARTIFACT for back-compat; value is "Wiki" so the
    # runtime task_type (``.lower()`` == "wiki") matches the wiki index/task type.
    ARTIFACT = "Wiki"
    SKILL = "Skill"
    # KB-wide structure-graph merge tasks (run_structure_merge, invariant 230).
    STRUCTURE_GRAPH = "StructureGraph"
    STRUCTURE_MINDMAP = "StructureMindmap"
    TIMELINE = "Timeline"
    SESSION_GRAPH = "SessionGraph"
    SESSION_ESSENCE = "SessionEssence"
    STRUCTURE = "Structure"
    # Additive tier1 artifact-GROUP enrichment (custom parent-child), see
    # docs/develop/vision_rag_enrichment_rfc_DRAFT.md. Distinct display value;
    # the runtime wire literal is ``ARTIFACT_ENRICHMENT_TASK_TYPE`` below (do NOT
    # derive it from ``.lower()`` — that would drop the underscore).
    ARTIFACT_ENRICHMENT = "ArtifactEnrichment"


# Runtime task_type wire literal for the enrichment task. Mapped to
# ``PipelineTaskType.ARTIFACT_ENRICHMENT`` in ``TASK_TYPE_TO_PIPELINE_TASK_TYPE``
# (task_executor.py). Never reuse "artifact" (that canonicalizes to "wiki").
ARTIFACT_ENRICHMENT_TASK_TYPE = "artifact_enrichment"

# Bumped whenever the enrichment discovery/writer OUTPUT changes so an already-
# stamped doc re-enriches (the settle skip-queue compares the stored version to
# this). "1" = 3b-2/3b-3 stub (discovery only, no points). "2" = 5c-2 (ordinary
# GROUP points, native-text docs). "3" = 5d (vision-authoritative GROUPs, F1 late
# pool). "4" = caption_visual abstain candidate (a labelled caption binds to its adjacent unlabelled
# figure/table via the residual-VLM lane — RFC §3c extension, vision_rag_enrichment_caption_figure_binding_DESIGN.md).
# "5" = per-chunk UNPLACED degradation (a chunk without ordinals no longer ungroups the whole doc;
# it is never a member and blocks adjacency across its page — vision_rag_grouping_doctype_aware_DESIGN.md).
# "6" = section groups (a heading run + its prose up to the next heading is one GROUP — invariant 156).
# "7" = a heading never paragraph-continues the text before it (a trailing comma merged two sections).
# Any future slice that changes enrichment OUTPUT bumps this again. A bump makes every enrolled doc
# version-stale so the KB resweep re-enriches it WITHOUT a reparse (tier-1 layer over existing tier0).
ARTIFACT_ENRICHMENT_ANALYSIS_VERSION = "7"

# Versions the §3c residual-VLM abstain lane (P2) SEPARATELY from the deterministic spine, so
# toggling that lane or changing its adjudicator model re-enriches ONLY the docs that use it — a
# doc with no VLM model selected keeps the plain ARTIFACT_ENRICHMENT_ANALYSIS_VERSION and is
# unaffected by VLM-version bumps. See rag.utils.vision_rag.expected_artifact_enrichment_version
# (the SSoT the §4 settle skip-queue AND the handler stamp both consult). Bump when the VLM
# lane's OUTPUT contract changes (prompt/parse/edge semantics). "1" = P2-2/P2-3 initial lane.
ARTIFACT_ENRICHMENT_VLM_VERSION = "1"

# Versions the P3 heading-prefix re-embed SEPARATELY, so toggling it on/off re-embeds (or rolls
# back) ONLY the docs that use it. Folded into expected_artifact_enrichment_version as an ".hp<v>"
# component when artifact_heading_prefix_enabled is on. Bump when the prefix's embed-text contract
# changes. "1" = P3b initial nearest-Docling-header prefix.
ARTIFACT_ENRICHMENT_HEADING_PREFIX_VERSION = "1"

# P4 ship default: whether artifact-group enrichment is ON for a KB/doc that has set NO explicit
# preference. FALSE = the current behaviour (enrichment is opt-in per dataset via the GUI toggle;
# existing KBs are unaffected). Flipping this to True defaults enrichment ON for every KB/doc that
# never chose — an OUTWARD-FACING rollout that re-enriches on the next parse. That flip is
# AUTH-gated: change it only with the operator's explicit go-ahead AFTER the P2-4b A/B clears
# (false-merge/false-split/coverage thresholds + a retrieval-regression check). An explicit doc- or
# KB-level `artifact_enrichment_enabled` (True OR False) always wins over this default.
ARTIFACT_ENRICHMENT_DEFAULT_ON = False

# Admission bound for the settle-poll enrichment RESWEEP (config-change backfill + failed-task
# retry). The resweep re-fires enrichment for DONE docs whose stored version != current expected;
# right after enabling enrichment on a large existing dataset that set can be the WHOLE dataset, so
# the poll enqueues at most this many NEW tasks per pass and drains the backlog over subsequent
# passes — keeping the hot settle loop cheap instead of flooding the queue with 10k tasks at once.
# In-flight docs are excluded, so the budget always advances to not-yet-queued docs. An infra
# admission limit, NOT a behavioural cap (every eligible doc is still processed, just paced).
ARTIFACT_ENRICHMENT_RESWEEP_BATCH = 100

# Per-run bound on the §3c residual-VLM lane's real model calls (a stored answer, a missing crop or a
# candidate under two members never reaches the model and never counts). 0 = unbounded. When the bound is reached the remaining misses
# are errors without a call: the run raises ResidualVlmLaneError, is not stamped, and the resweep
# re-asks only those misses (invariants 153e, 212). Set it only after a dry estimate of the
# candidate counts: a bound below a document's candidate count keeps that document unstamped.
ARTIFACT_ENRICHMENT_VLM_CALL_CAP = int(os.environ.get("ARTIFACT_ENRICHMENT_VLM_CALL_CAP", "0"))

# Least seconds between two in-stage progress heartbeats of an artifact enrichment run (invariant
# 215, RC-43). The cancel check and the lease renewal still run on every unit of work; only the
# task-row write is throttled, so a long stage shows it is alive without one DB write per unit.
ARTIFACT_ENRICHMENT_PROGRESS_INTERVAL_S = 30


VALID_PIPELINE_TASK_TYPES = {
    PipelineTaskType.PARSE,
    PipelineTaskType.DOWNLOAD,
    PipelineTaskType.RAPTOR,
    PipelineTaskType.GRAPH_RAG,
    PipelineTaskType.MINDMAP,
    PipelineTaskType.ARTIFACT,
    PipelineTaskType.SKILL,
    PipelineTaskType.STRUCTURE_GRAPH,
    PipelineTaskType.STRUCTURE_MINDMAP,
    PipelineTaskType.TIMELINE,
    PipelineTaskType.SESSION_GRAPH,
    PipelineTaskType.SESSION_ESSENCE,
    PipelineTaskType.STRUCTURE,
    PipelineTaskType.ARTIFACT_ENRICHMENT,
}


class MCPServerType(StrEnum):
    SSE = "sse"
    STREAMABLE_HTTP = "streamable-http"


VALID_MCP_SERVER_TYPES = {MCPServerType.SSE, MCPServerType.STREAMABLE_HTTP}


class Storage(Enum):
    MINIO = 1
    AZURE_SPN = 2
    AZURE_SAS = 3
    AWS_S3 = 4
    OSS = 5
    OPENDAL = 6
    GCS = 7


class MemoryType(Enum):
    RAW = 0b0001  # 1 << 0 = 1 (0b00000001)
    SEMANTIC = 0b0010  # 1 << 1 = 2 (0b00000010)
    EPISODIC = 0b0100  # 1 << 2 = 4 (0b00000100)
    PROCEDURAL = 0b1000  # 1 << 3 = 8 (0b00001000)


class MemoryStorageType(StrEnum):
    TABLE = "table"
    GRAPH = "graph"


class ForgettingPolicy(StrEnum):
    FIFO = "FIFO"


# environment
# ENV_STRONG_TEST_COUNT = "STRONG_TEST_COUNT"
# ENV_RAGFLOW_SECRET_KEY = "RAGFLOW_SECRET_KEY"
# ENV_REGISTER_ENABLED = "REGISTER_ENABLED"
# ENV_DOC_ENGINE = "DOC_ENGINE"
# ENV_SANDBOX_ENABLED = "SANDBOX_ENABLED"
# ENV_SANDBOX_HOST = "SANDBOX_HOST"
# ENV_MAX_CONTENT_LENGTH = "MAX_CONTENT_LENGTH"
# ENV_COMPONENT_EXEC_TIMEOUT = "COMPONENT_EXEC_TIMEOUT"
# ENV_TRINO_USE_TLS = "TRINO_USE_TLS"
# ENV_MAX_FILE_NUM_PER_USER = "MAX_FILE_NUM_PER_USER"
# ENV_MACOS = "MACOS"
# ENV_RAGFLOW_DEBUGPY_LISTEN = "RAGFLOW_DEBUGPY_LISTEN"
# ENV_WERKZEUG_RUN_MAIN = "WERKZEUG_RUN_MAIN"
# ENV_DISABLE_SDK = "DISABLE_SDK"
# ENV_ENABLE_TIMEOUT_ASSERTION = "ENABLE_TIMEOUT_ASSERTION"
# ENV_LOG_LEVELS = "LOG_LEVELS"
# ENV_TENSORRT_DLA_SVR = "TENSORRT_DLA_SVR"
# ENV_OCR_GPU_MEM_LIMIT_MB = "OCR_GPU_MEM_LIMIT_MB"
# ENV_OCR_ARENA_EXTEND_STRATEGY = "OCR_ARENA_EXTEND_STRATEGY"
# ENV_MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK = "MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK"
# ENV_MAX_MAX_CONCURRENT_CHATS = "MAX_CONCURRENT_CHATS"
# ENV_RAGFLOW_MCP_BASE_URL = "RAGFLOW_MCP_BASE_URL"
# ENV_RAGFLOW_MCP_HOST = "RAGFLOW_MCP_HOST"
# ENV_RAGFLOW_MCP_PORT = "RAGFLOW_MCP_PORT"
# ENV_RAGFLOW_MCP_LAUNCH_MODE = "RAGFLOW_MCP_LAUNCH_MODE"
# ENV_RAGFLOW_MCP_HOST_API_KEY = "RAGFLOW_MCP_HOST_API_KEY"
# ENV_MINERU_EXECUTABLE = "MINERU_EXECUTABLE"
# ENV_MINERU_APISERVER = "MINERU_APISERVER"
# ENV_MINERU_OUTPUT_DIR = "MINERU_OUTPUT_DIR"
# ENV_MINERU_BACKEND = "MINERU_BACKEND"
# ENV_MINERU_DELETE_OUTPUT = "MINERU_DELETE_OUTPUT"
# ENV_SOMARK_BASE_URL = "SOMARK_BASE_URL"
# ENV_SOMARK_API_KEY = "SOMARK_API_KEY"
# ENV_SOMARK_IMAGE_FORMAT = "SOMARK_IMAGE_FORMAT"
# ENV_SOMARK_FORMULA_FORMAT = "SOMARK_FORMULA_FORMAT"
# ENV_SOMARK_TABLE_FORMAT = "SOMARK_TABLE_FORMAT"
# ENV_SOMARK_CS_FORMAT = "SOMARK_CS_FORMAT"
# ENV_SOMARK_ENABLE_TEXT_CROSS_PAGE = "SOMARK_ENABLE_TEXT_CROSS_PAGE"
# ENV_SOMARK_ENABLE_TABLE_CROSS_PAGE = "SOMARK_ENABLE_TABLE_CROSS_PAGE"
# ENV_SOMARK_ENABLE_TITLE_LEVEL_RECOGNITION = "SOMARK_ENABLE_TITLE_LEVEL_RECOGNITION"
# ENV_SOMARK_ENABLE_INLINE_IMAGE = "SOMARK_ENABLE_INLINE_IMAGE"
# ENV_SOMARK_ENABLE_TABLE_IMAGE = "SOMARK_ENABLE_TABLE_IMAGE"
# ENV_SOMARK_ENABLE_IMAGE_UNDERSTANDING = "SOMARK_ENABLE_IMAGE_UNDERSTANDING"
# ENV_SOMARK_KEEP_HEADER_FOOTER = "SOMARK_KEEP_HEADER_FOOTER"
# ENV_DOCLING_SERVER_URL = "DOCLING_SERVER_URL"
# ENV_DOCLING_OUTPUT_DIR = "DOCLING_OUTPUT_DIR"
# ENV_DOCLING_DELETE_OUTPUT = "DOCLING_DELETE_OUTPUT"
# ENV_TCADP_OUTPUT_DIR = "TCADP_OUTPUT_DIR"
# ENV_LM_TIMEOUT_SECONDS = "LM_TIMEOUT_SECONDS"
# ENV_LLM_MAX_RETRIES = "LLM_MAX_RETRIES"
# ENV_LLM_BASE_DELAY = "LLM_BASE_DELAY"
# ENV_OLLAMA_KEEP_ALIVE = "OLLAMA_KEEP_ALIVE"
# ENV_DOC_BULK_SIZE = "DOC_BULK_SIZE"
# ENV_EMBEDDING_BATCH_SIZE = "EMBEDDING_BATCH_SIZE"
# ENV_MAX_CONCURRENT_TASKS = "MAX_CONCURRENT_TASKS"
# ENV_MAX_CONCURRENT_CHUNK_BUILDERS = "MAX_CONCURRENT_CHUNK_BUILDERS"
# ENV_MAX_CONCURRENT_MINIO = "MAX_CONCURRENT_MINIO"
# ENV_WORKER_HEARTBEAT_TIMEOUT = "WORKER_HEARTBEAT_TIMEOUT"
# ENV_TRACE_MALLOC_ENABLED = "TRACE_MALLOC_ENABLED"

PAGERANK_FLD = "pagerank_fea"
SVR_QUEUE_NAME = "te"
SVR_CONSUMER_GROUP_NAME = "rag_flow_svr_task_broker"
TAG_FLD = "tag_feas"

# Maximum page number used as "unlimited" sentinel value.
# Parsing layer (chunk/Pdf.__call__) uses MAXIMUM_PAGE_NUMBER.
# Task/DB layer (Task model) uses MAXIMUM_PAGE_NUMBER * 1000 to avoid collision with user-specified page ranges.
MAXIMUM_PAGE_NUMBER = 100000
MAXIMUM_TASK_PAGE_NUMBER = MAXIMUM_PAGE_NUMBER * 1000


MINERU_ENV_KEYS = ["MINERU_APISERVER", "MINERU_OUTPUT_DIR", "MINERU_BACKEND", "MINERU_SERVER_URL", "MINERU_DELETE_OUTPUT"]
MINERU_DEFAULT_CONFIG = {
    "MINERU_APISERVER": "",
    "MINERU_OUTPUT_DIR": "",
    "MINERU_BACKEND": "pipeline",
    "MINERU_SERVER_URL": "",
    "MINERU_DELETE_OUTPUT": 1,
}

PADDLEOCR_ENV_KEYS = ["PADDLEOCR_BASE_URL", "PADDLEOCR_API_URL", "PADDLEOCR_ACCESS_TOKEN", "PADDLEOCR_ALGORITHM"]
PADDLEOCR_DEFAULT_CONFIG = {
    "PADDLEOCR_BASE_URL": "",
    "PADDLEOCR_API_URL": "",
    "PADDLEOCR_ACCESS_TOKEN": None,
    "PADDLEOCR_ALGORITHM": "PaddleOCR-VL",
}

OPENDATALOADER_ENV_KEYS = ["OPENDATALOADER_APISERVER"]
OPENDATALOADER_DEFAULT_CONFIG = {
    "OPENDATALOADER_APISERVER": "",
}

SOMARK_ENV_KEYS = [
    "SOMARK_BASE_URL",
    "SOMARK_API_KEY",
    "SOMARK_IMAGE_FORMAT",
    "SOMARK_FORMULA_FORMAT",
    "SOMARK_TABLE_FORMAT",
    "SOMARK_CS_FORMAT",
    "SOMARK_ENABLE_TEXT_CROSS_PAGE",
    "SOMARK_ENABLE_TABLE_CROSS_PAGE",
    "SOMARK_ENABLE_TITLE_LEVEL_RECOGNITION",
    "SOMARK_ENABLE_INLINE_IMAGE",
    "SOMARK_ENABLE_TABLE_IMAGE",
    "SOMARK_ENABLE_IMAGE_UNDERSTANDING",
    "SOMARK_KEEP_HEADER_FOOTER",
]
SOMARK_DEFAULT_CONFIG = {
    "SOMARK_BASE_URL": "https://somark.cn/api/v1",
    "SOMARK_API_KEY": "",
    "SOMARK_IMAGE_FORMAT": "url",
    "SOMARK_FORMULA_FORMAT": "latex",
    "SOMARK_TABLE_FORMAT": "html",
    "SOMARK_CS_FORMAT": "image",
    "SOMARK_ENABLE_TEXT_CROSS_PAGE": 0,
    "SOMARK_ENABLE_TABLE_CROSS_PAGE": 0,
    "SOMARK_ENABLE_TITLE_LEVEL_RECOGNITION": 0,
    "SOMARK_ENABLE_INLINE_IMAGE": 1,
    "SOMARK_ENABLE_TABLE_IMAGE": 1,
    "SOMARK_ENABLE_IMAGE_UNDERSTANDING": 1,
    "SOMARK_KEEP_HEADER_FOOTER": 0,
}
MISTRAL_OCR_ENV_KEYS = [
    "MISTRAL_OCR_BASE_URL",
    "MISTRAL_OCR_API_KEY",
    "MISTRAL_OCR_TABLE_FORMAT",
    "MISTRAL_OCR_KEEP_HEADER_FOOTER",
]
MISTRAL_OCR_DEFAULT_CONFIG = {
    "MISTRAL_OCR_BASE_URL": "https://api.mistral.ai/v1",
    "MISTRAL_OCR_API_KEY": "",
    "MISTRAL_OCR_TABLE_FORMAT": "html",
    "MISTRAL_OCR_KEEP_HEADER_FOOTER": 0,
}
