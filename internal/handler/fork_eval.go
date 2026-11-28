package handler

import (
	"context"
	"errors"
	"io"
	"math/big"
	"net/http"
	"strings"
	"time"

	"ragflow/internal/forkeval/jobs"
	"ragflow/internal/forkeval/py"
	"ragflow/internal/forkeval/store"
	"ragflow/internal/forkeval/symbols"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/permission"
	"ragflow/internal/pyvalue"

	"github.com/gin-gonic/gin"
)

// The lab's refusals of the WP9 routes (wp9_design.md §3.3, §3.4, §8 wire 7).
const (
	refuseEvalStore = "lab refused fork_eval_store: the evaluation stores need fork_sidecar.eval_store"
	refuseProbe     = "lab refused fork_probe: coverage and evaluation need fork_sidecar.probe"
	refuseNotReady  = "lab refused fork_probe: probe workers not ready"
)

// forkEvalMapsDeadline bounds R2's wait for the symbol_maps answer (§3.3a);
// the fetch itself runs detached, within the probe start-up budget.
const forkEvalMapsDeadline = 30 * time.Second

// ForkEvalPermissions is the lab permission checker (Q6, §3.5).
type ForkEvalPermissions interface {
	CheckResource(ctx context.Context, resource permission.ResourceRef, operation permission.Operation) error
}

// ForkEvalDatasets reads a dataset row: its tenant, or found false.
type ForkEvalDatasets interface {
	Dataset(ctx context.Context, id string) (tenantID string, found bool, err error)
}

// ForkEvalMaps is the probe pool's cached symbol_maps answer
// (route.SymbolMapsCache): Await waits within ctx for the background fill on
// a miss (R2), Cached only reads the cache and RefreshAsync fills it in the
// background (R3). No request context ever bounds a probe call (RC-237 (c)).
type ForkEvalMaps interface {
	Await(ctx context.Context) (*route.SymbolMaps, error)
	Cached() *route.SymbolMaps
	RefreshAsync()
}

// ForkEvalJobs starts the coverage and evaluation jobs (jobs.Runner); Overlay
// puts the terminal states the run store refused into a user's runs.
type ForkEvalJobs interface {
	StartCoverage(userID, datasetID, symbolMap string) (jobs.Progress, error)
	StartEvaluation(userID, datasetID, mode string) (jobs.Progress, error)
	Overlay(datasetID, userID string, runs *pyvalue.Dict)
}

// ForkCitationFeedback is R9's checks and entry (ChatSessionService.CitationFeedback):
// the entry to append, or the fork's code and message. body decodes the
// request after the chat check, as the fork's route does; its error is
// returned as is.
type ForkCitationFeedback interface {
	CitationFeedback(ctx context.Context, userID, chatID, sessionID, messageID string,
		body func() (*pyvalue.Dict, error), now time.Time) (*pyvalue.Dict, int, string, error)
}

// errBodyAnswered: requestJSON wrote the body's error answer.
var errBodyAnswered = errors.New("fork eval: the request body was answered")

// ForkEvalHandler serves the fork's evaluation, coverage, gold-set and
// feedback routes R2-R10 (WP9 U9). Store nil: fork_sidecar.eval_store is
// absent and every route refuses; Jobs nil: fork_sidecar.probe is absent and
// R2/R6 refuse while R3/R7 still read persisted runs (R3 by a named map; its
// Auto read answers the probe refusal, Maps being nil too).
type ForkEvalHandler struct {
	Store       *store.Store
	Jobs        ForkEvalJobs
	Maps        ForkEvalMaps
	Detect      symbols.DomainFunc
	Permissions ForkEvalPermissions
	Datasets    ForkEvalDatasets
	Feedback    ForkCitationFeedback
	Now         func() time.Time
}

// ---------------------------------------------------------------- envelopes

// evalAnswer writes an envelope as the fork's jsonify does (route.Jsonify).
func evalAnswer(c *gin.Context, body *pyvalue.Dict) {
	c.Data(http.StatusOK, "application/json", route.Jsonify(body))
}

func evalSuccess(c *gin.Context, data any) {
	body := pyvalue.NewDict()
	body.Set("code", int64Value(0))
	body.Set("message", "success")
	body.Set("data", data)
	evalAnswer(c, body)
}

// evalError is get_data_error_result / get_error_data_result: code and
// message, no data.
func evalError(c *gin.Context, code int, message string) {
	body := pyvalue.NewDict()
	body.Set("code", int64Value(int64(code)))
	body.Set("message", message)
	evalAnswer(c, body)
}

// evalJSONResult is get_json_result(code, message) with data None.
func evalJSONResult(c *gin.Context, code int, message string) {
	body := pyvalue.NewDict()
	body.Set("code", int64Value(int64(code)))
	body.Set("message", message)
	body.Set("data", nil)
	evalAnswer(c, body)
}

// evalException is server_error_response(e) for a Python exception: repr(e)
// holding "index_not_found_exception" → 100 "No chunk found, please upload
// file and parse it."; str(e) holding "not_found" →
// get_error_data_result("No chunk found! Check the chunk status please!");
// else 100 repr(e), data None. Its 401 branch needs an exception with code
// 401, which no store or service error here carries. An error that is not a
// Python exception is the lab's failure (code 100, data None), never mapped.
func evalException(c *gin.Context, err error) {
	var e *py.Exc
	if !errors.As(err, &e) {
		evalJSONResult(c, 100, "lab failure eval_store: "+err.Error())
		return
	}
	switch {
	case strings.Contains(e.Repr(), "index_not_found_exception"):
		evalJSONResult(c, 100, "No chunk found, please upload file and parse it.")
	case strings.Contains(e.Msg, "not_found"):
		evalError(c, 102, "No chunk found! Check the chunk status please!")
	default:
		evalJSONResult(c, 100, e.Repr())
	}
}

// datasetAllowed is the dataset check of §3.5: false (and the fork's denial
// written) when the checker denies; a checker failure answers 100.
func (h *ForkEvalHandler) datasetAllowed(c *gin.Context, datasetID string, op permission.Operation, denial string) bool {
	err := h.Permissions.CheckResource(c.Request.Context(), permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: datasetID}, op)
	switch {
	case err == nil:
		return true
	case errors.Is(err, permission.ErrPermissionDenied), errors.Is(err, permission.ErrResourceNotFound),
		errors.Is(err, permission.ErrMembershipNotFound), errors.Is(err, permission.ErrUnauthenticated):
		evalError(c, 102, denial)
	default:
		evalException(c, err)
	}
	return false
}

func ownDenial(datasetID string) string { return "You don't own the dataset " + datasetID + "." }

func (h *ForkEvalHandler) storeReady(c *gin.Context) bool {
	if !h.Store.Enabled() {
		evalError(c, 102, refuseEvalStore)
		return false
	}
	return true
}

func evalUser(c *gin.Context) string { return permission.UserIDFromContext(c.Request.Context()) }

// requestJSON is the fork's get_request_json over the body (route.DecodeBody);
// a failure is written as the route renders it.
func requestJSON(c *gin.Context) (*pyvalue.Dict, bool) {
	raw, err := io.ReadAll(c.Request.Body)
	if err != nil {
		evalJSONResult(c, 100, "lab failure request_body: "+err.Error())
		return nil, false
	}
	body, resp := route.DecodeBody(c.ContentType(), raw)
	if resp != nil {
		c.Data(resp.Status, "application/json", resp.Body)
		return nil, false
	}
	return body, true
}

// silentJSON is (await request.get_json(silent=True) or {}): a body that is
// not JSON (or not of a JSON mimetype) is {}; a truthy non-object raises
// AttributeError at .get (code 100).
func silentJSON(c *gin.Context) (*pyvalue.Dict, bool) {
	raw, _ := io.ReadAll(c.Request.Body)
	mt := strings.ToLower(strings.TrimSpace(strings.Split(c.GetHeader("Content-Type"), ";")[0]))
	if mt != "application/json" && !(strings.HasPrefix(mt, "application/") && strings.HasSuffix(mt, "+json")) {
		return pyvalue.NewDict(), true
	}
	v, err := pyvalue.JSONLoads(string(raw), 512, pyvalue.SurrogatePass)
	if err != nil || !pyvalue.Truthy(v) {
		return pyvalue.NewDict(), true
	}
	d, isDict := v.(*pyvalue.Dict)
	if !isDict {
		evalException(c, &py.Exc{Type: "AttributeError", Msg: "'" + py.TypeName(v) + "' object has no attribute 'get'"})
		return nil, false
	}
	return d, true
}

func runningAnswer(p jobs.Progress, symbolMap *string) *pyvalue.Dict {
	out := pyvalue.NewDict()
	out.Set("status", "running")
	out.Set("done", int64Value(int64(p.Done)))
	out.Set("total", int64Value(int64(p.Total)))
	if symbolMap != nil {
		out.Set("symbol_map", *symbolMap)
	}
	return out
}

// ---------------------------------------------------------------- R2, R3: coverage

// StartCoverage is R2 POST /datasets/:dataset_id/coverage.
func (h *ForkEvalHandler) StartCoverage(c *gin.Context) {
	id := c.Param("dataset_id")
	if !h.storeReady(c) {
		return
	}
	if h.Jobs == nil {
		evalError(c, 102, refuseProbe)
		return
	}
	if !h.datasetAllowed(c, id, permission.OperationUse, ownDenial(id)) {
		return
	}
	if _, found, err := h.Datasets.Dataset(c.Request.Context(), id); err != nil {
		evalException(c, err)
		return
	} else if !found {
		evalError(c, 102, "Dataset not found.")
		return
	}
	body, ok := silentJSON(c)
	if !ok {
		return
	}
	v, _ := body.Get("symbol_map")
	symbolMap := pyvalue.Strip(py.StrOr(v))
	ctx, cancel := context.WithTimeout(c.Request.Context(), forkEvalMapsDeadline)
	maps, err := h.Maps.Await(ctx)
	cancel()
	if err != nil {
		evalError(c, 102, refuseNotReady)
		return
	}
	if symbolMap == "" {
		name, reason, _ := h.selectAutoMap(c.Request.Context(), id, maps)
		if name == "" {
			evalError(c, 102, reason)
			return
		}
		symbolMap = name
	} else if maps.Failed() {
		// R-10: the fork's start_coverage lists the maps in its try; a listing
		// that raises answers _read_error(exc) (code 100, repr, data None). The
		// lexicon's listing errors do not reach an explicit map.
		evalJSONResult(c, 100, *maps.AvailableError)
		return
	} else if !containsName(maps.Available, symbolMap) {
		evalError(c, 102, "Unknown symbol_map '"+symbolMap+"'. Available: "+symbols.ReprSorted(maps.Available))
		return
	}
	p, err := h.Jobs.StartCoverage(evalUser(c), id, symbolMap)
	if err != nil {
		evalException(c, err)
		return
	}
	evalSuccess(c, runningAnswer(p, &symbolMap))
}

func containsName(list []string, s string) bool {
	for _, x := range list {
		if x == s {
			return true
		}
	}
	return false
}

// selectAutoMap is the map Auto resolves for a dataset (R2 and R3 without a
// symbol_map): Detect's domains, then Select over maps; "" and Select's reason
// when none or several resolve. A Detect read error answers before Select
// (RC-237 (b)): ConfigUnreadable when a retry cannot clear it, else
// ReadFailure with transient true. R-10, in the fork's order (_resolve_auto,
// _classify_auto): a map-name listing that raised is ReadFailure (transient)
// before Detect; the lexicon's listing errors are ReadFailure (transient)
// after Detect, so ConfigUnreadable wins over them.
func (h *ForkEvalHandler) selectAutoMap(ctx context.Context, id string, maps *route.SymbolMaps) (string, string, bool) {
	if maps.Failed() {
		return "", symbols.ReadFailure, true
	}
	domains, err := h.Detect(ctx, []string{id}, maps.KnownDomains)
	switch {
	case errors.Is(err, symbols.ErrConfigUnreadable):
		return "", symbols.ConfigUnreadable, false
	case err != nil:
		return "", symbols.ReadFailure, true
	case len(maps.ListingErrors) > 0:
		return "", symbols.ReadFailure, true
	}
	name, reason := symbols.Select(domains, maps.Available)
	return name, reason, false
}

// GetCoverage is R3 GET /datasets/:dataset_id/coverage: the caller's own run
// of a map, persisted (D2). symbol_map names the map; without it the map is
// the one Auto resolves (selectAutoMap, as R2 without one), read from the
// symbol_maps cache only: R3 never calls the probe. Without a run the answer
// is status none with the resolved symbol_map, or with auto_error when Auto
// resolves no map: Select's reason, the probe refusal when the probe pool is
// off, not ready with auto_ready false on a cache miss, which starts a
// background refresh (RC-233), or a detection read error (RC-237 (b)):
// ReadFailure with auto_ready false, or ConfigUnreadable without it.
func (h *ForkEvalHandler) GetCoverage(c *gin.Context) {
	id := c.Param("dataset_id")
	if !h.storeReady(c) || !h.datasetAllowed(c, id, permission.OperationRead, ownDenial(id)) {
		return
	}
	symbolMap := pyvalue.Strip(c.Query("symbol_map"))
	auto := symbolMap == ""
	if auto {
		name, answer := h.autoCoverageMap(c.Request.Context(), id)
		if answer != nil {
			evalSuccess(c, answer)
			return
		}
		symbolMap = name
	}
	runs, err := h.readRuns(id, evalUser(c))
	if err != nil {
		evalException(c, err)
		return
	}
	group, _ := runs.Get(store.RunCoverage)
	jobsByMap, _ := group.(*pyvalue.Dict)
	var job *pyvalue.Dict
	if jobsByMap != nil {
		v, _ := jobsByMap.Get(symbolMap)
		job, _ = v.(*pyvalue.Dict)
	}
	if job == nil {
		none := statusNone()
		if auto {
			none.Set("symbol_map", symbolMap)
		}
		evalSuccess(c, none)
		return
	}
	out := pyvalue.NewDict()
	for _, f := range []struct {
		key      string
		fallback any
	}{{"status", nil}, {"done", int64Value(0)}, {"total", int64Value(0)}, {"symbol_map", nil}, {"started_at", nil},
		{"finished_at", nil}} {
		v, ok := job.Get(f.key)
		if !ok {
			v = f.fallback
		}
		out.Set(f.key, v)
	}
	finishRunAnswer(out, job)
	evalSuccess(c, out)
}

// readRuns is the user's persisted runs with the terminal states the store
// refused (jobs.Runner.Overlay) in place of their persisted "running".
func (h *ForkEvalHandler) readRuns(datasetID, userID string) (*pyvalue.Dict, error) {
	runs, err := h.Store.ReadRuns(datasetID, userID)
	if err == nil && h.Jobs != nil {
		h.Jobs.Overlay(datasetID, userID, runs)
	}
	return runs, err
}

// autoCoverageMap is the map Auto resolves for R3, or R3's answer when it
// resolves none: the probe refusal without a probe pool (permanent), not
// ready with auto_ready false on a cache miss after starting a refresh
// (transient), selectAutoMap's reason with auto_ready false on a transient
// read error (detection, or a failed map listing: a failed cached answer is
// served and refreshes itself, route.SymbolMapsCache), else selectAutoMap's
// reason.
func (h *ForkEvalHandler) autoCoverageMap(ctx context.Context, id string) (string, *pyvalue.Dict) {
	if h.Maps == nil {
		return "", autoError(refuseProbe)
	}
	maps := h.Maps.Cached()
	if maps == nil {
		h.Maps.RefreshAsync()
		answer := autoError(refuseNotReady)
		answer.Set("auto_ready", false)
		return "", answer
	}
	name, reason, transient := h.selectAutoMap(ctx, id, maps)
	if name == "" {
		answer := autoError(reason)
		if transient {
			answer.Set("auto_ready", false)
		}
		return "", answer
	}
	return name, nil
}

func autoError(reason string) *pyvalue.Dict {
	d := statusNone()
	d.Set("auto_error", reason)
	return d
}

func statusNone() *pyvalue.Dict {
	d := pyvalue.NewDict()
	d.Set("status", "none")
	return d
}

// finishRunAnswer adds a done run's result fields or an error run's error.
func finishRunAnswer(out, job *pyvalue.Dict) {
	status, _ := job.Get("status")
	switch status {
	case "done":
		if r, _ := job.Get("result"); r != nil {
			if result, isDict := r.(*pyvalue.Dict); isDict {
				for _, key := range result.Keys() {
					v, _ := result.Get(key)
					out.Set(key, v)
				}
			}
		}
	case "error":
		e, _ := job.Get("error")
		out.Set("error", e)
	}
}

// ---------------------------------------------------------------- R4, R5: gold cases

// ListGoldCases is R4 GET /datasets/:dataset_id/gold_cases.
func (h *ForkEvalHandler) ListGoldCases(c *gin.Context) {
	id := c.Param("dataset_id")
	if !h.storeReady(c) || !h.datasetAllowed(c, id, permission.OperationRead, ownDenial(id)) {
		return
	}
	managed, err := h.Store.ReadManaged(id)
	if err != nil {
		evalException(c, err)
		return
	}
	gold, err := h.Store.GoldSet(id)
	if err != nil {
		evalException(c, err)
		return
	}
	data := pyvalue.NewDict()
	data.Set("managed", managed)
	data.Set("gold_set", gold)
	evalSuccess(c, data)
}

// PutGoldCases is R5 PUT /datasets/:dataset_id/gold_cases (dataset Update, Q6).
func (h *ForkEvalHandler) PutGoldCases(c *gin.Context) {
	id := c.Param("dataset_id")
	if !h.storeReady(c) || !h.datasetAllowed(c, id, permission.OperationUpdate, ownDenial(id)) {
		return
	}
	body, ok := requestJSON(c)
	if !ok {
		return
	}
	v, _ := body.Get("cases")
	cases, isList := v.([]any)
	if !isList {
		evalError(c, 102, "`cases` must be a list")
		return
	}
	if err := h.Store.WriteManaged(id, cases); err != nil {
		evalException(c, err)
		return
	}
	managed, err := h.Store.ReadManaged(id)
	if err != nil {
		evalException(c, err)
		return
	}
	data := pyvalue.NewDict()
	data.Set("managed", managed)
	evalSuccess(c, data)
}

// ---------------------------------------------------------------- R6, R7: evaluation

// StartEvaluation is R6 POST /datasets/:dataset_id/evaluation.
func (h *ForkEvalHandler) StartEvaluation(c *gin.Context) {
	id := c.Param("dataset_id")
	if !h.storeReady(c) {
		return
	}
	if h.Jobs == nil {
		evalError(c, 102, refuseProbe)
		return
	}
	if !h.datasetAllowed(c, id, permission.OperationUse, ownDenial(id)) {
		return
	}
	if _, found, err := h.Datasets.Dataset(c.Request.Context(), id); err != nil {
		evalException(c, err)
		return
	} else if !found {
		evalError(c, 102, "Dataset not found.")
		return
	}
	body, ok := requestJSON(c)
	if !ok {
		return
	}
	v, _ := body.Get("mode")
	mode := pyvalue.Strip(py.StrOr(py.Or(v, "retrieval")))
	if mode != "retrieval" {
		evalError(c, 102, "Only mode='retrieval' is available so far.")
		return
	}
	p, err := h.Jobs.StartEvaluation(evalUser(c), id, mode)
	if err != nil {
		evalException(c, err)
		return
	}
	evalSuccess(c, runningAnswer(p, nil))
}

// GetEvaluation is R7 GET /datasets/:dataset_id/evaluation.
func (h *ForkEvalHandler) GetEvaluation(c *gin.Context) {
	id := c.Param("dataset_id")
	if !h.storeReady(c) || !h.datasetAllowed(c, id, permission.OperationRead, ownDenial(id)) {
		return
	}
	mode := pyvalue.Strip(py.StrOr(py.Or(c.Query("mode"), "retrieval")))
	runs, err := h.readRuns(id, evalUser(c))
	if err != nil {
		evalException(c, err)
		return
	}
	group, _ := runs.Get(store.RunEvaluation)
	var job *pyvalue.Dict
	if byMode, isDict := group.(*pyvalue.Dict); isDict {
		v, _ := byMode.Get(mode)
		job, _ = v.(*pyvalue.Dict)
	}
	if job == nil {
		evalSuccess(c, statusNone())
		return
	}
	out := pyvalue.NewDict()
	for _, key := range []string{"status", "done", "total", "mode", "started_at", "finished_at"} {
		v, _ := job.Get(key)
		out.Set(key, v)
	}
	finishRunAnswer(out, job)
	evalSuccess(c, out)
}

// ---------------------------------------------------------------- R8: abstain

// GetAbstainEval is R8 GET /datasets/:dataset_id/abstain_eval.
func (h *ForkEvalHandler) GetAbstainEval(c *gin.Context) {
	id := c.Param("dataset_id")
	if !h.storeReady(c) || !h.datasetAllowed(c, id, permission.OperationRead, ownDenial(id)) {
		return
	}
	records, err := h.Store.ReadRecords(id)
	if err != nil {
		evalException(c, err)
		return
	}
	ab, err := h.Store.ReadABResult(id)
	if err != nil {
		evalException(c, err)
		return
	}
	data := pyvalue.NewDict()
	data.Set("summary", store.GoldSummary(id, records))
	data.Set("ab_result", ab)
	evalSuccess(c, data)
}

// ---------------------------------------------------------------- R9, R10: feedback

// CitationFeedback is R9 POST /chats/:chat_id/sessions/:session_id/messages/:msg_id/citation_feedback.
func (h *ForkEvalHandler) CitationFeedback(c *gin.Context) {
	if !h.storeReady(c) {
		return
	}
	decode := func() (*pyvalue.Dict, error) {
		body, ok := requestJSON(c)
		if !ok {
			return nil, errBodyAnswered
		}
		return body, nil
	}
	entry, code, message, err := h.Feedback.CitationFeedback(c.Request.Context(), evalUser(c), c.Param("chat_id"),
		c.Param("session_id"), c.Param("msg_id"), decode, h.now())
	switch {
	case errors.Is(err, errBodyAnswered):
		return
	case err != nil:
		evalException(c, err)
		return
	case code == 109:
		out := pyvalue.NewDict()
		out.Set("code", int64Value(109))
		out.Set("message", message)
		out.Set("data", false)
		evalAnswer(c, out)
		return
	case code != 0:
		evalError(c, code, message)
		return
	}
	id, err := h.Store.Append(entry)
	if err != nil {
		evalException(c, err)
		return
	}
	data := pyvalue.NewDict()
	data.Set("entry_id", id)
	evalSuccess(c, data)
}

// DirectCitationFeedback is R10 POST /eval/citation_feedback (dataset Read).
func (h *ForkEvalHandler) DirectCitationFeedback(c *gin.Context) {
	if !h.storeReady(c) {
		return
	}
	body, ok := requestJSON(c)
	if !ok {
		return
	}
	v, _ := body.Get("dataset_id")
	datasetID := py.StrOr(v)
	if datasetID == "" {
		evalError(c, 102, "`dataset_id` is required.")
		return
	}
	if !h.datasetAllowed(c, datasetID, permission.OperationRead, "You don't own the dataset "+datasetID) {
		return
	}
	tenantID, _, err := h.Datasets.Dataset(c.Request.Context(), datasetID)
	if err != nil {
		evalException(c, err)
		return
	}
	entry, err := store.DirectFeedback(body, datasetID, store.Provenance{UserID: evalUser(c), TenantID: tenantID}, h.now())
	var fe *store.FeedbackError
	if errors.As(err, &fe) {
		evalError(c, 102, fe.Message)
		return
	}
	if err != nil {
		evalException(c, err)
		return
	}
	entryID, err := h.Store.Append(entry)
	if err != nil {
		evalException(c, err)
		return
	}
	data := pyvalue.NewDict()
	data.Set("entry_id", entryID)
	evalSuccess(c, data)
}

func int64Value(n int64) *big.Int { return big.NewInt(n) }

func (h *ForkEvalHandler) now() time.Time {
	if h.Now != nil {
		return h.Now()
	}
	return time.Now()
}
