package route

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"math/big"
	"os"
	"reflect"
	"sort"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forkquery"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/pyvalue"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

const (
	sidecarDir    = "../../../vision_sidecar"
	goldenFile    = sidecarDir + "/testdata/q1_retrieval_goldens.json"
	tcmConfigFile = sidecarDir + "/testdata/q1_retrieval_fixtures/tcm_kb_parser_config.json"
	routePath     = "/api/v1/retrieval"
)

// ---------------------------------------------------------------- the golden file

type goldenFileT struct {
	Cases []goldenCase               `json:"cases"`
	IDMap map[string]string          `json:"id_map"`
	World map[string]json.RawMessage `json:"world"`
}

type goldenCase struct {
	Name    string                     `json:"name"`
	Group   string                     `json:"group"`
	Exact   bool                       `json:"exact"`
	Fixture map[string]json.RawMessage `json:"fixture"`
	Request struct {
		Authenticated *bool `json:"authenticated"`
		Body          struct {
			B64 string `json:"b64"`
		} `json:"body"`
		ContentType *string `json:"content_type"`
		Method      string  `json:"method"`
		Path        string  `json:"path"`
	} `json:"request"`
	Response struct {
		HTTPStatus int             `json:"http_status"`
		JSON       json.RawMessage `json:"json"`
	} `json:"response"`
}

type deviationRow struct {
	Case   string `json:"case"`
	Fork   string `json:"fork"`
	Lab    string `json:"lab"`
	Worker bool   `json:"worker"`
	Reason string `json:"reason"`
	// Frame is what the worker frame of a "lab_fix" row carries beyond the
	// defaults; Dropped are the golden's documents (named) the lab's answer
	// does not carry.
	Dropped []string       `json:"dropped"`
	Frame   map[string]any `json:"frame"`
}

// labFix is the deviation kind of a fork defect the lab fixes: the lab's
// worker answers labAnswersFile's ranks for the case, the shell answers them,
// and the fork's own answer would fail the shell's scope check.
const (
	labFix         = "lab_fix"
	labAnswersFile = sidecarDir + "/testdata/q1_lab_answers.json"
)

func loadGoldens(t *testing.T) *goldenFileT {
	t.Helper()
	raw, err := os.ReadFile(goldenFile)
	if err != nil {
		t.Fatal(err)
	}
	var g goldenFileT
	if err := json.Unmarshal(raw, &g); err != nil {
		t.Fatal(err)
	}
	return &g
}

func loadDeviations(t *testing.T) map[string]deviationRow {
	t.Helper()
	raw, err := os.ReadFile("testdata/q1_deviations.json")
	if err != nil {
		t.Fatal(err)
	}
	var table struct {
		Rows []deviationRow `json:"rows"`
	}
	if err := json.Unmarshal(raw, &table); err != nil {
		t.Fatal(err)
	}
	rows := map[string]deviationRow{}
	for _, row := range table.Rows {
		if _, dup := rows[row.Case]; dup {
			t.Fatalf("deviation table lists %q twice", row.Case)
		}
		rows[row.Case] = row
	}
	return rows
}

// raw replaces every <NAME> with its raw id.
func (g *goldenFileT) raw(s string) string {
	for name, id := range g.IDMap {
		s = strings.ReplaceAll(s, "<"+name+">", id)
	}
	return s
}

// named is the generator's named(): raw ids replaced by <NAME>, longest first.
func (g *goldenFileT) named(s string) string {
	names := make([]string, 0, len(g.IDMap))
	for name := range g.IDMap {
		names = append(names, name)
	}
	sort.Slice(names, func(i, j int) bool {
		if len(g.IDMap[names[i]]) != len(g.IDMap[names[j]]) {
			return len(g.IDMap[names[i]]) > len(g.IDMap[names[j]])
		}
		return names[i] < names[j]
	})
	for _, name := range names {
		s = strings.ReplaceAll(s, g.IDMap[name], "<"+name+">")
	}
	return s
}

func decodeNumbers(t *testing.T, text string) any {
	t.Helper()
	dec := json.NewDecoder(strings.NewReader(text))
	dec.UseNumber()
	var v any
	if err := dec.Decode(&v); err != nil {
		t.Fatalf("decode %q: %v", text, err)
	}
	return v
}

// ---------------------------------------------------------------- classification

// answeredByShell (a): the shell answers before any worker call, equal to the golden.
var answeredByShell = []string{
	"unauthenticated (no user; session path)", "unauthenticated, invalid body", "GET /retrieval",
	"empty body, JSON content type", "empty body, no content type", "form body (urlencoded)",
	"form body, dataset_ids missing", "text/plain body", "JSON string", "JSON list", "JSON null", "JSON number",
	"invalid JSON", "JSON empty object", "dataset_ids missing", "dataset_ids empty list", "dataset_ids null",
	"dataset_ids a string", "dataset_ids an object", "dataset unknown", "dataset second of two unknown",
	"dataset disabled (status 0)", "dataset private in a joined tenant", "team dataset, not a member",
	"team dataset, membership role invite", "team dataset, tenant disabled",
	"team dataset, membership disabled (status 0)", "dataset_ids unknown, question missing",
	"mixed embedding models", "mixed embedding models, request order reversed",
	"mixed embedding models, a dataset id twice", "some datasets without embedding model", "question missing",
	"question missing, page_size 101", "question empty", "question whitespace", "question null",
	"question empty, document_ids a string", "question whitespace, similarity_threshold not a number",
	"question empty, meta_data_filter a string", "question empty, document of a dataset not requested",
	"question empty, knn_top_k -1 and highlight invalid", "question empty, rerank_id unknown",
	"question empty, mixed embedding models", "question a number", "page_size 101 (ValueError before the try)",
	"page_size 101, question empty", "document_ids a string", "document_ids unknown document",
	"document_ids of a dataset not requested", "similarity_threshold not a number", "similarity_threshold null",
	"vector_similarity_weight not a number", "top_k not an integer", "top_k 0", "knn_top_k not an integer",
	"knn_top_k -1", "knn_top_k wins over top_k", "knn_num_candidates not an integer",
	"knn_num_candidates below knn_top_k", "rerank_candidates_count not an integer", "rerank_candidates_count 0",
	"rerank_candidates_count below page x page_size", "page_size string 101 (ValueError before the try)",
	"top_k false", "top_k -1", "knn_top_k float string 2.9", "knn_top_k false", "knn_num_candidates true",
	"knn_num_candidates -1", "rerank_candidates_count true", "rerank_candidates_count false",
	"rerank_candidates_count -1", "include_knowledge_compilation not a boolean", "highlight not a boolean",
	"highlight 1 (not a boolean)", "two errors: similarity_threshold and highlight",
	"meta_data_filter a string (before the try)", "meta_data_filter a list",
	"meta_data_filter auto after a foreign document", "toc_enhance, dataset_ids missing",
	"toc_enhance, highlight invalid", "use_kg, highlight invalid", "keyword, highlight invalid",
	"cross_languages, highlight invalid", "metadata_condition, foreign document first",
	"dataset with tag_kb_ids, highlight invalid", "in-try not_found", "in-try index_not_found_exception",
	"in-try exception with code 401", "in-try exception mentioning Unauthorized", "in-try generic exception",
	"in-try rerank model resolution fails", "in-try dataset vanished (get_by_id)",
	"before-try document list read fails", "before-try accessible fails",
	"embedding id unknown (legacy lookup not found)", "embedding id containing 401 unknown",
	"embedding legacy tenant_llm id of another tenant", "embedding legacy tenant_llm id of type chat",
	"embedding model disabled", "embedding model unsupported", "embedding model not of type embedding",
	"embedding model provider missing", "embedding model on a provider of a tenant not joined",
	"embedding model instance missing", "embedding by name, provider missing",
	"embedding by name, instance unknown", "embedding by name, default instance renamed and inactive",
	"embedding by name, model disabled", "embedding by name, model unsupported",
	"embedding by name, model not of type embedding", "rerank model disabled", "rerank ref unknown",
	"rerank id of an embedding model",
}

// throughWorker (b): the shell calls the worker once; a fake worker answers the
// fork's ranks (or exception) reconstructed from the golden, and the shell's
// final answer equals the golden.
var throughWorker = []string{
	"JSON with charset parameter", "dataset id twice", "composite names unresolvable (swallowed), same embd_id",
	"page_size 100", "page_size not a number (silent default)", "page_size 0 (silent default)",
	"page not a number (silent default)", "page 0 (silent default)", "page 3 beyond the results", "alias size",
	"alias size ignored when page_size given", "alias doc_ids", "alias doc_ids ignored when document_ids given",
	"document_ids empty list (unrestricted)", "similarity_threshold numeric string",
	"top_k 5 (deprecated, accepted)", "rerank_candidates_count equals page x page_size",
	"rerank_candidates_count null (ignored)", "page numeric string", "page float 2.9 (truncated)",
	"page float string 2.9 (silent default)", "page true", "page -1 (silent default)", "page_size numeric string",
	"page_size float 2.9 (truncated)", "page_size float string 2.9 (silent default)", "page_size true",
	"page_size false (silent default)", "page_size -1 (silent default)", "page_size float 100.9 (truncated to 100)",
	"top_k numeric string", "top_k float 2.9", "top_k true", "knn_top_k numeric string", "knn_top_k float 2.9",
	"knn_top_k true", "knn_num_candidates numeric string", "knn_num_candidates float 2048.9",
	"knn_num_candidates numeric string equal to knn_top_k", "similarity_threshold true",
	"similarity_threshold false", "similarity_threshold string 1e-1", "similarity_threshold -1",
	"vector_similarity_weight true", "vector_similarity_weight string 1e-1", "vector_similarity_weight -1",
	"vector_similarity_weight 2", "rerank_candidates_count numeric string", "rerank_candidates_count float 30.9",
	"include_knowledge_compilation false", "highlight string true", "meta_data_filter null",
	"meta_data_filter empty object", "meta_data_filter disabled", "meta_data_filter disabled with document_ids",
	"meta_data_filter ignored when metadata_condition present", "in-try document existence read fails",
	"embedding model on a provider of a joined tenant", "embedding by name",
	"embedding by name, default instance renamed, one active instance", "rerank by tenant model id",
	"vision model disabled (text-only fallback)", "in-try vision_retrieval_id unhashable",
	"T1 text, one dataset", "T2 text, two datasets in two tenants (team)", "T2 order reversed",
	"T2 with equal scores across tenants (F-Q-10)", "T3 document_ids", "T4 rerank", "T5 highlight",
	"T6 page 2, page_size 2", "T7 zero hits (retry)", "T7d zero hits with document_ids (filter-only scroll)",
	"T8 children (retrieval_by_children)", "T9 group members (group display)", "T13 question of stop characters",
	"team + children (F-Q-10)", "V1 vision", "V2 vision + rerank", "V1 vision page 2",
	"two vision datasets with different vision settings (F-Q-4)",
	"two vision datasets, one vision model, other per-dataset settings",
	"two vision datasets, one vision model, other per-dataset settings, request order reversed",
	"V1 vision with document_ids", "V1 vision, per-KB vision collection only",
	"V1 vision, legacy vision collection only", "V3 vision_search_stages 3",
	"V4 vision points with image_width/height (grounding gate, F-Q-8)",
	"VG1 visual-graph neighbours (visual_graph_enabled, neighbor_k 2)",
	"VG0 visual_graph_neighbor_k 2, visual_graph_enabled false (master gate)",
}

// frameWant is what the worker frame must carry beyond the defaults (the route's
// values after its validation, written independently of the shell).
var frameWant = map[string]map[string]any{
	"page_size 100":             {"size": "100"},
	"page 3 beyond the results": {"page": "3", "size": "2"},
	"alias size":                {"size": "2"},
	"alias size ignored when page_size given": {"size": "3"},
	"alias doc_ids": {"doc_ids": []any{"<D1>"}},
	"alias doc_ids ignored when document_ids given":        {"doc_ids": []any{"<D1>"}},
	"similarity_threshold numeric string":                  {"similarity_threshold": "0.3"},
	"top_k 5 (deprecated, accepted)":                       {"knn_top_k": "5"},
	"rerank_candidates_count equals page x page_size":      {"rerank_candidates_count": "30"},
	"page numeric string":                                  {"page": "2", "size": "2"},
	"page float 2.9 (truncated)":                           {"page": "2", "size": "2"},
	"page float string 2.9 (silent default)":               {"size": "2"},
	"page true":                                            {"size": "2"},
	"page -1 (silent default)":                             {"size": "2"},
	"page_size numeric string":                             {"size": "2"},
	"page_size float 2.9 (truncated)":                      {"size": "2"},
	"page_size true":                                       {"size": "1"},
	"page_size float 100.9 (truncated to 100)":             {"size": "100"},
	"top_k numeric string":                                 {"knn_top_k": "5"},
	"top_k float 2.9":                                      {"knn_top_k": "2"},
	"top_k true":                                           {"knn_top_k": "1"},
	"knn_top_k numeric string":                             {"knn_top_k": "5"},
	"knn_top_k float 2.9":                                  {"knn_top_k": "2"},
	"knn_top_k true":                                       {"knn_top_k": "1"},
	"knn_num_candidates numeric string equal to knn_top_k": {"knn_top_k": "5", "knn_num_candidates": "5"},
	"similarity_threshold true":                            {"similarity_threshold": "1.0"},
	"similarity_threshold false":                           {"similarity_threshold": "0.0"},
	"similarity_threshold string 1e-1":                     {"similarity_threshold": "0.1"},
	"similarity_threshold -1":                              {"similarity_threshold": "-1.0"},
	"vector_similarity_weight true":                        {"vector_similarity_weight": "1.0"},
	"vector_similarity_weight string 1e-1":                 {"vector_similarity_weight": "0.1"},
	"vector_similarity_weight -1":                          {"vector_similarity_weight": "-1.0"},
	"vector_similarity_weight 2":                           {"vector_similarity_weight": "2.0"},
	"rerank_candidates_count numeric string":               {"rerank_candidates_count": "30"},
	"rerank_candidates_count float 30.9":                   {"rerank_candidates_count": "30"},
	"include_knowledge_compilation false":                  {"include_knowledge_compilation": false},
	"highlight string true":                                {"highlight": true},
	"meta_data_filter disabled with document_ids":          {"doc_ids": []any{"<D2>"}},
	"T3 document_ids":                                      {"doc_ids": []any{"<D1>"}},
	"T5 highlight":                                         {"highlight": true},
	"T6 page 2, page_size 2":                               {"page": "2", "size": "2"},
	"T7d zero hits with document_ids (filter-only scroll)": {"doc_ids": []any{"<D1>"}},
	"T13 question of stop characters":                      {"question": "? ? ?"},
	"V1 vision page 2":                                     {"page": "2", "size": "2"},
	"V1 vision with document_ids":                          {"doc_ids": []any{"<DV>"}},
}

var frameDefaults = map[string]any{"question": "cold herb decoction", "page": "1", "size": "30",
	"similarity_threshold": "0.2", "vector_similarity_weight": "0.3", "doc_ids": nil, "knn_top_k": "1024",
	"knn_num_candidates": "2048", "highlight": false, "rerank_candidates_count": nil,
	"include_knowledge_compilation": true}

const tcmVisionRef = "jinaai/jina-embeddings-v4@default@HuggingFace"

// visionOn are the cases whose frame carries the TCM vision model.
var visionOn = map[string]bool{"V1 vision": true, "V2 vision + rerank": true, "V1 vision page 2": true,
	"two vision datasets, one vision model, other per-dataset settings":                         true,
	"two vision datasets, one vision model, other per-dataset settings, request order reversed": true,
	"V1 vision with document_ids": true, "V1 vision, per-KB vision collection only": true,
	"V1 vision, legacy vision collection only": true, "V3 vision_search_stages 3": true,
	"V4 vision points with image_width/height (grounding gate, F-Q-8)":                                   true,
	"VG1 visual-graph neighbours (visual_graph_enabled, neighbor_k 2)":                                   true,
	"VG0 visual_graph_neighbor_k 2, visual_graph_enabled false (master gate)":                            true,
	"VG2 visual-graph neighbours with document_ids [DV] (the fork appends the cross-document neighbour)": true}

// visionLookup are the cases whose vision lookup fails as in the fork (text-only).
var visionLookup = map[string]string{
	"vision model disabled (text-only fallback)": "Model " + tcmVisionRef + " is disabled.",
}

// ---------------------------------------------------------------- the world database

type worldT struct {
	g      *goldenFileT
	tables map[string]map[string]map[string]any // table -> key -> fields (raw ids)
	kbs    map[string]map[string]any
	docs   map[string]string
	ut     []map[string]any
}

func (g *goldenFileT) rawValue(v any) any {
	switch x := v.(type) {
	case string:
		return g.raw(x)
	case map[string]any:
		out := map[string]any{}
		for k, val := range x {
			out[g.raw(k)] = g.rawValue(val)
		}
		return out
	case []any:
		out := make([]any, len(x))
		for i, val := range x {
			out[i] = g.rawValue(val)
		}
		return out
	}
	return v
}

func (g *goldenFileT) world(t *testing.T) *worldT {
	t.Helper()
	w := &worldT{g: g, tables: map[string]map[string]map[string]any{}}
	read := func(key string, into any) {
		var generic any
		if err := json.Unmarshal(g.World[key], &generic); err != nil {
			t.Fatal(err)
		}
		b, _ := json.Marshal(g.rawValue(generic))
		if err := json.Unmarshal(b, into); err != nil {
			t.Fatal(err)
		}
	}
	read("datasets", &w.kbs)
	read("documents", &w.docs)
	read("user_tenant", &w.ut)
	for table, key := range map[string]string{"tenant": "tenants", "tenant_llm": "tenant_llm", "tenant_model": "tenant_model",
		"tenant_model_instance": "tenant_model_instance", "tenant_model_provider": "tenant_model_provider"} {
		rows := map[string]map[string]any{}
		read(key, &rows)
		w.tables[table] = rows
	}
	return w
}

func strp(s string) *string { return &s }

func strOrNil(v any) *string {
	if s, ok := v.(string); ok {
		return &s
	}
	return nil
}

func text(v any) string { s, _ := v.(string); return s }

// parserConfig is the generator's parser_config(kb_id) under the case's fixture flags.
func parserConfig(t *testing.T, g *goldenFileT, id, kind string, flags map[string]json.RawMessage) map[string]any {
	pc := map[string]any{"chunk_token_num": 512, "delimiter": "\\n", "layout_recognize": "DeepDOC", "topn_tags": 3}
	flag := func(name string) bool { _, ok := flags[name]; return ok }
	if kind == "vision" {
		raw, err := os.ReadFile(tcmConfigFile)
		if err != nil {
			t.Fatal(err)
		}
		pc = map[string]any{}
		if err := json.Unmarshal(raw, &pc); err != nil {
			t.Fatal(err)
		}
		switch id {
		case g.IDMap["KBV2"]:
			pc["vision_retrieval_id"] = "jina-clip-v2@default@Jina"
		case g.IDMap["KBV3"]:
			pc["vision_topk"], pc["vision_sparse_topk"] = 1, 3
		case g.IDMap["KBV"]:
			if flag("stages") {
				var stages int
				_ = json.Unmarshal(flags["stages"], &stages)
				pc["vision_search_stages"] = stages
			}
			if flag("visual_graph") {
				// Production TCM (2026-10-09): the visual graph on, two neighbours per hit (Q1-vg).
				enabled := true
				if raw, ok := flags["visual_graph_enabled"]; ok {
					_ = json.Unmarshal(raw, &enabled)
				}
				pc["visual_graph_enabled"], pc["visual_graph_neighbor_k"] = enabled, 2
			}
			if flag("vision_id_list") {
				pc["vision_retrieval_id"] = []any{pc["vision_retrieval_id"]}
			}
		}
	}
	if id == g.IDMap["KB1"] && flag("groups") {
		pc["artifact_enrichment_enabled"] = true
	}
	if id == g.IDMap["KB1"] && flag("tags") {
		pc["tag_kb_ids"] = []any{g.IDMap["KBT"]}
	}
	return pc
}

// patchedWorld is the golden world with the case's `kb` and `world` patches.
func patchedWorld(t *testing.T, g *goldenFileT, c *goldenCase) *worldT {
	t.Helper()
	w := g.world(t)
	if patch, ok := c.Fixture["world"]; ok {
		var generic map[string]map[string]any
		if err := json.Unmarshal(patch, &generic); err != nil {
			t.Fatal(err)
		}
		for table, rows := range generic {
			for key, fields := range rows {
				key = g.raw(key)
				if fields == nil {
					delete(w.tables[table], key)
					continue
				}
				row := w.tables[table][key]
				if row == nil {
					row = map[string]any{"id": key}
					w.tables[table][key] = row
				}
				for k, v := range g.rawValue(fields).(map[string]any) {
					row[k] = v
				}
			}
		}
	}
	if patch, ok := c.Fixture["kb"]; ok {
		var generic map[string]map[string]any
		if err := json.Unmarshal(patch, &generic); err != nil {
			t.Fatal(err)
		}
		for key, fields := range generic {
			for k, v := range g.rawValue(fields).(map[string]any) {
				w.kbs[g.raw(key)][k] = v
			}
		}
	}
	return w
}

// seededTables are the tables a case's world is seeded into.
var seededTables = []any{&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.Document{}, &entity.Tenant{},
	&entity.UserTenant{}, &entity.TenantModel{}, &entity.TenantModelInstance{}, &entity.TenantModelProvider{},
	&entity.TenantLLM{}}

// openTestDB opens the empty database a case is seeded into: in-memory SQLite
// (the MySQL integration test replaces it).
var openTestDB = func(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true,
		Logger: logger.Default.LogMode(logger.Silent)})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, _ := db.DB()
	sqlDB.SetMaxOpenConns(1)
	t.Cleanup(func() { _ = sqlDB.Close() })
	return db
}

// seed opens a database holding the case's patched world.
func seed(t *testing.T, g *goldenFileT, c *goldenCase) *gorm.DB {
	t.Helper()
	w := patchedWorld(t, g, c)
	db := openTestDB(t)
	if err := db.AutoMigrate(seededTables...); err != nil {
		t.Fatal(err)
	}
	create := func(row any) {
		if err := db.Create(row).Error; err != nil {
			t.Fatalf("seed %T: %v", row, err)
		}
	}
	for id, r := range w.tables["tenant"] {
		create(&entity.Tenant{ID: id, LLMID: text(r["llm_id"]), TenantLLMID: strOrNil(r["tenant_llm_id"]),
			EmbdID: text(r["embd_id"]), TenantEmbdID: strOrNil(r["tenant_embd_id"]), ParserIDs: "naive:General",
			Status: strOrNil(r["status"])})
	}
	for i, r := range w.ut {
		create(&entity.UserTenant{ID: fmt.Sprintf("ut%02d", i), UserID: text(r["user_id"]), TenantID: text(r["tenant_id"]),
			Role: text(r["role"]), InvitedBy: text(r["tenant_id"]), Status: strOrNil(r["status"])})
	}
	for id, r := range w.tables["tenant_model_provider"] {
		create(&entity.TenantModelProvider{ID: id, ProviderName: text(r["provider_name"]), TenantID: text(r["tenant_id"])})
	}
	for id, r := range w.tables["tenant_model_instance"] {
		create(&entity.TenantModelInstance{ID: id, InstanceName: text(r["instance_name"]), ProviderID: text(r["provider_id"]),
			APIKey: text(r["api_key"]), Status: text(r["status"]), Extra: text(r["extra"])})
	}
	for id, r := range w.tables["tenant_model"] {
		create(&entity.TenantModel{ID: id, ModelName: text(r["model_name"]), ProviderID: text(r["provider_id"]),
			InstanceID: text(r["instance_id"]), ModelType: int(r["model_type"].(float64)), Status: text(r["status"]),
			Extra: text(r["extra"])})
	}
	for _, r := range w.tables["tenant_llm"] {
		create(&entity.TenantLLM{ID: int64(r["id"].(float64)), TenantID: text(r["tenant_id"]), LLMFactory: text(r["llm_factory"]),
			ModelType: strOrNil(r["model_type"]), LLMName: strOrNil(r["llm_name"]), APIKey: strOrNil(r["api_key"]),
			APIBase: strOrNil(r["api_base"]), MaxTokens: int64(r["max_tokens"].(float64)), Status: text(r["status"])})
	}
	for id, r := range w.kbs {
		tenant := text(r["tenant_id"])
		create(&entity.Knowledgebase{ID: id, TenantID: tenant, Name: "kb-" + id[:8], Language: strp("English"),
			EmbdID: text(r["embd_id"]), TenantEmbdID: strp(text(r["tenant_embd_id"])), Permission: text(r["permission"]),
			CreatedBy: tenant, ParserID: "naive", Status: strp(text(r["status"]))})
		create(&entity.ForkDatasetProfile{KbID: id, Profile: entity.ForkProfileV1,
			ParserConfig: entity.JSONMap(parserConfig(t, g, id, text(r["kind"]), c.Fixture))})
	}
	for doc, kb := range w.docs {
		create(&entity.Document{ID: doc, KbID: kb, ParserID: "naive", ParserConfig: entity.JSONMap{}, Type: "pdf",
			CreatedBy: text(w.kbs[kb]["tenant_id"]), Name: strp(doc[:8])})
	}
	return db
}

// ---------------------------------------------------------------- injected exceptions

func injected(kind string) *pyExc {
	switch kind {
	case "not_found":
		return newPyExc("builtins.RuntimeError", "golden-injected: chunk not_found")
	case "index_not_found_exception":
		return newPyExc("builtins.RuntimeError", "golden-injected: index_not_found_exception")
	case "code_401":
		e := newPyExc("__main__.InjectedUnauthorized", "golden-injected")
		e.Code = big.NewInt(401)
		return e
	case "unauthorized_text":
		return newPyExc("builtins.RuntimeError", "golden-injected: Unauthorized")
	case "runtime":
		return newPyExc("builtins.RuntimeError", "golden-injected failure")
	}
	return nil
}

// injectingStore raises the goldens' injected exceptions at the Go read that
// replaces the generator's injection site.
type injectingStore struct {
	Store
	accessible, listDocs, composite, tenantModel error
	tenantModelID                                string // "" = any id
	vanished                                     bool
}

func (s *injectingStore) Accessible(ctx context.Context, kbID, userID string) (bool, error) {
	if s.accessible != nil {
		return false, s.accessible
	}
	return s.Store.Accessible(ctx, kbID, userID)
}

func (s *injectingStore) DocumentIDsOfDatasets(ctx context.Context, kbIDs []string) ([]string, error) {
	if s.listDocs != nil {
		return nil, s.listDocs
	}
	return s.Store.DocumentIDsOfDatasets(ctx, kbIDs)
}

func (s *injectingStore) TenantModelsByIDs(ctx context.Context, ids []string) ([]*entity.TenantModel, error) {
	if s.composite != nil {
		return nil, s.composite
	}
	return s.Store.TenantModelsByIDs(ctx, ids)
}

func (s *injectingStore) TenantModel(ctx context.Context, id string) (*entity.TenantModel, error) {
	if s.tenantModel != nil && (s.tenantModelID == "" || s.tenantModelID == id) {
		return nil, s.tenantModel
	}
	return s.Store.TenantModel(ctx, id)
}

func (s *injectingStore) KnowledgebaseByID(ctx context.Context, id string) (*Knowledgebase, error) {
	if s.vanished {
		return nil, nil
	}
	return s.Store.KnowledgebaseByID(ctx, id)
}

// ---------------------------------------------------------------- the fake worker

type fakeWorker struct {
	frames []*RetrieveFrame
	answer func(*RetrieveFrame) (*WorkerResult, error)
}

func (f *fakeWorker) Retrieve(_ context.Context, frame *RetrieveFrame) (*WorkerResult, error) {
	f.frames = append(f.frames, frame)
	if f.answer == nil {
		return nil, fmt.Errorf("no worker answer for this case")
	}
	return f.answer(frame)
}

// unrepr reads a Python exception repr Name('text') / Name("text").
func unrepr(t *testing.T, repr string) (string, string) {
	t.Helper()
	open := strings.IndexByte(repr, '(')
	if open < 0 || !strings.HasSuffix(repr, ")") {
		t.Fatalf("not an exception repr: %s", repr)
	}
	body := repr[open+1 : len(repr)-1]
	quote := body[0]
	var b strings.Builder
	for i := 1; i < len(body)-1; i++ {
		if body[i] == '\\' {
			i++
		}
		b.WriteByte(body[i])
	}
	if body[len(body)-1] != quote {
		t.Fatalf("not a one-string repr: %s", repr)
	}
	return repr[:open], b.String()
}

var inverseKeys = func() map[string]string {
	out := map[string]string{}
	for k, v := range keyMapping {
		out[v] = k
	}
	return out
}()

// goldenAnswer is the worker's answer the golden implies: its data with the
// route's key mapping inverted, or its exception as an error frame.
func goldenAnswer(t *testing.T, g *goldenFileT, c *goldenCase) func(*RetrieveFrame) (*WorkerResult, error) {
	body := decodeNumbers(t, string(c.Response.JSON)).(map[string]any)
	return func(frame *RetrieveFrame) (*WorkerResult, error) {
		result := &WorkerResult{Type: "result", RequestID: frame.RequestID}
		if fmt.Sprint(body["code"]) != "0" {
			typ, msg := unrepr(t, body["message"].(string))
			result.Error = &ErrorFrame{Type: "builtins." + typ, Repr: body["message"].(string), Str: msg, Code: json.RawMessage("null")}
			return result, nil
		}
		var dataText strings.Builder
		enc := json.NewEncoder(&dataText)
		enc.SetEscapeHTML(false)
		if err := enc.Encode(body["data"]); err != nil {
			t.Fatal(err)
		}
		parsed, err := pyvalue.JSONLoads(strings.TrimSpace(g.raw(dataText.String())), maxJSONDepth, pyvalue.SurrogateRefuse)
		if err != nil {
			t.Fatal(err)
		}
		ranks := parsed.(*pyvalue.Dict)
		list, _ := ranks.Get("chunks")
		chunks, _ := list.([]any)
		for i, item := range chunks {
			chunk := item.(*pyvalue.Dict)
			out := pyvalue.NewDict()
			for _, key := range chunk.Keys() {
				name := key
				if orig, ok := inverseKeys[key]; ok {
					name = orig
				}
				value, _ := chunk.Get(key)
				out.Set(name, value)
			}
			chunks[i] = out
		}
		var b strings.Builder
		encodePy(&b, ranks)
		result.OK = true
		result.Ranks = json.RawMessage(b.String())
		return result, nil
	}
}

// ---------------------------------------------------------------- the driver

func newShell(t *testing.T, g *goldenFileT, c *goldenCase, db *gorm.DB, w Worker) (*Shell, *injectingStore) {
	t.Helper()
	store := &injectingStore{Store: DBStore{DB: db}}
	if raw, ok := c.Fixture["inject"]; ok {
		var sites map[string]string
		if err := json.Unmarshal(raw, &sites); err != nil {
			t.Fatal(err)
		}
		for site, kind := range sites {
			exc := injected(kind)
			switch site {
			case "tenant_model_service.get_composite_model_name_by_ids":
				store.composite = exc
			case "tenant_model_service.get_model_config_by_id":
				store.tenantModel = exc
			case "tenant_model_service.resolve_model_config":
				// resolve_model_config's first read is get_model_config_by_id of the reference.
				store.tenantModel = exc
				store.tenantModelID = "jina-reranker-m0@default@Jina"
			case "KnowledgebaseService.list_documents_by_ids":
				store.listDocs = exc
			case "KnowledgebaseService.get_by_id":
				// The first get_by_id of the request is accessible's.
				store.accessible = exc
			case "DocumentService.get_by_ids":
				// The worker's document existence read: answered by the fake worker.
			default:
				t.Fatalf("unmapped injection site %s", site)
			}
		}
	}
	if _, ok := c.Fixture["get_by_id_found_calls"]; ok {
		store.vanished = true
	}
	manifest, err := os.ReadFile(sidecarDir + "/manifest.json")
	if err != nil {
		t.Fatal(err)
	}
	catalog, err := forkrun.LoadFactoryCatalog(sidecarDir, manifest)
	if err != nil {
		t.Fatal(err)
	}
	// Every model of the golden world is served at http://model-stub.invalid.
	return &Shell{Store: store, Worker: w, Delegations: forkquery.NewRegistry(db), Catalog: catalog,
		Endpoints: []worker.Endpoint{{Host: "model-stub.invalid", Port: 80}}}, store
}

func request(t *testing.T, g *goldenFileT, c *goldenCase) Request {
	body, err := base64.StdEncoding.DecodeString(c.Request.Body.B64)
	if err != nil {
		t.Fatal(err)
	}
	req := Request{Method: c.Request.Method, Body: body, UserID: g.IDMap["TA"]}
	if c.Request.ContentType != nil {
		req.ContentType = *c.Request.ContentType
	}
	if c.Request.Authenticated != nil && !*c.Request.Authenticated {
		req.UserID = ""
	}
	return req
}

func assertGolden(t *testing.T, g *goldenFileT, c *goldenCase, resp Response) {
	t.Helper()
	if resp.Status != c.Response.HTTPStatus {
		t.Errorf("HTTP %d, golden %d; body %s", resp.Status, c.Response.HTTPStatus, resp.Body)
	}
	got := decodeNumbers(t, g.named(string(resp.Body)))
	want := decodeNumbers(t, string(c.Response.JSON))
	if !reflect.DeepEqual(got, want) {
		t.Errorf("body differs\n got: %s\nwant: %s", g.named(string(resp.Body)), c.Response.JSON)
	}
	if !strings.HasSuffix(string(resp.Body), "}\n") || strings.Contains(string(resp.Body), "\": ") {
		t.Errorf("body is not jsonify's compact form: %q", resp.Body)
	}
}

// assertFrame checks the frame against the route's values written independently.
func assertFrame(t *testing.T, g *goldenFileT, c *goldenCase, frame *RetrieveFrame, extra ...map[string]any) {
	t.Helper()
	var paramsBuf strings.Builder
	enc := json.NewEncoder(&paramsBuf)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(frame.Params)
	paramsText := paramsBuf.String()
	params := decodeNumbers(t, g.named(string(paramsText))).(map[string]any)
	want := map[string]any{}
	for k, v := range frameDefaults {
		want[k] = v
	}
	for k, v := range frameWant[c.Name] {
		want[k] = v
	}
	for _, more := range extra {
		for k, v := range more {
			want[k] = v
		}
	}
	for k, v := range want {
		got := params[k]
		if n, ok := got.(json.Number); ok {
			got = string(n)
		}
		if !reflect.DeepEqual(got, v) {
			t.Errorf("frame param %s = %#v, want %#v", k, got, v)
		}
	}
	if len(params) != len(want) {
		t.Errorf("frame params %v", params)
	}
	if !reflect.DeepEqual(frame.Documents, frame.Params.DocIDs) {
		t.Errorf("documents %v != doc_ids %v", frame.Documents, frame.Params.DocIDs)
	}
	// Datasets: the request's ids in request order, once each; tenants sorted.
	body, _ := base64.StdEncoding.DecodeString(c.Request.Body.B64)
	var decoded struct {
		DatasetIDs []string `json:"dataset_ids"`
		RerankID   string   `json:"rerank_id"`
	}
	_ = json.Unmarshal(body, &decoded)
	world := patchedWorld(t, g, c)
	var ids, tenants []string
	seen := map[string]bool{}
	for _, id := range decoded.DatasetIDs {
		if !seen[id] {
			seen[id] = true
			ids = append(ids, id)
			tenants = append(tenants, text(world.kbs[id]["tenant_id"]))
		}
	}
	var gotIDs []string
	for _, kb := range frame.KBs {
		gotIDs = append(gotIDs, kb.ID)
		// Every column as seeded, and parser_config equal to the generator's.
		r := world.kbs[kb.ID]
		want := FrameKB{ID: kb.ID, TenantID: text(r["tenant_id"]), Status: text(r["status"]), EmbdID: text(r["embd_id"]),
			TenantEmbdID: strp(text(r["tenant_embd_id"])), Permission: text(r["permission"]), Name: "kb-" + kb.ID[:8],
			Language: "English", ParserConfig: kb.ParserConfig}
		if !reflect.DeepEqual(kb, want) {
			t.Errorf("kb row %+v, want %+v", kb, want)
		}
		wantPC, _ := json.Marshal(parserConfig(t, g, kb.ID, text(r["kind"]), c.Fixture))
		if got, w := decodeNumbers(t, string(kb.ParserConfig)), decodeNumbers(t, string(wantPC)); !reflect.DeepEqual(got, w) {
			t.Errorf("kb %s parser_config %s, want %s", kb.ID, kb.ParserConfig, wantPC)
		}
	}
	if !reflect.DeepEqual(gotIDs, ids) || !reflect.DeepEqual(frame.TenantIDs, distinctSorted(tenants)) {
		t.Errorf("kbs %v tenants %v, want %v %v", gotIDs, frame.TenantIDs, ids, distinctSorted(tenants))
	}
	emb := frame.Models.Embedding
	if emb.LLMFactory != "HuggingFace" || emb.LLMName != "jina-embeddings-v4" || emb.ModelType != "embedding" ||
		emb.APIBase != "http://model-stub.invalid" {
		t.Errorf("embedding %+v", emb)
	}
	if (frame.Models.Rerank != nil) != (decoded.RerankID != "") {
		t.Errorf("rerank %+v for rerank_id %q", frame.Models.Rerank, decoded.RerankID)
	} else if r := frame.Models.Rerank; r != nil && (r.LLMName != "jina-reranker-m0" || r.ModelType != "rerank" || r.NeedsKey) {
		t.Errorf("rerank %+v", r)
	}
	splade := &SparseConfig{Mode: "sentence_transformers", ModelID: strp("naver/splade-v3-distilbert")}
	switch v := frame.Models.Vision.(type) {
	case *VisionConfig:
		if !visionOn[c.Name] || v.Ref != tcmVisionRef || v.LLMName != "jinaai/jina-embeddings-v4" ||
			v.ModelType != "vision_retrieval" || !reflect.DeepEqual(frame.Models.Sparse, splade) {
			t.Errorf("vision %+v sparse %+v", v, frame.Models.Sparse)
		}
	case VisionLookupError:
		if v.LookupError != visionLookup[c.Name] || !reflect.DeepEqual(frame.Models.Sparse, splade) {
			t.Errorf("vision lookup %+v sparse %+v", v, frame.Models.Sparse)
		}
	case nil:
		if visionOn[c.Name] || visionLookup[c.Name] != "" || frame.Models.Sparse != nil {
			t.Errorf("no vision model; sparse %+v", frame.Models.Sparse)
		}
	default:
		t.Errorf("vision %T", v)
	}
}

// TestGoldenClassification: every golden case is answered by the shell (a),
// through the worker (b) or listed in the deviation table (c); no case twice,
// none missing, none unknown.
func TestGoldenClassification(t *testing.T) {
	g := loadGoldens(t)
	deviations := loadDeviations(t)
	class := map[string]string{}
	add := func(names []string, c string) {
		for _, name := range names {
			if prev, dup := class[name]; dup {
				t.Errorf("%q classified %s and %s", name, prev, c)
			}
			class[name] = c
		}
	}
	add(answeredByShell, "a")
	add(throughWorker, "b")
	var devNames []string
	for name := range deviations {
		devNames = append(devNames, name)
	}
	add(devNames, "c")
	counts := map[string]int{}
	golden := map[string]bool{}
	for _, c := range g.Cases {
		golden[c.Name] = true
		if class[c.Name] == "" {
			t.Errorf("golden case %q is not classified", c.Name)
		}
		counts[class[c.Name]]++
	}
	for name := range class {
		if !golden[name] {
			t.Errorf("classified case %q is not in the goldens", name)
		}
	}
	for name := range frameWant {
		if class[name] != "b" {
			t.Errorf("frame expectation for %q, which is not a worker case", name)
		}
	}
	t.Logf("golden cases %d: a=%d b=%d c=%d", len(g.Cases), counts["a"], counts["b"], counts["c"])
}

func TestGoldens(t *testing.T) { runGoldens(t) }

// runGoldens asserts every golden case on the databases openTestDB opens.
func runGoldens(t *testing.T) {
	g := loadGoldens(t)
	deviations := loadDeviations(t)
	shellSet := map[string]bool{}
	for _, n := range answeredByShell {
		shellSet[n] = true
	}
	workerSet := map[string]bool{}
	for _, n := range throughWorker {
		workerSet[n] = true
	}
	for i := range g.Cases {
		c := &g.Cases[i]
		t.Run(c.Name, func(t *testing.T) {
			if row, ok := deviations[c.Name]; ok {
				runDeviation(t, g, c, row)
				return
			}
			if c.Request.Path != routePath {
				t.Fatalf("path %s outside the deviation table", c.Request.Path)
			}
			db := seed(t, g, c)
			worker := &fakeWorker{}
			if workerSet[c.Name] {
				worker.answer = goldenAnswer(t, g, c)
			}
			shell, _ := newShell(t, g, c, db, worker)
			resp := shell.Serve(context.Background(), request(t, g, c))
			assertGolden(t, g, c, resp)
			switch {
			case shellSet[c.Name] && len(worker.frames) != 0:
				t.Errorf("a case answered by the shell called the worker")
			case workerSet[c.Name]:
				if len(worker.frames) != 1 {
					t.Fatalf("worker called %d times", len(worker.frames))
				}
				assertFrame(t, g, c, worker.frames[0])
			}
		})
	}
}

func runDeviation(t *testing.T, g *goldenFileT, c *goldenCase, row deviationRow) {
	t.Helper()
	body := decodeNumbers(t, string(c.Response.JSON)).(map[string]any)
	fork := fmt.Sprintf("HTTP %d code %v", c.Response.HTTPStatus, body["code"])
	if msg, _ := body["message"].(string); msg != "" {
		fork += ": " + msg
	}
	if fork != row.Fork {
		t.Errorf("deviation row records the fork as %q; the golden is %q", row.Fork, fork)
	}
	if row.Reason == "" {
		t.Errorf("deviation row without a reason")
	}
	if row.Lab == "router" {
		if c.Request.Path == routePath {
			t.Errorf("router row on the shell's own path")
		}
		return
	}
	if row.Lab == labFix {
		runLabFix(t, g, c, row)
		return
	}
	if _, ok := refusalReasons[row.Lab]; !ok {
		t.Fatalf("deviation row names unknown refusal %q", row.Lab)
	}
	db := seed(t, g, c)
	worker := &fakeWorker{}
	if row.Worker {
		worker.answer = goldenAnswer(t, g, c)
	}
	shell, _ := newShell(t, g, c, db, worker)
	resp := shell.Serve(context.Background(), request(t, g, c))
	want := refused(row.Lab).answer()
	if resp.Status != want.Status || string(resp.Body) != string(want.Body) {
		t.Errorf("lab answer %d %s, want %d %s", resp.Status, resp.Body, want.Status, want.Body)
	}
	if calls := len(worker.frames); (calls == 1) != row.Worker || calls > 1 {
		t.Errorf("worker called %d times; row says worker=%v", calls, row.Worker)
	}
}

// runLabFix asserts a lab_fix row: the fork's own answer through the worker
// fails the shell's scope check; the lab's worker answer (the ranks recorded
// from the lab runtime in q1_lab_answers.json) is answered as the route's
// envelope with the route's key mapping, and differs from the golden.
func runLabFix(t *testing.T, g *goldenFileT, c *goldenCase, row deviationRow) {
	t.Helper()
	if !row.Worker {
		t.Fatalf("lab_fix row without the worker: %+v", row)
	}
	db := seed(t, g, c)
	fork := &fakeWorker{answer: goldenAnswer(t, g, c)}
	shell, _ := newShell(t, g, c, db, fork)
	resp := shell.Serve(context.Background(), request(t, g, c))
	if want := failed(FailScope).answer(); resp.Status != want.Status || string(resp.Body) != string(want.Body) {
		t.Errorf("the fork's answer: %d %s, want the shell's scope failure", resp.Status, resp.Body)
	}

	ranks := labAnswer(t, c.Name)
	worker := &fakeWorker{answer: func(frame *RetrieveFrame) (*WorkerResult, error) {
		return &WorkerResult{Type: "result", RequestID: frame.RequestID, OK: true, Ranks: ranks}, nil
	}}
	shell, _ = newShell(t, g, c, seed(t, g, c), worker)
	resp = shell.Serve(context.Background(), request(t, g, c))
	if len(worker.frames) != 1 {
		t.Fatalf("worker called %d times", len(worker.frames))
	}
	assertFrame(t, g, c, worker.frames[0], row.Frame)

	// The route's answer of exactly those ranks: code 0, the chunks' keys mapped.
	data := decodeNumbers(t, string(ranks)).(map[string]any)
	for _, item := range data["chunks"].([]any) {
		chunk := item.(map[string]any)
		for from, to := range keyMapping {
			if v, ok := chunk[from]; ok {
				delete(chunk, from)
				chunk[to] = v
			}
		}
	}
	want := map[string]any{"code": json.Number("0"), "data": data}
	if got := decodeNumbers(t, string(resp.Body)); resp.Status != 200 || !reflect.DeepEqual(got, want) {
		t.Errorf("lab answer %d %s\nwant the route's answer of the lab ranks %s", resp.Status, resp.Body, ranks)
	}
	golden := decodeNumbers(t, g.raw(string(c.Response.JSON)))
	if reflect.DeepEqual(golden, want) {
		t.Errorf("the lab answer equals the fork's golden: no lab fix to record")
	}
	labText, goldenText := string(resp.Body), string(c.Response.JSON)
	for _, doc := range row.Dropped {
		if !strings.Contains(goldenText, `"`+doc+`"`) || strings.Contains(labText, g.raw(doc)) {
			t.Errorf("%s: in the golden %v, in the lab answer %v; want only in the golden", doc,
				strings.Contains(goldenText, `"`+doc+`"`), strings.Contains(labText, g.raw(doc)))
		}
	}
}

// labAnswer is the lab worker's ranks for a golden case.
func labAnswer(t *testing.T, name string) json.RawMessage {
	t.Helper()
	raw, err := os.ReadFile(labAnswersFile)
	if err != nil {
		t.Fatal(err)
	}
	var file struct {
		Answers map[string]json.RawMessage `json:"answers"`
	}
	if err := json.Unmarshal(raw, &file); err != nil {
		t.Fatal(err)
	}
	ranks, ok := file.Answers[name]
	if !ok {
		t.Fatalf("no lab answer for %q in %s", name, labAnswersFile)
	}
	return ranks
}
