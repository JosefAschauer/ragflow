package labdata

import (
	"os"
	"path/filepath"
	"testing"

	"ragflow/internal/entity"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

func readFile(path string) ([]byte, error) { return os.ReadFile(path) }

func cloneMap(in map[string]any) map[string]any {
	out := make(map[string]any, len(in))
	for k, v := range in {
		out[k] = v
	}
	return out
}

func writeTemp(t *testing.T, data []byte) string {
	t.Helper()
	path := filepath.Join(fastTempDir(t), "f.bin")
	if err := os.WriteFile(path, data, 0o644); err != nil {
		t.Fatal(err)
	}
	return path
}

// fastTempDir is a temp dir on tmpfs when one is available: the journal syncs
// every entry and the ledgers sync in batches, which is slow on the builder's
// throttled disk.
func fastTempDir(t *testing.T) string {
	t.Helper()
	if dir, err := os.MkdirTemp("/dev/shm", "labdata-"); err == nil {
		t.Cleanup(func() { os.RemoveAll(dir) })
		return dir
	}
	return t.TempDir()
}

// labSQLite is an in-memory lab schema (one connection, so one database).
func labSQLite(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open("file::memory:"), &gorm.Config{Logger: logger.Default.LogMode(logger.Silent)})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	t.Cleanup(func() { sqlDB.Close() })
	if err := db.AutoMigrate(&entity.User{}, &entity.Tenant{}, &entity.UserTenant{}, &entity.TenantModelProvider{}, &entity.TenantModelInstance{},
		&entity.TenantModel{}, &entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{},
		&entity.Document{}, &entity.File{}, &entity.File2Document{}, &entity.SystemSettings{}, &entity.IngestionTask{}, &entity.IngestionTaskLog{},
		&entity.PipelineOperationLog{}, &entity.Task{}); err != nil {
		t.Fatal(err)
	}
	return db
}

func row(values map[string]string, nulls ...string) Row {
	r := Row{}
	for k, v := range values {
		v := v
		r[k] = &v
	}
	for _, k := range nulls {
		r[k] = nil
	}
	return r
}

// Production-shaped fixture rows: every column of the production tables as
// measured on 2026-10-09 (information_schema.columns of rag_flow).
const (
	fixtureTenant = "18ae692a25c011f0b40b0242ac140007"
	fixtureKB     = "119fa2d4b2a511f181271de208d4ec14"
	fixtureDoc    = "591a391cb32c11f181271de208d4ec14"
	fixtureFlatKB = `{"layout_recognize":"DeepDOC","chunk_token_num":512,"delimiter":"\n","enable_vision_rag":true,"vision_retrieval_id":"jinaai/jina-embeddings-v4@default@HuggingFace","tenant_vision_retrieval_id":null,"vision_sparse_mode":"sentence_transformers","vision_sparse_model_id":"naver/splade-v3-distilbert","vision_quantization":"none","parent_child":{"use_parent_child":false,"children_delimiter":"\n"},"raptor":{"use_raptor":true},"graphrag":{"use_graphrag":false},"metadata":[],"visual_graph_enabled":false,"vision_rrf_weights":"0.25,0.10,0.65","llm_id":"xiaomi/mimo-v2.6-pro@openrouter@OpenRouter"}`
)

// The dataset-level tasks the fixture knowledgebase row names, as production's
// TCM row named them on 2026-10-09: a visual-graph task abandoned at 0.392398
// since 2026-08-01, a failed task, and a finished one.
const (
	fixtureVGTask        = "fefd8e2c8d9511f1a2b67dc5da5b98f6"
	fixtureRaptorTask    = "586a97c6879611f194af5bff0bba9abf"
	fixtureStructureTask = "7c2d9e40b2a511f181271de208d4ec14"
)

func fixtureTaskStates() map[string]TaskState {
	return map[string]TaskState{
		fixtureVGTask:        {Progress: "0.392398", UpdateTime: "1785607798002"},
		fixtureRaptorTask:    {Progress: "-1", UpdateTime: "1785192377852"},
		fixtureStructureTask: {Progress: "1", UpdateTime: "1789000000000"},
	}
}

func fixtureKnowledgebaseRow() Row {
	return row(map[string]string{
		"id": fixtureKB, "create_time": "1789000000000", "create_date": "2026-09-10 10:00:00", "update_time": "1789000000001", "update_date": "2026-09-10 10:00:01",
		"tenant_id": fixtureTenant, "name": "Psychology", "language": "English", "embd_id": "2c388462a7a111f19b903bcfa63b3c9b", "permission": "me",
		"created_by": fixtureTenant, "doc_num": "54", "token_num": "4950642", "chunk_num": "15956", "similarity_threshold": "0.2", "vector_similarity_weight": "0.3",
		"parser_id": "naive", "parser_config": fixtureFlatKB, "pagerank": "0", "status": "1", "tenant_embd_id": "2c388462a7a111f19b903bcfa63b3c9b",
		"raptor_task_id": fixtureRaptorTask, "visual_graph_task_id": fixtureVGTask, "structure_task_id": fixtureStructureTask, "vision_generation": "0",
	}, "avatar", "description", "pipeline_id", "graphrag_task_id", "graphrag_task_finish_at", "raptor_task_finish_at", "mindmap_task_id", "mindmap_task_finish_at",
		"wiki_task_id", "wiki_task_finish_at", "skill_task_id", "skill_task_finish_at", "structure_graph_task_id", "structure_graph_task_finish_at",
		"structure_mindmap_task_id", "structure_mindmap_task_finish_at", "timeline_task_id", "timeline_task_finish_at", "session_graph_task_id",
		"session_graph_task_finish_at", "session_essence_task_id", "session_essence_task_finish_at", "structure_task_finish_at")
}

func fixtureDocumentRow() Row {
	return row(map[string]string{
		"id": fixtureDoc, "create_time": "1789723100000", "create_date": "2026-09-18 07:05:00", "update_time": "1789723180000", "update_date": "2026-09-18 07:06:20",
		"thumbnail": "thumbnail_" + fixtureDoc + ".png", "kb_id": fixtureKB, "parser_id": "naive", "parser_config": `{"chunk_token_num": 512, "pages": [[1, 13]], "vision_sparse_mode": "off"}`,
		"source_type": "webdav/1b347a112bae11f1bc2395d41b044d0b", "type": "pdf", "created_by": fixtureTenant, "name": "Fromm, Erich/Das Unbewusste.epub",
		"location": "Fromm, Erich/Das Unbewusste (1197)/Das Unbewusste.epub", "size": "917588", "token_num": "17947", "chunk_num": "52", "progress": "1",
		"progress_msg": "\n09:19:38 Task has been received.", "process_begin_at": "2026-09-18 07:09:23", "process_duration": "550326", "meta_fields": `{"outline": []}`,
		"run": "3", "status": "1", "suffix": "epub", "content_hash": "f7632b9c71885ab516e3847e67db54b6", "artifact_enrichment_version": "2",
	}, "pipeline_id")
}

func fixtureTenantRow() Row {
	return row(map[string]string{
		"id": fixtureTenant, "create_time": "1746016742751", "create_date": "2025-04-30 12:39:02", "update_time": "1746016742751", "update_date": "2025-04-30 12:39:02",
		"name": "Joe's Kingdom", "llm_id": "xiaomi/mimo-v2.6-pro@openrouter@OpenRouter", "embd_id": "jinaai/jina-embeddings-v4@default@HuggingFace",
		"asr_id": "x", "img2txt_id": "x", "rerank_id": "jinaai/jina-reranker-m0@default@VLLM", "tts_id": "", "parser_ids": "naive:General", "credit": "512", "status": "1",
		"tenant_llm_id": "d04c6b8cb74a11f1a686d5e3b45f9440", "tenant_embd_id": "2c388462a7a111f19b903bcfa63b3c9b", "tenant_asr_id": "d", "tenant_img2txt_id": "d",
		"tenant_rerank_id": "2c38846ca7a111f19b903bcfa63b3c9b", "vision_retrieval_id": "jinaai/jina-embeddings-v4@default@HuggingFace",
		"tenant_vision_retrieval_id": "2c388462a7a111f19b903bcfa63b3c9b", "vision_rerank_id": "jinaai/jina-reranker-m0@default@VLLM", "tenant_vision_rerank_id": "2c38846ca7a111f19b903bcfa63b3c9b",
	}, "public_key", "tenant_tts_id", "ocr_id", "tenant_ocr_id")
}

func fixtureUserRow() Row {
	return row(map[string]string{"id": fixtureTenant, "nickname": "Joe", "create_time": "1746016742751", "create_date": "2025-04-30 12:39:02", "update_time": "1746016742751", "update_date": "2025-04-30 12:39:02"})
}

func fixtureUserTenantRow() Row {
	return row(map[string]string{"id": "18bd999025c011f0b40b0242ac140007", "create_time": "1746016742751", "create_date": "2025-04-30 12:39:02", "update_time": "1746016742751", "update_date": "2025-04-30 12:39:02",
		"user_id": fixtureTenant, "tenant_id": fixtureTenant, "role": "owner", "invited_by": fixtureTenant, "status": "1"})
}

func fixtureProviderRow() Row {
	return row(map[string]string{"id": "290df49c604311f184c8e1f56dd3f4e6", "create_time": "1", "create_date": "2026-01-01 00:00:00", "update_time": "1", "update_date": "2026-01-01 00:00:00",
		"provider_name": "HuggingFace", "tenant_id": fixtureTenant})
}

func fixtureInstanceRow() Row {
	return row(map[string]string{"id": "290fe40f604311f1a650e1f56dd3f4e6", "create_time": "1", "create_date": "2026-01-01 00:00:00", "update_time": "1", "update_date": "2026-01-01 00:00:00",
		"instance_name": "default", "provider_id": "290df49c604311f184c8e1f56dd3f4e6", "status": "active", "extra": `{"base_url": "http://jina-hf-runtime:8080"}`})
}

func fixtureTenantModelRow() Row {
	return row(map[string]string{"id": "2c388462a7a111f19b903bcfa63b3c9b", "model_name": "jinaai/jina-embeddings-v4", "provider_id": "290df49c604311f184c8e1f56dd3f4e6",
		"instance_id": "290fe40f604311f1a650e1f56dd3f4e6", "model_type": "130", "status": "active", "extra": `{"max_tokens": 4096}`,
		"create_time": "1780597699324", "create_date": "2026-06-04 18:28:19", "update_time": "1781110044391", "update_date": "2026-06-10 16:47:24"})
}

func fixtureSystemSettingRow() Row {
	return row(map[string]string{"name": "qdrant.text_lexical_migration.ragflow_" + fixtureTenant, "source": "qdrant_text_lexical_migration", "data_type": "json",
		"value": `{"collection":"ragflow_` + fixtureTenant + `","phase":"complete"}`, "create_time": "1", "create_date": "2026-01-01 00:00:00", "update_time": "1", "update_date": "2026-01-01 00:00:00"})
}

func fixtureFileRows() []Row {
	base := map[string]string{"create_time": "1", "create_date": "2026-01-01 00:00:00", "update_time": "1", "update_date": "2026-01-01 00:00:00", "tenant_id": fixtureTenant, "created_by": fixtureTenant, "location": "", "size": "0", "type": "folder"}
	folder := func(id, parent, name, source string) Row {
		values := map[string]string{"id": id, "parent_id": parent, "name": name, "source_type": source}
		for k, v := range base {
			values[k] = v
		}
		return row(values)
	}
	file := folder("fc083aea7c5211f1a9fdf76463b3a55a", "a6b56930b2a511f181271de208d4ec14", "Fromm, Erich/Das Unbewusste.epub", "knowledgebase")
	// The upload wrote the File after its document.
	loc, size, typ, created := "Fromm, Erich/Das Unbewusste (1197)/Das Unbewusste.epub", "917588", "doc", "1789723100500"
	file["location"], file["size"], file["type"], file["create_time"] = &loc, &size, &typ, &created
	return []Row{
		folder("18ae69f225c011f0b40b0242ac140007", "18ae69f225c011f0b40b0242ac140007", "/", ""),
		folder("5c17e91c25c911f0ad880242ac140007", "18ae69f225c011f0b40b0242ac140007", ".knowledgebase", "knowledgebase"),
		folder("a6b56930b2a511f181271de208d4ec14", "5c17e91c25c911f0ad880242ac140007", "Psychology", "knowledgebase"),
		file,
	}
}

func fixtureFile2DocumentRow() Row {
	return row(map[string]string{"id": "f2d0000000000000000000000000000a", "create_time": "1", "create_date": "2026-01-01 00:00:00", "update_time": "1", "update_date": "2026-01-01 00:00:00",
		"file_id": "fc083aea7c5211f1a9fdf76463b3a55a", "document_id": fixtureDoc})
}
