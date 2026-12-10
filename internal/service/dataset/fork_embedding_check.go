package dataset

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"math/big"
	mathrand "math/rand"
	"sort"
	"strings"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/pyvalue"

	"go.uber.org/zap"
)

// The fork's check_embedding on fork-profile datasets (F-SET-4 v2): Go runs
// every step up to the sampler in the fork's order (dataset_api_service.py
// :1927-1952) and builds the fork's sample dicts from its own Qdrant reads;
// the query worker runs the copied per-sample loop and verdict with the
// candidate model (embedding_check frame, QUERY.md). The check route and the
// PUT guard (update_dataset :801-822) both run it.

// The lab's named refusals of the embedding check.
const (
	refusalCheckUnavailable = "the fork's embedding check runs in the query workers, which are not configured (fork_sidecar.query) (lab refusal fork_embedding_check_unavailable)"
	refusalCheckModel       = "the embedding check cannot run model '%s' in the lab: %s (lab refusal fork_embedding_check_model)"
	refusalCheckFrame       = "the embedding check's samples exceed the query worker's request frame of 16 MiB (lab refusal fork_embedding_check_frame)"
	refusalCheckBoundary    = "the query worker refused the embedding check (%s) (lab refusal fork_embedding_check_boundary)"
)

// defaultForkCheckNum is check_embedding's `req.get("check_num", 5)`.
const defaultForkCheckNum = 5

// forkCheckWorker sends an embedding_check frame (route.PoolWorker).
type forkCheckWorker interface {
	EmbeddingCheck(ctx context.Context, frame *route.EmbeddingCheckFrame) (*route.CheckAnswer, error)
}

// forkCheck is the query worker side of the check: the pool, the endpoints
// its workers may reach, the request budget (fork_sidecar.query) and the
// workers' embedding key (the same secret file, read by Go).
type forkCheck struct {
	worker    forkCheckWorker
	endpoints []worker.Endpoint
	timeout   time.Duration
	key       string
}

// SetForkEmbeddingCheck gives the fork-profile settings routes the query
// worker pool for the embedding check.
func (d *DatasetService) SetForkEmbeddingCheck(pool route.Caller, endpoints []worker.Endpoint, timeout time.Duration, key string) {
	d.forkCheck = &forkCheck{worker: route.PoolWorker{Pool: pool}, endpoints: endpoints, timeout: timeout, key: key}
}

// ForkEmbeddingCheckTimeout is the check's budget, 0 when the query workers
// are not configured: the routes that run the check lift their connection's
// deadlines by it.
func (d *DatasetService) ForkEmbeddingCheckTimeout() time.Duration {
	if d == nil || d.forkCheck == nil {
		return 0
	}
	return d.forkCheck.timeout
}

// forkEmbeddingStore is what the sampler reads: *qdrant.DocEngine.
type forkEmbeddingStore interface {
	ScrollAvailableIDs(ctx context.Context, collection, kbID string) ([]any, error)
	GetChunk(ctx context.Context, baseName, chunkID string, datasetIDs []string) (interface{}, error)
}

var _ forkEmbeddingStore = (*qdrant.DocEngine)(nil)

// forkEmbeddingStoreOf returns the document engine's sampler reads, nil when
// it has none. Tests replace it.
var forkEmbeddingStoreOf = func(docEngine engine.DocEngine) forkEmbeddingStore {
	store, _ := docEngine.(forkEmbeddingStore)
	return store
}

// forkSampleOffsets is sorted(random.sample(range(limit), n)): n distinct
// offsets drawn uniformly, unseeded as in the fork. Tests replace it.
var forkSampleOffsets = func(limit, n int) []int {
	offsets := mathrand.Perm(limit)[:n]
	sort.Ints(offsets)
	return offsets
}

// forkCheckOutcome is what check_embedding did: returned the fork's
// (status, result) (verdict), raised (an exception the route's except
// answers; database marks a failed store read, the update route's
// OperationalError), or the lab refused it by name.
type forkCheckOutcome struct {
	verdict  *route.Verdict
	raised   bool
	database bool
	refusal  string
}

func checkReturned(message string) forkCheckOutcome {
	return forkCheckOutcome{verdict: &route.Verdict{Status: "false", Message: message}}
}

func checkRaised(database bool) forkCheckOutcome {
	return forkCheckOutcome{raised: true, database: database}
}

// storeRaised is a store read's failure: the fork's OperationalError, except a
// cancelled or expired request, which is no database error.
func storeRaised(err error) forkCheckOutcome {
	return checkRaised(!errors.Is(err, context.Canceled) && !errors.Is(err, context.DeadlineExceeded))
}

func checkRefused(message string) forkCheckOutcome { return forkCheckOutcome{refusal: message} }

// ForkCheckAnswer is the check route's answer (dataset_api.py:1462-1470).
// The route answers in three envelopes: success through get_result (data, no
// message), not_effective through get_json_result (code, message and data
// always present; NotEffective), everything else through
// get_error_data_result (code and message, no data).
type ForkCheckAnswer struct {
	Code         common.ErrorCode
	Message      string
	Data         json.RawMessage
	NotEffective bool
}

// CheckForkEmbedding is POST /datasets/<id>/embedding/check on the fork
// profile after the route's own body checks: check_embedding with embd_id
// and the request's check_num (present false: absent), answered as the
// route maps it.
func (d *DatasetService) CheckForkEmbedding(ctx context.Context, datasetID, userID, embdID string, checkNum any, present bool) ForkCheckAnswer {
	outcome := d.forkEmbeddingCheck(ctx, datasetID, userID, embdID, checkNum, present)
	switch {
	case outcome.refusal != "":
		return ForkCheckAnswer{Code: common.CodeDataError, Message: outcome.refusal}
	case outcome.raised:
		return ForkCheckAnswer{Code: common.CodeDataError, Message: route.MessageInternalError}
	}
	switch v := outcome.verdict; v.Status {
	case "true":
		return ForkCheckAnswer{Code: common.CodeSuccess, Data: v.Data}
	case "not_effective":
		return ForkCheckAnswer{Code: common.ErrorCode(v.Code), Message: v.Message, Data: v.Data, NotEffective: true}
	default:
		return ForkCheckAnswer{Code: common.CodeDataError, Message: v.Message}
	}
}

// forkEmbeddingCheck is check_embedding(dataset_id, requester (user id), req) with
// req = {embd_id, check_num?}, under the query budget.
func (d *DatasetService) forkEmbeddingCheck(ctx context.Context, datasetID, requester, embdID string, checkNum any, present bool) forkCheckOutcome {
	if d.forkModels == nil {
		return checkRefused(refusalForkModels)
	}
	if d.forkCheck != nil {
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(ctx, d.forkCheck.timeout)
		defer cancel()
	}
	store, catalog := d.forkModels.store, d.forkModels.catalog
	ok, err := store.Accessible(ctx, datasetID, requester)
	if err != nil {
		return storeRaised(err)
	}
	if !ok {
		return checkReturned("no authorization")
	}
	kb, err := store.KnowledgebaseByID(ctx, datasetID)
	if err != nil {
		return storeRaised(err)
	}
	if kb == nil {
		return checkReturned("Invalid Dataset ID")
	}
	if embdID == "" {
		return checkReturned("`embd_id` is required.")
	}
	if ok, message := route.EmbeddingAvailability(ctx, store, catalog, requester, embdID); !ok {
		return checkReturned(message)
	}
	model, err := route.EmbeddingCheckModel(ctx, store, catalog, kb.TenantID, embdID)
	if err != nil {
		raised, database, reason := route.CheckModelFailure(err)
		if !raised {
			return checkRefused(fmt.Sprintf(refusalCheckModel, embdID, reason))
		}
		if database {
			return storeRaised(err)
		}
		return checkRaised(false)
	}
	n, err := pyInt(checkNum, present)
	if err != nil {
		return checkRaised(false)
	}
	if d.forkCheck == nil {
		return checkRefused(refusalCheckUnavailable)
	}
	if !route.EndpointAllowed(model.Config.APIBase, d.forkCheck.endpoints) {
		return checkRefused(fmt.Sprintf(refusalCheckModel, embdID, "its endpoint is not one the query worker may reach"))
	}
	if !model.KeyIs(d.forkCheck.key) {
		return checkRefused(fmt.Sprintf(refusalCheckModel, embdID, "its stored API key is not the query worker's key"))
	}
	samples, err := d.forkEmbeddingSample(ctx, kb.TenantID, kb.ID, n)
	if err != nil {
		common.Warn("fork embedding check: sampler failed", zap.String("dataset_id", kb.ID), zap.Error(err))
		return checkRaised(false)
	}
	frame := &route.EmbeddingCheckFrame{Type: "embedding_check", RequestID: forkCheckRequestID(),
		KB: route.EmbeddingCheckKB{ID: kb.ID, TenantID: kb.TenantID}, EmbdID: embdID, Model: model.Config, Samples: samples}
	answer, err := d.forkCheck.worker.EmbeddingCheck(ctx, frame)
	switch {
	case errors.Is(err, route.ErrCheckFrameSize):
		return checkRefused(refusalCheckFrame)
	case err != nil:
		common.Warn("fork embedding check: the query worker did not answer", zap.String("dataset_id", kb.ID), zap.Error(err))
		return checkRaised(false)
	case answer.Verdict != nil:
		return forkCheckOutcome{verdict: answer.Verdict}
	case answer.Error != nil:
		common.Warn("fork embedding check: the verdict raised", zap.String("dataset_id", kb.ID),
			zap.String("type", answer.Error.Type), zap.String("repr", answer.Error.Repr))
		return checkRaised(false)
	case answer.Refused:
		return checkRefused(fmt.Sprintf(refusalCheckBoundary, "gateway_refusal"))
	}
	return checkRefused(fmt.Sprintf(refusalCheckBoundary, answer.Boundary))
}

func forkCheckRequestID() string {
	raw := make([]byte, 12)
	_, _ = rand.Read(raw)
	return "c-" + hex.EncodeToString(raw)
}

// pyInt is int(req.get("check_num", 5)) of a JSONLoads value: an integer as
// it is, a float truncated toward zero (inf raises OverflowError, NaN
// ValueError), a bool 1 or 0, a str by int()'s grammar; null, a list or an
// object raise TypeError.
func pyInt(value any, present bool) (*big.Int, error) {
	if !present {
		return big.NewInt(defaultForkCheckNum), nil
	}
	switch v := value.(type) {
	case *big.Int:
		return v, nil
	case float64:
		if math.IsNaN(v) || math.IsInf(v, 0) {
			return nil, fmt.Errorf("int(%v)", v)
		}
		n, _ := new(big.Float).SetFloat64(v).Int(nil)
		return n, nil
	case bool:
		if v {
			return big.NewInt(1), nil
		}
		return big.NewInt(0), nil
	case string:
		if n, ok := pyvalue.ParseInt(v); ok {
			return n, nil
		}
		return nil, fmt.Errorf("invalid literal for int(): %q", v)
	}
	return nil, fmt.Errorf("int() of %T", value)
}

// errSampleSize is random.sample's ValueError.
var errSampleSize = errors.New("Sample larger than population or is negative")

// forkEmbeddingSample is sample_random_chunks_with_vectors (dataset_api_service
// .py:1844-1920) on Go's reads: one scroll of the dataset's available ids
// (the fork's 1 + n scrolls return the same order with no write in between),
// the offsets, then the by-id read and the sample dict per offset.
func (d *DatasetService) forkEmbeddingSample(ctx context.Context, tenantID, kbID string, n *big.Int) ([]route.EmbeddingCheckSample, error) {
	store := forkEmbeddingStoreOf(d.docEngine)
	if store == nil {
		return nil, errors.New("the document engine has no Qdrant reads for the embedding check")
	}
	collection := "ragflow_" + tenantID
	ids, err := store.ScrollAvailableIDs(ctx, collection, kbID)
	if err != nil {
		return nil, err
	}
	samples := []route.EmbeddingCheckSample{}
	total := len(ids)
	if total <= 0 {
		return samples, nil
	}
	if n.Cmp(big.NewInt(int64(total))) > 0 {
		n = big.NewInt(int64(total))
	}
	limit := min(total, 1000)
	if n.Sign() < 0 || n.Cmp(big.NewInt(int64(limit))) > 0 {
		return nil, errSampleSize
	}
	for _, offset := range forkSampleOffsets(limit, int(n.Int64())) {
		chunkID, isText := ids[offset].(string)
		if !isText {
			return nil, fmt.Errorf("point id %v at offset %d is not a chunk id", ids[offset], offset)
		}
		raw, err := store.GetChunk(ctx, collection, chunkID, []string{kbID})
		if err != nil {
			return nil, err
		}
		doc, _ := raw.(map[string]any)
		sample, err := forkSampleDict(chunkID, kbID, doc)
		if err != nil {
			return nil, err
		}
		samples = append(samples, sample)
	}
	return samples, nil
}

// forkSampleDict is the sampler's dict for one by-id read (nil: absent, the
// fork's `or {}`). _guess_vec_field takes the first key ending _vec in the
// payload's order, which GetChunk does not keep: its one q_<dim>_vec alias
// is the only such key of a point this client writes, and a second one is
// refused rather than guessed.
func forkSampleDict(chunkID, kbID string, doc map[string]any) (route.EmbeddingCheckSample, error) {
	sample := route.EmbeddingCheckSample{ChunkID: chunkID, KbID: kbID, DocID: doc["doc_id"], DocName: doc["docnm_kwd"],
		Vector: []float64{}, PageNumInt: doc["page_num_int"], PositionInt: doc["position_int"], TopInt: doc["top_int"],
		ContentWithWeight: "", QuestionKwd: []any{}}
	var fields []string
	for key := range doc {
		if strings.HasSuffix(key, "_vec") {
			fields = append(fields, key)
		}
	}
	if len(fields) > 1 {
		return sample, fmt.Errorf("chunk %s has %d vector fields %v; the fork takes the first in payload order", chunkID, len(fields), fields)
	}
	if len(fields) == 1 {
		vector, err := forkFloatVec(doc[fields[0]])
		if err != nil {
			return sample, fmt.Errorf("chunk %s %s: %w", chunkID, fields[0], err)
		}
		sample.VectorField, sample.Vector = &fields[0], vector
	}
	sample.VectorDim = len(sample.Vector)
	if v := doc["content_with_weight"]; forkTruthy(v) {
		sample.ContentWithWeight = v
	}
	if v := doc["question_kwd"]; forkTruthy(v) {
		sample.QuestionKwd = v
	}
	return sample, nil
}

// forkFloatVec is _as_float_vec: None is [], a str splits on tabs, a list
// converts each item with float(), anything else is [].
func forkFloatVec(value any) ([]float64, error) {
	out := []float64{}
	switch v := value.(type) {
	case string:
		for _, part := range strings.Split(v, "\t") {
			if part == "" {
				continue
			}
			f, ok := pyvalue.ParseFloat(part)
			if !ok {
				return nil, fmt.Errorf("float(%q)", part)
			}
			out = append(out, f)
		}
	case []any:
		for _, item := range v {
			switch x := item.(type) {
			case float64:
				out = append(out, x)
			case int64:
				out = append(out, float64(x))
			default:
				return nil, fmt.Errorf("float() of %T", item)
			}
		}
	}
	return out, nil
}

// forkEmbeddingPending ends an update pass whose embedding change needs the
// check (update_dataset :816-817): the pass rolled back after every earlier
// refusal answered. chunkNum is the locked row's counter the refusal names.
type forkEmbeddingPending struct {
	embdID, tenantEmbdID string
	chunkNum             int64
}

func (*forkEmbeddingPending) Error() string { return "fork dataset update: embedding check pending" }

// forkEmbeddingVerdict is a passing check of one (embd_id, tenant_embd_id)
// pair; a pass admits the change only for that pair.
type forkEmbeddingVerdict struct{ embdID, tenantEmbdID string }

// pyStrPtr is str() of a nullable column: None for NULL.
func pyStrPtr(s *string) string {
	if s == nil {
		return "None"
	}
	return *s
}

// forkEmbeddingGuard runs update_dataset's check once, outside any
// transaction: a returned verdict that is not true is the fork's refusal
// naming the chunk count; what the fork raises is the update route's except
// (OperationalError "Database operation failed", anything else "Internal
// server error"); a lab refusal answers its own text.
func (d *DatasetService) forkEmbeddingGuard(ctx context.Context, datasetID, tenantID string, pending *forkEmbeddingPending) *validate.RouteError {
	outcome := d.forkEmbeddingCheck(ctx, datasetID, tenantID, pending.embdID, nil, false)
	switch {
	case outcome.refusal != "":
		return forkRefusal(common.CodeDataError, outcome.refusal)
	case outcome.raised && outcome.database:
		return forkRefusal(common.CodeDataError, route.MessageDatabaseFailed)
	case outcome.raised:
		return forkRefusal(common.CodeDataError, route.MessageInternalError)
	case outcome.verdict.Status == "true":
		return nil
	}
	return forkRefusal(common.CodeDataError, fmt.Sprintf("Cannot change the embedding model of a dataset with %d chunk(s): %s "+
		"Re-parse the documents with the new model in a new dataset, or delete the documents first.", pending.chunkNum, outcome.verdict.Message))
}
