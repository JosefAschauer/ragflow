package route

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"

	"ragflow/internal/forkquery/worker"
	"ragflow/internal/pyvalue"
)

// The fork's embedding check on fork-profile datasets (F-SET-4 v2): Go runs
// check_embedding up to its sampler and sends the sample dicts in an
// embedding_check frame; the query worker runs the copied per-sample loop and
// verdict (vision_sidecar/fork_embedding_check.py) and answers the fork's
// (status, result) pair (QUERY.md "embedding_check").

// EmbeddingCheckFrame is the embedding_check frame (QUERY.md).
type EmbeddingCheckFrame struct {
	Type      string           `json:"type"`
	RequestID string           `json:"request_id"`
	KB        EmbeddingCheckKB `json:"kb"`
	// EmbdID is the candidate as the request names it: the summary's model.
	EmbdID  string                 `json:"embd_id"`
	Model   ModelConfig            `json:"model"`
	Samples []EmbeddingCheckSample `json:"samples"`
}

// EmbeddingCheckKB is the dataset the check runs for: LLMBundle's tenant and
// the summary's kb_id.
type EmbeddingCheckKB struct {
	ID       string `json:"id"`
	TenantID string `json:"tenant_id"`
}

// EmbeddingCheckSample is one sample dict of sample_random_chunks_with_vectors
// (dataset_api_service.py:1906-1919): the fields full_doc.get leaves as the
// stored payload has them stay `any`.
type EmbeddingCheckSample struct {
	ChunkID           string    `json:"chunk_id"`
	KbID              string    `json:"kb_id"`
	DocID             any       `json:"doc_id"`
	DocName           any       `json:"doc_name"`
	VectorField       *string   `json:"vector_field"`
	VectorDim         int       `json:"vector_dim"`
	Vector            []float64 `json:"vector"`
	PageNumInt        any       `json:"page_num_int"`
	PositionInt       any       `json:"position_int"`
	TopInt            any       `json:"top_int"`
	ContentWithWeight any       `json:"content_with_weight"`
	QuestionKwd       any       `json:"question_kwd"`
}

// CheckAnswer is the worker's answer to an embedding_check frame: the fork's
// verdict, or the ok:false outcomes of a retrieve answer.
type CheckAnswer struct {
	OK       bool
	Verdict  *Verdict
	Error    *ErrorFrame
	Refused  bool
	Boundary string
}

// Verdict is check_embedding's (status, result) as the check route maps it
// (dataset_api.py:1462-1468).
type Verdict struct {
	// Status is "true", "not_effective" or "false".
	Status string
	// Data is the result of a true verdict and result["data"] of a
	// not_effective one.
	Data json.RawMessage
	// Code is a not_effective verdict's result["code"].
	Code int64
	// Message is result["message"] of a not_effective verdict and the result
	// string of a false one.
	Message string
}

// checkAnswerFrame is the result frame of an embedding_check: `check` in
// place of `ranks` and rerank_fallback required and empty (no rerank runs).
type checkAnswerFrame struct {
	Type           string            `json:"type"`
	RequestID      string            `json:"request_id"`
	OK             bool              `json:"ok"`
	Check          *checkVerdict     `json:"check"`
	Error          *ErrorFrame       `json:"error"`
	Refused        bool              `json:"refused"`
	Boundary       string            `json:"boundary"`
	RerankFallback *[]RerankFallback `json:"rerank_fallback"`
}

type checkVerdict struct {
	Status json.RawMessage `json:"status"`
	Result json.RawMessage `json:"result"`
}

type notEffective struct {
	Code    json.Number     `json:"code"`
	Message string          `json:"message"`
	Data    json.RawMessage `json:"data"`
}

// strictDecode decodes one JSON value into v, refusing unknown fields and
// trailing data.
func strictDecode(raw []byte, v any) error {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	decoder.UseNumber()
	if err := decoder.Decode(v); err != nil {
		return err
	}
	if _, err := decoder.Token(); err != io.EOF {
		return ErrMalformedResult
	}
	return nil
}

func isObject(raw json.RawMessage) bool {
	var obj map[string]json.RawMessage
	return json.Unmarshal(raw, &obj) == nil && obj != nil
}

// decodeCheck reads an embedding_check answer strictly.
func decodeCheck(answer []byte) (*CheckAnswer, error) {
	var f checkAnswerFrame
	if strictDecode(answer, &f) != nil || f.RerankFallback == nil || len(*f.RerankFallback) != 0 {
		return nil, ErrMalformedResult
	}
	out := &CheckAnswer{OK: f.OK, Error: f.Error, Refused: f.Refused, Boundary: f.Boundary}
	outcomes := 0
	for _, set := range []bool{f.Check != nil, f.Error != nil, f.Refused, f.Boundary != ""} {
		if set {
			outcomes++
		}
	}
	if outcomes != 1 || f.OK != (f.Check != nil) {
		return nil, ErrMalformedResult
	}
	if f.Check == nil {
		return out, nil
	}
	verdict, err := decodeVerdict(f.Check)
	if err != nil {
		return nil, err
	}
	out.Verdict = verdict
	return out, nil
}

// decodeVerdict reads (status, result): true with the data dict,
// "not_effective" with {code, message, data}, false with the message string.
func decodeVerdict(c *checkVerdict) (*Verdict, error) {
	switch string(c.Status) {
	case "true":
		if !isObject(c.Result) {
			return nil, ErrMalformedResult
		}
		return &Verdict{Status: "true", Data: c.Result}, nil
	case `"not_effective"`:
		var ne notEffective
		if strictDecode(c.Result, &ne) != nil || !isObject(ne.Data) {
			return nil, ErrMalformedResult
		}
		code, err := ne.Code.Int64()
		if err != nil {
			return nil, ErrMalformedResult
		}
		return &Verdict{Status: "not_effective", Code: code, Message: ne.Message, Data: ne.Data}, nil
	case "false":
		var message string
		if json.Unmarshal(c.Result, &message) != nil {
			return nil, ErrMalformedResult
		}
		return &Verdict{Status: "false", Message: message}, nil
	}
	return nil, ErrMalformedResult
}

// CheckResult validates a result frame's shape strictly (the worker pool's
// CheckAnswer): a retrieve answer or an embedding_check answer, nothing else.
// A frame it rejects ends the worker.
func CheckResult(answer []byte) error {
	if _, err := decodeResult(answer); err == nil {
		return nil
	}
	_, err := decodeCheck(answer)
	return err
}

// ErrCheckFrameSize is an embedding_check frame over the pool's request
// bound (worker.MaxRequestFrame), refused before the pool.
var ErrCheckFrameSize = errors.New("route: the embedding check frame is over the query worker's request bound")

// EmbeddingCheck sends one embedding_check frame and reads its answer.
func (w PoolWorker) EmbeddingCheck(ctx context.Context, frame *EmbeddingCheckFrame) (*CheckAnswer, error) {
	body, err := json.Marshal(frame)
	if err != nil {
		return nil, err
	}
	if len(body) > worker.MaxRequestFrame {
		return nil, ErrCheckFrameSize
	}
	answer, err := w.Pool.Call(ctx, body)
	if err != nil {
		return nil, err
	}
	return decodeCheck(answer)
}

// CheckModel is the dataset owner's embedding model for the check
// (resolve_model_config(kb.tenant_id, EMBEDDING, embd_id)).
type CheckModel struct {
	Config ModelConfig
	rawKey string
}

// KeyIs reports whether the model's stored credential, decoded as
// _decode_api_key_config reads it (tenant_model_service.py:237-255), is key:
// the worker builds the model with its own key only.
func (m *CheckModel) KeyIs(key string) bool {
	if m.rawKey == "" {
		return key == ""
	}
	parsed, err := pyvalue.JSONLoads(m.rawKey, maxJSONDepth, pyvalue.SurrogatePass)
	obj, isObj := parsed.(*pyvalue.Dict)
	if err != nil || !isObj {
		return m.rawKey == key
	}
	for _, name := range obj.Keys() {
		if name != "api_key" && name != "is_tools" {
			// An api_key_payload: the fork hands the payload to the model.
			return false
		}
	}
	value, _ := obj.Get("api_key")
	if value == nil {
		return key == ""
	}
	text, isText := value.(string)
	return isText && text == key
}

// EmbeddingCheckModel resolves the candidate for the dataset owner's tenant.
// Its error is classified by CheckModelFailure.
func EmbeddingCheckModel(ctx context.Context, store Store, catalog Catalog, tenantID, ref string) (*CheckModel, error) {
	r := &resolver{ctx: ctx, store: store, catalog: catalog}
	m, err := r.resolveModelConfig(tenantID, typeEmbedding, ref)
	if err != nil {
		return nil, err
	}
	return &CheckModel{Config: m.cfg, rawKey: m.rawKey}, nil
}

// CheckModelFailure classifies an EmbeddingCheckModel error: an exception the
// fork raises (raised; a LookupError among them), a failed store read (the
// fork's OperationalError: raised and database), or a config the fork
// resolves but the lab cannot serve (the lab's refusal text in reason).
func CheckModelFailure(err error) (raised, database bool, reason string) {
	var exc *pyExc
	if errors.As(err, &exc) {
		return true, false, ""
	}
	var lab *labError
	if errors.As(err, &lab) {
		if lab.code == RefuseModelExtra {
			return true, false, ""
		}
		return false, false, lab.message()
	}
	return true, true, ""
}
