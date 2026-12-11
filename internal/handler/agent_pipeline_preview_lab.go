package handler

import (
	"context"
	"fmt"
	"net/http"

	"github.com/gin-gonic/gin"
	"github.com/google/uuid"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion"
	pipelinepkg "ragflow/internal/ingestion/pipeline"
	"ragflow/internal/ingestion/task"
	"ragflow/internal/license"
)

// labPipelinePreview carries the lab's pipeline-preview state on AgentHandler.
type labPipelinePreview struct {
	// newExecutor builds the pipeline executor for a preview run. Defaults to
	// task.NewPipelineExecutor over labPreviewDeps; tests inject a fake so the
	// preview path can be driven without a real canvas/DSL.
	newExecutor func(taskCtx *task.TaskContext, canvasID string, docBulkSize int) (debugExecutor, error)
}

// debugExecutor is the minimal executor surface runCanvasPipelineDebug needs.
// It is an interface (not *task.PipelineExecutor) so tests can substitute a
// fake that emits progress through the attached sink. *task.PipelineExecutor
// satisfies it.
type debugExecutor interface {
	WithProgressSink(sink pipelinepkg.ProgressSink) *task.PipelineExecutor
	Execute(ctx context.Context) (*task.PipelineResult, error)
}

// The four dependency getters of the default preview executor. They are
// variables so a test can replace them with sentinels and check the bundle.
var (
	labPreviewEngine = engine.Get
	labPreviewDB     = func() *gorm.DB { return dao.DB }
	labPreviewMQ     = engine.GetMessageQueueEngine
	labPreviewKV     = kvrocks.Get
)

// labPreviewDeps is the dependency bundle of a preview executor: the same four
// clients the ingestor runs with. A preview has no knowledgebase, so the
// executor never writes through them.
func labPreviewDeps() *ingestion.Deps {
	return &ingestion.Deps{
		Engine: labPreviewEngine(),
		DB:     labPreviewDB(),
		MQ:     labPreviewMQ(),
		KV:     labPreviewKV(),
	}
}

// labInitPipelinePreview installs the default preview executor factory.
func (h *AgentHandler) labInitPipelinePreview() {
	h.newExecutor = func(taskCtx *task.TaskContext, canvasID string, docBulkSize int) (debugExecutor, error) {
		return task.NewPipelineExecutor(taskCtx, canvasID, docBulkSize, labPreviewDeps())
	}
}

// WithNewExecutor overrides the pipeline executor factory used by
// runCanvasPipelineDebug. Tests inject a fake that emits progress through the
// attached sink without a real canvas/DSL.
func (h *AgentHandler) WithNewExecutor(f func(taskCtx *task.TaskContext, canvasID string, docBulkSize int) (debugExecutor, error)) *AgentHandler {
	h.newExecutor = f
	return h
}

// labRunPipelinePreview serves the pipeline preview on chat/completions: a
// synchronous, side-effect-free run of a dataflow canvas over one uploaded
// file that returns the parsed chunks inline. Only a dataflow_canvas row is
// previewed; an agent canvas holding ingestion components is refused, as the
// community edition never ran it.
func (h *AgentHandler) labRunPipelinePreview(c *gin.Context, user *entity.User, req *agentChatCompletionsRequest, cv *entity.UserCanvas) {
	if cv == nil || cv.CanvasCategory != "dataflow_canvas" {
		respondFeatureDisabled(c, fmt.Errorf("%w: pipeline preview runs only on a dataflow canvas", license.ErrFeatureDisabled))
		return
	}
	fileName, fileData := h.extractChatDebugFile(c.Request.Context(), req.Files)
	if len(fileData) == 0 {
		common.RespondError(c, common.CodeDataError, "dataflow debug requires an uploaded file")
		return
	}
	result, err := h.runCanvasPipelineDebug(c.Request.Context(), user, req.AgentID, fileName, fileData)
	labRespondWithDebugResult(c, result, err)
}

// runCanvasPipelineDebug runs a dataflow canvas synchronously over one file.
// The preview log (including the terminal END marker) is flushed to Redis
// BEFORE this method returns, so the message_id it yields is for replay —
// re-fetching the log after a page refresh or from a shared link — not for
// incremental streaming; the front-end's poll receives a finished log on the
// first request.
//
// It performs no persistence (no storage upload, index insert, or pipeline
// log) because the preview context carries no KB (KB.ID == ""), the single
// preview signal used across the ingestion pipeline.
func (h *AgentHandler) runCanvasPipelineDebug(ctx context.Context, user *entity.User,
	canvasID, fileName string, fileData []byte) (*task.PipelineResult, error) {
	// messageID is the polling key the front-end reads from the run response
	// (web/src/pages/agent/hooks/use-run-dataflow.ts) to fetch the preview log.
	// It is generated up-front so the response always carries a stable key.
	messageID := uuid.New().String()

	taskCtx := task.NewDebugTaskContext(user.ID, canvasID, fileName, fileData)

	exec, err := h.newExecutor(taskCtx, canvasID, 0)
	if err != nil {
		return nil, err
	}

	// Attach a sink that records component progress into the
	// [{component_id, trace}] array the front-end polls for.
	sink := task.NewDebugLogSink(canvasID, messageID, h.redisStore)
	exec.WithProgressSink(sink)

	result, runErr := exec.Execute(ctx)
	// Flush even on error so the front-end can poll the failure log; the END
	// marker carries the error and keeps the run detectable as finished.
	sink.Flush(ctx, runErr)
	if result == nil {
		// The executor may return (nil, err) on failure; synthesize a result so
		// the polling key survives to the response and the front-end can still
		// reach the failure log written just above.
		result = &task.PipelineResult{}
	}
	result.MessageID = messageID
	return result, runErr
}

// labRespondWithDebugResult writes the outcome of a pipeline preview run. On
// success it returns the message_id (the polling key) together with the
// produced chunks; empty chunk slices become `[]`. On a run error it keeps the
// message_id in data with CodeServerError, so the front-end can open the
// failure log (data.data.message_id); a feature-disabled error answers 403.
func labRespondWithDebugResult(c *gin.Context, result *task.PipelineResult, err error) {
	messageID := ""
	var chunks []map[string]any
	if result != nil {
		messageID = result.MessageID
		chunks = result.Chunks
	}
	if err != nil {
		if respondFeatureDisabled(c, err) {
			return
		}
		common.Respond(c, http.StatusOK, common.CodeServerError, gin.H{"message_id": messageID}, err.Error())
		return
	}
	if len(chunks) == 0 {
		chunks = []map[string]any{}
	}
	common.RespondSuccess(c, gin.H{"message_id": messageID, "chunks": chunks}, "success")
}

// extractChatDebugFile pulls the first uploaded file from a chat/completions
// request into (fileName, bytes) for a preview run. chat/completions `files`
// are storage references (id/name/created_by); the raw bytes are fetched from
// the per-user downloads bucket via the file service, which reads the user
// from ctx. When no usable file is present it returns a default name and a nil
// slice; the caller refuses the run.
func (h *AgentHandler) extractChatDebugFile(ctx context.Context, files []map[string]interface{}) (string, []byte) {
	if len(files) == 0 {
		return "debug", nil
	}
	fd := files[0]
	name, _ := fd["name"].(string)
	id, _ := fd["id"].(string)
	if id == "" {
		if name == "" {
			return "debug", nil
		}
		return name, nil
	}
	data, err := h.fileService.DownloadAgentFile(ctx, id)
	if err != nil || len(data) == 0 {
		if name == "" {
			return "debug", nil
		}
		return name, nil
	}
	if name == "" {
		name = "debug"
	}
	return name, data
}

// labMergePipelinePreviewResult attaches the separately stored preview result
// (END output and result DSL) to the END marker of a decoded log. The result
// payload lives under its own key so a large result DSL cannot evict
// component entries from the timeline.
func (h *AgentHandler) labMergePipelinePreviewResult(ctx context.Context, canvasID, messageID string, logs any) {
	if resultPayload, err := h.redisGet(ctx, task.DebugResultKey(canvasID, messageID)); err == nil {
		task.MergeDebugResultPayload(logs, resultPayload)
	}
}
