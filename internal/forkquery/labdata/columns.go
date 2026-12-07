package labdata

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/service"
	"ragflow/internal/service/dataset"
	"ragflow/internal/visioncanonical"
)

// The column maps: how each production row becomes a lab row. Every
// production column is either copied, rewritten or named in the drop list;
// an unlisted column fails the map (schema drift is an error, not a gap).

// LabEmail is the copied user's lab email (no production credential).
const LabEmail = "tcm-copy@lab.invalid"

// EgressBaseURL replaces every production model base_url (invariant L14).
const EgressBaseURL = "http://model-egress:18080"

// labParserIDs is the parser list the lab's register path writes.
const labParserIDs = "naive:General,qa:Q&A,manual:Manual,table:Table,paper:Research Paper,book:Book,laws:Laws,presentation:Presentation,picture:Picture,one:One,audio:Audio,email:Email,tag:Tag"

// TenantDefaults are the default model names the lab's register path writes
// (service_conf user_default_llm; empty when the lab config has none).
type TenantDefaults struct {
	LLMID, EmbdID, ASRID, Img2TxtID, RerankID, TTSID, OCRID string
}

// ColumnMaps documents the maps as implemented, for the manifest and the
// report.
var ColumnMaps = map[string]string{
	"knowledgebase":          "copy lab columns; vision_generation copied (the exported vision collection names carry it); parser_id canonical (naive->general); parser_config rebuilt as CreateDataset writes it (builtin DSL + parent_child); doc_num/chunk_num/token_num recomputed from the copy; every *_task_id/*_task_finish_at NULL; drop visual_graph_task_id, structure_task_id, structure_task_finish_at",
	"document":               "copy lab columns; parser_id canonical; parser_config verbatim (production per-document snapshot); progress 1 (asserted); chunk_num = copied text points; token_num production; pipeline_id NULL; drop run, meta_fields; drop artifact_enrichment_version on purpose: the copied points are re-parsed in the lab and a copied stamp would skip the lab's enrichment follow-up on content it never enriched",
	"file":                   "verbatim (92 files + 5 folders; root parent_id = id asserted)",
	"file2document":          "verbatim",
	"tenant":                 "id and name from production; parser_ids lab literal; credit 512; status 1; drop the model default columns (the lab stores them on the owner user_tenant row) and vision_retrieval_id, tenant_vision_retrieval_id, vision_rerank_id, tenant_vision_rerank_id",
	"user":                   "id and nickname from production; email tcm-copy@lab.invalid; password/access_token NULL (set through the lab API); other columns the lab register defaults",
	"user_tenant":            "verbatim (owner row); model defaults as the lab register path (user_default_llm or empty); tenant_*_id NULL",
	"tenant_model_provider":  "verbatim (HuggingFace)",
	"tenant_model_instance":  "the default instance only; id/name/provider/status verbatim; api_key never exported, written empty; extra verbatim except base_url = http://model-egress:18080, asserted to name no other endpoint",
	"tenant_model":           "verbatim (the rows the refs use: each dataset's tenant_embd_id and the vision_retrieval_id model, all on the default instance); extra asserted to name no endpoint",
	"system_settings":        "verbatim (qdrant.text_lexical_migration.<text collection>)",
	"fork_dataset_profile":   "profile fork-python-v1; parser_config = production knowledgebase.parser_config (flat); vision_settings through ForkProfileDAO.SetVisionSettings from the four visioncanonical keys",
	"fork_document_config":   "doc_id, kb_id; parser_config = production document.parser_config",
	"fork_object_inventory":  "one row per copied img_id/display_img_id object; task_id = the import marker (G1: sources and thumbnails not inventoried)",
	"ingestion_task":         "new row per document (id fixed per export and document): status COMPLETED, user_id = tenant, component_total 2, schema NULL, pipeline_log_id -> pipeline_operation_log (as forkrun records a finished parse); no task ledger rows",
	"pipeline_operation_log": "new row per document: run_count 1, operation_status 3, task_type Parse, dsl {}, pipeline_title = parser_id, source_from = source_type before '/', avatar = thumbnail, progress/process_* from the document",
	"ingestion_task_log":     "queued and running messages, two lifecycle rows (import points, import objects), terminal 'Task completed.'",
}

type colReader struct {
	table string
	row   Row
	used  map[string]bool
	errs  []error
}

func newColReader(table string, row Row) *colReader {
	return &colReader{table: table, row: row, used: map[string]bool{}}
}

func (c *colReader) ptr(col string) *string {
	c.used[col] = true
	v, ok := c.row[col]
	if !ok {
		c.errs = append(c.errs, fmt.Errorf("%s: column %s missing", c.table, col))
		return nil
	}
	if v == nil {
		return nil
	}
	s := *v
	return &s
}

func (c *colReader) str(col string) string {
	if v := c.ptr(col); v != nil {
		return *v
	}
	return ""
}

func (c *colReader) int64(col string) int64 {
	s := c.str(col)
	if s == "" {
		return 0
	}
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		c.errs = append(c.errs, fmt.Errorf("%s: column %s %q is not an integer", c.table, col, s))
	}
	return n
}

// visionGeneration reads knowledgebase.vision_generation through
// rowVisionGeneration and marks the column used.
func (c *colReader) visionGeneration() int32 {
	c.used["vision_generation"] = true
	n, err := rowVisionGeneration(c.row)
	if err != nil {
		c.errs = append(c.errs, fmt.Errorf("%s: %w", c.table, err))
		return 0
	}
	return int32(n)
}

// rowVisionGeneration is the one parse of a knowledgebase row's
// vision_generation (production INT NOT NULL DEFAULT 0), which names the
// dataset's vision collection: a missing column, NULL, an empty or
// non-integer value and a value outside 0..MaxVisionGeneration are errors,
// never generation 0.
func rowVisionGeneration(row Row) (int64, error) {
	v, ok := row["vision_generation"]
	if !ok {
		return 0, errors.New("column vision_generation missing")
	}
	if v == nil {
		return 0, errors.New("column vision_generation is NULL")
	}
	n, err := strconv.ParseInt(*v, 10, 64)
	if err != nil {
		return 0, fmt.Errorf("column vision_generation %q is not an integer", *v)
	}
	if n < 0 || n > qdrant.MaxVisionGeneration {
		return 0, fmt.Errorf("column vision_generation %d outside 0..%d", n, qdrant.MaxVisionGeneration)
	}
	return n, nil
}

// visionGenerations maps each knowledgebase row's id to its vision
// generation.
func visionGenerations(kbs []Row) (map[string]int64, error) {
	out := make(map[string]int64, len(kbs))
	for _, kb := range kbs {
		n, err := rowVisionGeneration(kb)
		if err != nil {
			return nil, fmt.Errorf("dataset %s: %w", kb.Val("id"), err)
		}
		out[kb.Val("id")] = n
	}
	return out, nil
}

func (c *colReader) int64ptr(col string) *int64 {
	if c.ptr(col) == nil {
		return nil
	}
	n := c.int64(col)
	return &n
}

func (c *colReader) float(col string) float64 {
	s := c.str(col)
	if s == "" {
		return 0
	}
	f, err := strconv.ParseFloat(s, 64)
	if err != nil {
		c.errs = append(c.errs, fmt.Errorf("%s: column %s %q is not a number", c.table, col, s))
	}
	return f
}

func (c *colReader) timePtr(col string) *time.Time {
	v := c.ptr(col)
	if v == nil || *v == "" {
		return nil
	}
	t, err := parseSQLTime(*v)
	if err != nil {
		c.errs = append(c.errs, fmt.Errorf("%s: column %s: %w", c.table, col, err))
		return nil
	}
	return &t
}

func (c *colReader) jsonMap(col string) entity.JSONMap {
	s := c.str(col)
	if s == "" {
		return entity.JSONMap{}
	}
	value, err := decodeNumbers([]byte(s))
	if err != nil {
		c.errs = append(c.errs, fmt.Errorf("%s: column %s is not JSON: %w", c.table, col, err))
		return nil
	}
	m, ok := value.(map[string]any)
	if !ok {
		c.errs = append(c.errs, fmt.Errorf("%s: column %s is not a JSON object", c.table, col))
		return nil
	}
	return entity.JSONMap(m)
}

func (c *colReader) base() entity.BaseModel {
	return entity.BaseModel{CreateTime: c.int64ptr("create_time"), CreateDate: c.timePtr("create_date"),
		UpdateTime: c.int64ptr("update_time"), UpdateDate: c.timePtr("update_date")}
}

func (c *colReader) drop(cols ...string) {
	for _, col := range cols {
		c.used[col] = true
	}
}

// done fails on any production column the map neither read nor dropped.
func (c *colReader) done() error {
	var unknown []string
	for col := range c.row {
		if !c.used[col] {
			unknown = append(unknown, col)
		}
	}
	sort.Strings(unknown)
	if len(unknown) > 0 {
		c.errs = append(c.errs, fmt.Errorf("%s: production columns not in the column map: %s", c.table, strings.Join(unknown, ", ")))
	}
	return errors.Join(c.errs...)
}

func parseSQLTime(s string) (time.Time, error) {
	for _, layout := range []string{"2006-01-02 15:04:05.999999", "2006-01-02 15:04:05", "2006-01-02T15:04:05Z07:00", "2006-01-02"} {
		if t, err := time.ParseInLocation(layout, s, time.Local); err == nil {
			return t, nil
		}
	}
	return time.Time{}, fmt.Errorf("%q is not a datetime", s)
}

func strPtr(s string) *string { return &s }

// canonicalParserID maps the fork's legacy parser id to the lab's builtin
// pipeline id ("naive" -> "general"), as the dataset create path stores it.
func canonicalParserID(parserID string) string {
	if canonical, ok := entity.BuiltinParserAliases()[parserID]; ok {
		return canonical
	}
	return parserID
}

// KBCounts are the recomputed dataset counters.
type KBCounts struct {
	DocNum, ChunkNum, TokenNum int64
}

func mapKnowledgebase(row Row, counts KBCounts, parserConfig entity.JSONMap) (*entity.Knowledgebase, error) {
	c := newColReader("knowledgebase", row)
	status := c.str("status")
	kb := &entity.Knowledgebase{
		ID: c.str("id"), Avatar: c.ptr("avatar"), TenantID: c.str("tenant_id"), Name: c.str("name"),
		Language: c.ptr("language"), Description: c.ptr("description"), EmbdID: c.str("embd_id"),
		TenantEmbdID: c.ptr("tenant_embd_id"), Permission: c.str("permission"), CreatedBy: c.str("created_by"),
		UserID: resourceOwner(c.str("created_by"), c.str("tenant_id")),
		DocNum: counts.DocNum, TokenNum: counts.TokenNum, ChunkNum: counts.ChunkNum,
		SimilarityThreshold: c.float("similarity_threshold"), VectorSimilarityWeight: c.float("vector_similarity_weight"),
		ParserID: canonicalParserID(c.str("parser_id")), Pagerank: c.int64("pagerank"), ParserConfig: parserConfig,
		VisionGeneration: c.visionGeneration(), Status: &status, BaseModel: c.base(),
	}
	if pipelineID := c.str("pipeline_id"); pipelineID != "" {
		return nil, fmt.Errorf("knowledgebase %s has pipeline_id %q; only builtin parsers are copied", kb.ID, pipelineID)
	}
	c.drop("parser_config", "doc_num", "token_num", "chunk_num",
		"graphrag_task_id", "graphrag_task_finish_at", "raptor_task_id", "raptor_task_finish_at",
		"mindmap_task_id", "mindmap_task_finish_at", "wiki_task_id", "wiki_task_finish_at",
		"skill_task_id", "skill_task_finish_at", "structure_graph_task_id", "structure_graph_task_finish_at",
		"structure_mindmap_task_id", "structure_mindmap_task_finish_at", "timeline_task_id", "timeline_task_finish_at",
		"session_graph_task_id", "session_graph_task_finish_at", "session_essence_task_id", "session_essence_task_finish_at",
		"visual_graph_task_id", "structure_task_id", "structure_task_finish_at",
		// inv-230: production's published dataset structure pairs; the lab does not copy them (revendor_r36).
		"structure_published")
	if err := c.done(); err != nil {
		return nil, err
	}
	return kb, nil
}

func mapDocument(row Row, chunkNum int64) (*entity.Document, error) {
	c := newColReader("document", row)
	status := c.str("status")
	doc := &entity.Document{
		ID: c.str("id"), Thumbnail: c.ptr("thumbnail"), KbID: c.str("kb_id"), ParserID: canonicalParserID(c.str("parser_id")),
		ParserConfig: c.jsonMap("parser_config"), SourceType: c.str("source_type"), Type: c.str("type"),
		CreatedBy: c.str("created_by"), UserID: c.str("created_by"), Name: c.ptr("name"), Location: c.ptr("location"), Size: c.int64("size"),
		TokenNum: c.int64("token_num"), ChunkNum: chunkNum, Progress: c.float("progress"), ProgressMsg: c.ptr("progress_msg"),
		ProcessBeginAt: c.timePtr("process_begin_at"), ProcessDuration: c.float("process_duration"),
		ContentHash: c.ptr("content_hash"), Suffix: c.str("suffix"), Status: &status, BaseModel: c.base(),
	}
	if run := c.str("run"); run != "3" {
		return nil, fmt.Errorf("document %s has run %q, not '3'", doc.ID, run)
	}
	if doc.Progress != 1 {
		return nil, fmt.Errorf("document %s has progress %v, not 1", doc.ID, doc.Progress)
	}
	if pipelineID := c.str("pipeline_id"); pipelineID != "" {
		return nil, fmt.Errorf("document %s has pipeline_id %q", doc.ID, pipelineID)
	}
	c.drop("chunk_num", "meta_fields", "artifact_enrichment_version")
	if err := c.done(); err != nil {
		return nil, err
	}
	return doc, nil
}

func mapFile(row Row) (*entity.File, error) {
	c := newColReader("file", row)
	f := &entity.File{ID: c.str("id"), ParentID: c.str("parent_id"), TenantID: c.str("tenant_id"), CreatedBy: c.str("created_by"),
		UserID: resourceOwner(c.str("created_by"), c.str("tenant_id")),
		Name:   c.str("name"), Location: c.ptr("location"), Size: c.int64("size"), Type: c.str("type"), SourceType: c.str("source_type"),
		BaseModel: c.base()}
	if err := c.done(); err != nil {
		return nil, err
	}
	return f, nil
}

func mapFile2Document(row Row) (*entity.File2Document, error) {
	c := newColReader("file2document", row)
	f := &entity.File2Document{ID: c.str("id"), FileID: c.ptr("file_id"), DocumentID: c.ptr("document_id"), BaseModel: c.base()}
	if err := c.done(); err != nil {
		return nil, err
	}
	return f, nil
}

func mapTenant(row Row) (*entity.Tenant, error) {
	c := newColReader("tenant", row)
	status := "1"
	t := &entity.Tenant{ID: c.str("id"), Name: c.ptr("name"), ParserIDs: labParserIDs, Credit: 512, Status: &status, BaseModel: c.base()}
	c.drop("public_key", "llm_id", "embd_id", "asr_id", "img2txt_id", "rerank_id", "tts_id", "parser_ids", "credit", "status",
		"tenant_llm_id", "tenant_embd_id", "tenant_asr_id", "tenant_img2txt_id", "tenant_rerank_id", "tenant_tts_id",
		"ocr_id", "tenant_ocr_id", "vision_retrieval_id", "tenant_vision_retrieval_id", "vision_rerank_id", "tenant_vision_rerank_id")
	if err := c.done(); err != nil {
		return nil, err
	}
	return t, nil
}

func mapUser(row Row) (*entity.User, error) {
	c := newColReader("user", row)
	status, language, color, timezone, channel, superuser := "1", "English", "Bright", "UTC+8\tAsia/Shanghai", "password", false
	u := &entity.User{ID: c.str("id"), Nickname: c.str("nickname"), Email: LabEmail, Language: &language, ColorSchema: &color,
		Timezone: &timezone, IsAuthenticated: "1", IsActive: "1", IsAnonymous: "0", LoginChannel: &channel, Status: &status,
		IsSuperuser: &superuser, BaseModel: c.base()}
	if _, exported := row["password"]; exported {
		return nil, errors.New("user: the password column must not be exported")
	}
	if _, exported := row["access_token"]; exported {
		return nil, errors.New("user: the access_token column must not be exported")
	}
	if err := c.done(); err != nil {
		return nil, err
	}
	return u, nil
}

// mapUserTenant maps the owner row, which carries the tenant's default models
// (the lab register path's).
func mapUserTenant(row Row, defaults TenantDefaults) (*entity.UserTenant, error) {
	c := newColReader("user_tenant", row)
	ut := &entity.UserTenant{ID: c.str("id"), UserID: c.str("user_id"), TenantID: c.str("tenant_id"), Role: c.str("role"),
		InvitedBy: c.str("invited_by"), Status: c.ptr("status"), BaseModel: c.base(),
		LLMID: defaults.LLMID, EmbdID: defaults.EmbdID, ASRID: defaults.ASRID, Img2TxtID: defaults.Img2TxtID,
		RerankID: defaults.RerankID, TTSID: strPtr(defaults.TTSID), OCRID: strPtr(defaults.OCRID)}
	if ut.Role != "owner" {
		return nil, fmt.Errorf("user_tenant %s has role %q, not owner", ut.ID, ut.Role)
	}
	if err := c.done(); err != nil {
		return nil, err
	}
	return ut, nil
}

func mapProvider(row Row) (*entity.TenantModelProvider, error) {
	c := newColReader("tenant_model_provider", row)
	p := &entity.TenantModelProvider{ID: c.str("id"), ProviderName: c.str("provider_name"), TenantID: c.str("tenant_id"), BaseModel: c.base()}
	if err := c.done(); err != nil {
		return nil, err
	}
	return p, nil
}

func mapInstance(row Row) (*entity.TenantModelInstance, error) {
	c := newColReader("tenant_model_instance", row)
	if _, exported := row["api_key"]; exported {
		return nil, errors.New("tenant_model_instance: the api_key column must not be exported")
	}
	// Only base_url changes; every other extra key is kept and then checked.
	extraMap := c.jsonMap("extra")
	if extraMap == nil {
		return nil, c.done()
	}
	extraMap["base_url"] = EgressBaseURL
	extra, err := json.Marshal(extraMap)
	if err != nil {
		return nil, err
	}
	inst := &entity.TenantModelInstance{ID: c.str("id"), InstanceName: c.str("instance_name"), ProviderID: c.str("provider_id"),
		APIKey: "", Status: c.str("status"), Extra: string(extra), BaseModel: c.base()}
	if inst.InstanceName != "default" {
		return nil, fmt.Errorf("tenant_model_instance %s is %q, not the default instance", inst.ID, inst.InstanceName)
	}
	if err := c.done(); err != nil {
		return nil, err
	}
	if err := assertNoProductionHost(inst.Extra); err != nil {
		return nil, fmt.Errorf("tenant_model_instance %s: %w", inst.ID, err)
	}
	return inst, nil
}

func mapTenantModel(row Row) (*entity.TenantModel, error) {
	c := newColReader("tenant_model", row)
	m := &entity.TenantModel{ID: c.str("id"), ModelName: c.str("model_name"), ProviderID: c.str("provider_id"), InstanceID: c.str("instance_id"),
		ModelType: int(c.int64("model_type")), Status: c.str("status"), Extra: c.str("extra"), BaseModel: c.base()}
	if err := c.done(); err != nil {
		return nil, err
	}
	if err := assertNoProductionHost(m.Extra); err != nil {
		return nil, fmt.Errorf("tenant_model %s: %w", m.ID, err)
	}
	return m, nil
}

// hostPort matches a bare "host:port" address.
var hostPort = regexp.MustCompile(`^[A-Za-z0-9.\-]+:[0-9]+$`)

// assertNoProductionHost refuses a model extra that names any endpoint (a URL
// or a host:port, at any depth) other than the egress forwarder.
func assertNoProductionHost(extra string) error {
	if extra == "" {
		return nil
	}
	value, err := decodeNumbers([]byte(extra))
	if err != nil {
		return fmt.Errorf("extra is not JSON: %w", err)
	}
	var check func(path string, v any) error
	check = func(path string, v any) error {
		switch v := v.(type) {
		case map[string]any:
			for _, k := range sortedKeys(v) {
				if err := check(path+"."+k, v[k]); err != nil {
					return err
				}
			}
		case []any:
			for i, item := range v {
				if err := check(fmt.Sprintf("%s[%d]", path, i), item); err != nil {
					return err
				}
			}
		case string:
			if (strings.Contains(v, "://") || hostPort.MatchString(strings.TrimSpace(v))) && v != EgressBaseURL {
				return fmt.Errorf("%s names endpoint %q", path, v)
			}
		}
		return nil
	}
	return check("extra", value)
}

func mapSystemSetting(row Row) (*entity.SystemSettings, error) {
	c := newColReader("system_settings", row)
	s := &entity.SystemSettings{Name: c.str("name"), Source: c.str("source"), DataType: c.str("data_type"), Value: c.str("value"), BaseModel: c.base()}
	if err := c.done(); err != nil {
		return nil, err
	}
	return s, nil
}

// flatParserConfig decodes a production parser_config column.
func flatParserConfig(row Row, table string) (map[string]any, error) {
	c := newColReader(table, row)
	m := c.jsonMap("parser_config")
	if len(c.errs) > 0 {
		return nil, errors.Join(c.errs...)
	}
	return map[string]any(m), nil
}

// labKnowledgebaseParserConfig is the knowledgebase.parser_config column the
// lab's fork create stores for a builtin parser (dataset.UpstreamParserConfig
// with no requested keys: the fork config lives in fork_dataset_profile).
// An import fails on a DSL the create path would only log.
func labKnowledgebaseParserConfig(parserID, tenantLLMID string) (entity.JSONMap, error) {
	if _, err := service.LoadPipelineDSL(context.Background(), false, parserID, nil, nil); err != nil {
		return nil, err
	}
	return dataset.UpstreamParserConfig(context.Background(), parserID, nil, nil, map[string]any{}, tenantLLMID)
}

// visionSettingsFor is the dataset's create-time vision snapshot
// (visioncanonical.VisionSettings) read from production's flat config and
// checked against the exported vision collection: a quantization of none
// means no quantization_config on the multivectors; a sparse mode other than
// off means the sparse vector exists.
func visionSettingsFor(flat map[string]any, visionInfo map[string]any) (map[string]string, error) {
	get := func(key string) string {
		s, _ := flat[key].(string)
		return s
	}
	settings := visioncanonical.VisionSettings{Quantization: get("vision_quantization"), SparseMode: get("vision_sparse_mode"),
		SparseModelID: get("vision_sparse_model_id"), RetrievalID: get("vision_retrieval_id")}
	if enabled, _ := flat["enable_vision_rag"].(bool); !enabled {
		return nil, errors.New("dataset has enable_vision_rag false")
	}
	if settings.RetrievalID == "" {
		return nil, errors.New("dataset has no vision_retrieval_id")
	}
	if settings.SparseMode == "off" || settings.SparseMode == "" {
		settings.SparseModelID = ""
	}
	params := collectionParams(visionInfo)
	vectors, _ := params["vectors"].(map[string]any)
	for _, name := range []string{"vision_dense", "vision_late"} {
		vector, _ := vectors[name].(map[string]any)
		if vector == nil {
			return nil, fmt.Errorf("vision collection has no %s vector", name)
		}
		quantized := vector["quantization_config"] != nil
		if quantized != (settings.Quantization != "" && settings.Quantization != "none") {
			return nil, fmt.Errorf("vision_quantization %q does not match the collection's %s quantization_config", settings.Quantization, name)
		}
	}
	sparse, _ := params["sparse_vectors"].(map[string]any)
	_, hasSparse := sparse["sparse"]
	if hasSparse != (settings.SparseModelID != "") {
		return nil, fmt.Errorf("vision_sparse_mode %q does not match the collection's sparse vector (%v)", settings.SparseMode, hasSparse)
	}
	return settings.Map(), nil
}

// FinishedParse is the record set the lab writes for a finished fork parse
// (ingestion_service.go recordTerminalPipelineLog, ingestion_task_service.go
// ensureRunIdentity/insertEvent), built for an imported document.
type FinishedParse struct {
	Task   *entity.IngestionTask
	Log    *entity.PipelineOperationLog
	Events []map[string]any
}

// finishedParse builds the terminal record: one COMPLETED ingestion_task
// bound to one pipeline_operation_log with operation_status 3, and the event
// rows the run would have produced.
func finishedParse(doc *entity.Document, kb *entity.Knowledgebase, taskID, logID, message string, now time.Time) FinishedParse {
	runCount := 1
	ms := now.UnixMilli()
	date := now.Truncate(time.Second)
	base := entity.BaseModel{CreateTime: &ms, CreateDate: &date, UpdateTime: &ms, UpdateDate: &date}
	name := ""
	if doc.Name != nil {
		name = *doc.Name
	}
	status := "1"
	logRow := &entity.PipelineOperationLog{ID: logID, DocumentID: doc.ID, RunCount: &runCount, TenantID: kb.TenantID, KbID: kb.ID,
		PipelineTitle: strPtr(doc.ParserID), ParserID: doc.ParserID, DocumentName: name, DocumentSuffix: doc.Suffix,
		DocumentType: doc.Type, SourceFrom: strings.SplitN(doc.SourceType, "/", 2)[0], Progress: 1,
		ProcessBeginAt: doc.ProcessBeginAt, ProcessDuration: doc.ProcessDuration, DSL: entity.JSONMap{},
		TaskType: string(entity.PipelineTaskTypeParse), OperationStatus: string(entity.TaskStatusDone), Avatar: doc.Thumbnail,
		Status: &status, BaseModel: base}
	task := &entity.IngestionTask{ID: taskID, UserID: kb.TenantID, DocumentID: doc.ID, DatasetID: kb.ID, Status: common.COMPLETED,
		ComponentTotal: 2, PipelineLogID: strPtr(logID), BaseModel: base}
	event := func(eventType int, component string, phase int, text string) map[string]any {
		return map[string]any{"task_id": taskID, "pipeline_log_id": logID, "checkpoint": entity.JSONMap{}, "phase": phase,
			"event_type": eventType, "component": component, "message": text,
			"create_time": ms, "create_date": date, "update_time": ms, "update_date": date}
	}
	events := []map[string]any{
		event(1, "", 0, "Task is queued..."),
		event(1, "", 0, "Task is running..."),
		event(0, "import points", 1, message),
		event(0, "import objects", 1, message),
		event(2, "", 0, "Task completed."),
	}
	return FinishedParse{Task: task, Log: logRow, Events: events}
}

// resourceOwner is a resource row's user_id as upstream's backfill
// (migrateResourceUserIDs, #21914) derives it: the creator, else the tenant.
func resourceOwner(createdBy, tenantID string) string {
	if createdBy != "" {
		return createdBy
	}
	return tenantID
}
