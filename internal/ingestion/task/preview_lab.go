package task

import (
	"context"
	"strings"
	"time"

	"github.com/google/uuid"

	"ragflow/internal/entity"
	"ragflow/internal/ingestion/component"
	"ragflow/internal/ingestion/component/globals"
	pipelinepkg "ragflow/internal/ingestion/pipeline"
	indexdoc "ragflow/internal/ingestion/task/indexdoc"
)

// DebugChunkCapDefault is the number of leading chunks a pipeline preview keeps
// when the pipeline contains a chunker node. The preview is a fast,
// side-effect-free check, so it surfaces only the first few chunks rather than
// the whole document. The cap travels via run inputs → CanvasState.Globals →
// the chunker decorator (globals.DebugChunkCap), and is injected by the
// executor only for a preview run. An explicit caller-supplied cap is
// respected (see injectDebugChunkCap).
const DebugChunkCapDefault = 3

// debugPageCapPages is the number of leading pages a pipeline preview parses.
// The preview must return fast, so the parser is capped to the first few
// pages. The cap is the 1-indexed inclusive range [1, debugPageCapPages],
// matching the ParserConfig[cpnID][filetype]["pages"] shape.
const debugPageCapPages = 2

// labPipelinePreviewResult carries the preview-only fields of PipelineResult.
// Go does not allow promoted fields as keys of a composite literal, so callers
// build the result first and then assign Chunks and MessageID.
type labPipelinePreviewResult struct {
	// Chunks is populated only for a preview run.
	Chunks []map[string]any
	// MessageID is the polling key for the preview-run log. The front-end
	// reads it from the run response and polls GET /agents/:id/logs/:message_id;
	// it is empty for persist runs.
	MessageID string
}

// NewDebugTaskContext builds an in-memory TaskContext for a pipeline-preview
// request. The returned context is intentionally side-effect free:
//
//   - It carries no knowledgebase: KB.ID and Doc.KbID are empty. kb_id == "" is
//     the single preview signal used throughout the ingestion pipeline (the
//     tokenizer skips embedding, the chunker skips image upload, the executor
//     skips the persist stage). Ingestion always supplies a KB
//     (LoadFromIngestionTask), so this branch is never reached there.
//   - Doc.ID is a fresh uuid (a throwaway marker, not a persisted row); it
//     only needs to be non-empty for the executor's input validation.
//   - The parser page cap is injected at run time by the executor via Run's
//     override_params channel, keyed by the Parser component's cpnID and the
//     file's family (see labPreparePreviewInputs). It does NOT live in
//     ParserConfig as a flat key, because flat keys are dropped by
//     override_params merging and never reach the parser.
//
// fileData is the raw bytes of the uploaded document. It is stored on
// TaskContext.File and threaded into the pipeline run as the "file" / "binary"
// input.
func NewDebugTaskContext(tenantID, canvasID, fileName string, fileData []byte) *TaskContext {
	doc := entity.Document{
		ID:   uuid.New().String(),
		KbID: "",
		Name: &fileName,
	}
	if suffix, docType := deriveDocSuffixAndType(fileName); suffix != "" {
		doc.Suffix = suffix
		doc.Type = docType
	}

	return &TaskContext{
		Doc:        doc,
		KB:         entity.Knowledgebase{ID: ""},
		Tenant:     entity.Tenant{ID: tenantID},
		PipelineID: canvasID,
		File:       fileData,
	}
}

// isPreviewRun reports whether this context is a pipeline-preview context. A
// preview context carries no knowledgebase (KB.ID == "", forced by
// NewDebugTaskContext). Ingestion always supplies a KB (LoadFromIngestionTask
// follows doc -> kb), so KB.ID == "" occurs only for a preview. A preview must
// produce no persistent side effect: the executor skips the persist stage, the
// tokenizer skips embedding, and the chunker skips image upload.
func (t *TaskContext) isPreviewRun() bool {
	return t.KB.ID == ""
}

// deriveDocSuffixAndType extracts the file extension (e.g. ".pdf") and a
// lower-cased document type from a file name. It is best-effort: when the
// name has no usable extension both return "".
func deriveDocSuffixAndType(fileName string) (suffix, docType string) {
	dot := strings.LastIndex(fileName, ".")
	if dot < 0 || dot == len(fileName)-1 {
		return "", ""
	}
	ext := strings.ToLower(fileName[dot+1:])
	return "." + ext, ext
}

// labPreviewOutput builds the PipelineResult of a preview run. It surfaces the
// pipeline's chunks so the preview endpoint can render them, but performs no
// DB/index writes. Run-scoped cache state is purged before the preview is
// returned. handled is false for a persist run.
func (s *PipelineExecutor) labPreviewOutput(ctx context.Context, pipelineOutput map[string]any, start time.Time) (*PipelineResult, bool) {
	if !s.taskCtx.isPreviewRun() {
		return nil, false
	}
	s.purgeRunState(ctx)
	chunks := indexdoc.NormalizeChunks(pipelineOutput)
	result := &PipelineResult{
		DocID:            s.taskCtx.Doc.ID,
		KbID:             s.taskCtx.Doc.KbID,
		ChunkCount:       countOriginalChunkIDs(chunks),
		TokenConsumption: indexdoc.GetEmbeddingTokenConsumption(pipelineOutput),
		Duration:         time.Since(start).Seconds(),
	}
	result.Chunks = chunks
	return result, true
}

// labPreviewTaskID is the run-state scope of a preview run, which has no
// ingestion task row.
func (s *PipelineExecutor) labPreviewTaskID() string {
	if s.taskCtx.isPreviewRun() {
		return "pipeline_" + s.taskCtx.Doc.ID
	}
	return ""
}

// labPreparePreviewInputs adds the preview-only run inputs and returns the
// parserConfig to run with. A preview run has no DB document row, so the parser
// cannot resolve its bytes via doc_id → storage: the uploaded bytes go in as
// `binary` (what the parser reads) with the doc name and type so family
// detection works. The chunk cap travels through the run inputs (seeded into
// CanvasState.Globals, read by the chunker decorator); the page cap through
// override_params keyed by the Parser cpnID and the file's family. A persist
// run gets neither and parserConfig is returned unchanged.
func (s *PipelineExecutor) labPreparePreviewInputs(dsl string, inputs map[string]any, parserConfig map[string]any) map[string]any {
	if !s.taskCtx.isPreviewRun() {
		return parserConfig
	}
	if s.taskCtx.File != nil {
		inputs["file"] = s.taskCtx.File
		inputs["binary"] = s.taskCtx.File
	}
	if s.taskCtx.Doc.Name != nil && *s.taskCtx.Doc.Name != "" {
		inputs["name"] = *s.taskCtx.Doc.Name
	}
	if s.taskCtx.Doc.Type != "" {
		inputs["file_type"] = s.taskCtx.Doc.Type
	}
	injectDebugChunkCap(inputs)
	return pipelinepkg.BuildParserPageCapOverride(
		parserConfig, []byte(dsl), s.taskCtx.Doc.Type,
		debugPageCapPages, component.ComponentNameParser, component.ParserFileFamily)
}

// labPublishPreviewResult hands the full result DSL with business data
// (includeOutputs=true) to a ResultSink, so the front-end "View result" page
// renders parsed chunks from Redis. Only the preview log sink is a ResultSink;
// persist sinks are not, so nothing is handed anywhere on the persist path and
// the persisted log DSL stays definition-only.
func (s *PipelineExecutor) labPublishPreviewResult(dsl string, output map[string]any) {
	if rs, ok := s.progressSink.(ResultSink); ok {
		if previewDSL, e := BuildDebugResultDSL(dsl, output, true); e == nil {
			rs.SetResult(previewDSL, output)
		}
	}
}

// injectDebugChunkCap sets the preview chunk cap on the run inputs when not
// already present. An existing value (a caller-supplied override) is
// respected, mirroring BuildParserPageCapOverride's respect for an explicit
// page cap. A nil inputs map is initialized, so callers may pass a concrete or
// nil map.
func injectDebugChunkCap(inputs map[string]any) map[string]any {
	if inputs == nil {
		inputs = map[string]any{}
	}
	if _, ok := inputs[globals.DebugChunkCapKey]; !ok {
		inputs[globals.DebugChunkCapKey] = DebugChunkCapDefault
	}
	return inputs
}
