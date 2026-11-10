package route

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"io"
	"math"

	"ragflow/internal/forkquery/worker"
	"ragflow/internal/pyvalue"
)

// Probe sends the probe worker's pure frames (vision_sidecar/PROBE.md,
// fork-probe.v1): symbol_maps, coverage_plan, ground and score. Frames are
// built in the Python value domain and encoded with pyvalue.JSONDumps, so a
// worker value (1.0, a big int, non-ASCII text) travels back as it came.
// Errors are *Error: a pool failure by its lab code (FailBusy, FailStart,
// FailDeadline, FailMemory, FailWorker, FailResult), a boundary as
// FailBoundary with the worker's code, an exception the worker raised with
// Exception set and its str() as the message.
type Probe struct {
	Pool Caller
	// NewRequestID defaults to a random id.
	NewRequestID func() string
}

// SymbolMaps is the symbol_maps answer: the map files the worker loaded (in
// the loader's order), the fork's map names and the lexicon's known domains.
type SymbolMaps struct {
	Maps         []SymbolMapFile `json:"maps"`
	Available    []string        `json:"available"`
	KnownDomains []string        `json:"known_domains"`
}

// SymbolMapFile is one loaded map file; SHA256 is nil when it did not read.
type SymbolMapFile struct {
	Name   string  `json:"name"`
	SHA256 *string `json:"sha256"`
}

// CoveragePlan is the coverage_plan answer: a map's probes and vocabulary
// gaps, or Unknown when no file carries the name.
type CoveragePlan struct {
	Unknown        bool                `json:"unknown,omitempty"`
	Probes         []CoverageProbe     `json:"probes,omitempty"`
	VocabularyGaps map[string][]string `json:"vocabulary_gaps,omitempty"`
}

// CoverageProbe is one concept's probe: every query (Go applies the operator
// cap) and the grounding terms.
type CoverageProbe struct {
	Concept string   `json:"concept"`
	Queries []string `json:"queries"`
	Terms   []string `json:"terms"`
}

// Ground is ground_rank's (rank, term, branch); rank 0 grounds nothing.
type Ground struct {
	Rank   int64  `json:"rank"`
	Term   string `json:"term"`
	Branch string `json:"branch"`
}

// probeResult is a pure frame's result frame, decoded strictly.
type probeResult struct {
	Type           string           `json:"type"`
	RequestID      string           `json:"request_id"`
	OK             bool             `json:"ok"`
	RerankFallback []RerankFallback `json:"rerank_fallback"`
	Maps           *SymbolMaps      `json:"maps,omitempty"`
	Plan           *CoveragePlan    `json:"plan,omitempty"`
	Ground         *Ground          `json:"ground,omitempty"`
	Score          json.RawMessage  `json:"score,omitempty"`
	Error          *ErrorFrame      `json:"error,omitempty"`
	Refused        bool             `json:"refused,omitempty"`
	Boundary       string           `json:"boundary,omitempty"`
}

func decodeProbe(answer []byte) (*probeResult, error) {
	decoder := json.NewDecoder(bytes.NewReader(answer))
	decoder.DisallowUnknownFields()
	var result probeResult
	if err := decoder.Decode(&result); err != nil {
		return nil, ErrMalformedResult
	}
	if _, err := decoder.Token(); err != io.EOF {
		return nil, ErrMalformedResult
	}
	payloads := 0
	for _, set := range []bool{result.Maps != nil, result.Plan != nil, result.Ground != nil, len(result.Score) > 0} {
		if set {
			payloads++
		}
	}
	failures := 0
	for _, set := range []bool{result.Error != nil, result.Refused, result.Boundary != ""} {
		if set {
			failures++
		}
	}
	if result.Type != "result" || result.RerankFallback == nil || len(result.RerankFallback) != 0 ||
		(result.OK && (payloads != 1 || failures != 0)) || (!result.OK && (payloads != 0 || failures != 1)) {
		return nil, ErrMalformedResult
	}
	return &result, nil
}

// CheckProbeResult is the probe pool's answer checker: a retrieve answer (the
// query worker's shape) or a pure frame's answer, nothing else. A frame it
// rejects ends the worker.
func CheckProbeResult(answer []byte) error {
	if _, err := decodeResult(answer); err == nil {
		return nil
	}
	_, err := decodeProbe(answer)
	return err
}

func (p *Probe) requestID() string {
	if p.NewRequestID != nil {
		return p.NewRequestID()
	}
	raw := make([]byte, 12)
	_, _ = rand.Read(raw)
	return "p-" + hex.EncodeToString(raw)
}

// call sends one pure frame (frame without request_id) and checks its answer.
func (p *Probe) call(ctx context.Context, frame *pyvalue.Dict) (*probeResult, error) {
	id := p.requestID()
	full := pyvalue.NewDict()
	for _, key := range frame.Keys() {
		value, _ := frame.Get(key)
		full.Set(key, value)
		if key == "type" {
			full.Set("request_id", id)
		}
	}
	body := []byte(pyvalue.JSONDumps(full))
	if len(body) > worker.MaxRequestFrame {
		return nil, errorOf(failed(FailProbeValue))
	}
	answer, err := p.Pool.Call(ctx, body)
	if err != nil {
		return nil, errorOf(workerFailure(err))
	}
	result, err := decodeProbe(answer)
	if err != nil || result.RequestID != id {
		return nil, errorOf(failed(FailResult))
	}
	switch {
	case result.Boundary != "":
		return nil, errorOf(&labError{code: FailBoundary, boundary: result.Boundary})
	case result.Refused:
		return nil, errorOf(failed(FailGateway))
	case result.Error != nil:
		return nil, &Error{Code: codeException, Message: result.Error.Str, Exception: true}
	}
	return result, nil
}

func pureFrame(kind string) *pyvalue.Dict {
	frame := pyvalue.NewDict()
	frame.Set("type", kind)
	return frame
}

// SymbolMaps asks the worker's map files, map names and known domains.
func (p *Probe) SymbolMaps(ctx context.Context) (*SymbolMaps, error) {
	result, err := p.call(ctx, pureFrame("symbol_maps"))
	if err != nil {
		return nil, err
	}
	if result.Maps == nil {
		return nil, errorOf(failed(FailResult))
	}
	return result.Maps, nil
}

// CoveragePlan asks a map's probes and vocabulary gaps.
func (p *Probe) CoveragePlan(ctx context.Context, symbolMap string) (*CoveragePlan, error) {
	frame := pureFrame("coverage_plan")
	frame.Set("symbol_map", symbolMap)
	result, err := p.call(ctx, frame)
	if err != nil {
		return nil, err
	}
	if result.Plan == nil {
		return nil, errorOf(failed(FailResult))
	}
	return result.Plan, nil
}

// Ground asks ground_rank over the worker's chunks (as RetrieveLegs answered
// them) and a concept's terms.
func (p *Probe) Ground(ctx context.Context, chunks []*pyvalue.Dict, terms []string) (*Ground, error) {
	frame := pureFrame("ground")
	list := make([]any, len(chunks))
	for i, chunk := range chunks {
		list[i] = chunk
	}
	frame.Set("chunks", list)
	termList := make([]any, len(terms))
	for i, term := range terms {
		termList[i] = term
	}
	frame.Set("terms", termList)
	result, err := p.call(ctx, frame)
	if err != nil {
		return nil, err
	}
	if result.Ground == nil {
		return nil, errorOf(failed(FailResult))
	}
	return result.Ground, nil
}

// overflowMessage is CPython's OverflowError text of int(float('inf')).
const overflowMessage = "cannot convert float infinity to integer"

// scoreChunkKeys are the chunk keys evaluation_api._chunk_docs reads.
var scoreChunkKeys = []string{"docnm_kwd", "document_name", "doc_id", "document_id", "page_num", "page_num_int", "page",
	"positions", "image_id", "img_id"}

// Score asks the evaluation row of one gold case over the worker's chunks:
// _score_retrieval(case, _chunk_docs(chunks)). The case (a stored gold case,
// JSONLoads' value domain) is sent as {question, gold_citations, negatives},
// each citation projected to {doc, page, region} with the conversions the
// fork's _gold_citations applies, so the frame stays finite: a citation whose
// doc is empty is dropped (the fork skips it before reading its page); a NaN
// page (or one holding a non-finite number) is sent as null (int() fails, the
// fork reads None); a doc or region holding a non-finite number is sent as its
// str(). A ±Infinity page is the fork's OverflowError: Score answers the
// evaluation's error row {question, error} without a frame. Shapes the fork
// would answer with another exception (a truthy citation that is not an
// object, a truthy citation list that is not a list, a question holding a
// non-finite number) are refused as FailProbeValue before any call.
func (p *Probe) Score(ctx context.Context, gold *pyvalue.Dict, chunks []*pyvalue.Dict) (*pyvalue.Dict, error) {
	question, _ := gold.Get("question")
	if !finite(question) {
		return nil, errorOf(failed(FailProbeValue))
	}
	projected := pyvalue.NewDict()
	projected.Set("question", question)
	for _, key := range []string{"gold_citations", "negatives"} {
		raw, _ := gold.Get(key)
		var items []any
		if pyvalue.Truthy(raw) {
			list, isList := raw.([]any)
			if !isList {
				return nil, errorOf(failed(FailProbeValue))
			}
			items = list
		}
		out := []any{}
		for _, item := range items {
			if !pyvalue.Truthy(item) {
				continue // (g or {}): no doc, skipped
			}
			cite, isDict := item.(*pyvalue.Dict)
			if !isDict {
				return nil, errorOf(failed(FailProbeValue))
			}
			doc, _ := cite.Get("doc")
			if !pyvalue.Truthy(doc) || pyvalue.Strip(pyvalue.Str(doc)) == "" {
				continue
			}
			page, _ := cite.Get("page")
			if f, isFloat := page.(float64); isFloat && math.IsInf(f, 0) {
				row := pyvalue.NewDict()
				text := ""
				if pyvalue.Truthy(question) {
					text = pyvalue.Strip(pyvalue.Str(question))
				}
				row.Set("question", text)
				row.Set("error", overflowMessage)
				return row, nil
			}
			if !finite(page) {
				page = nil
			}
			region, _ := cite.Get("region")
			if !finite(doc) {
				doc = pyvalue.Str(doc)
			}
			if !finite(region) {
				region = pyvalue.Str(region)
			}
			sent := pyvalue.NewDict()
			sent.Set("doc", doc)
			sent.Set("page", page)
			sent.Set("region", region)
			out = append(out, sent)
		}
		projected.Set(key, out)
	}
	list := make([]any, len(chunks))
	for i, chunk := range chunks {
		sent := pyvalue.NewDict()
		for _, key := range scoreChunkKeys {
			if value, ok := chunk.Get(key); ok {
				sent.Set(key, value)
			}
		}
		list[i] = sent
	}
	frame := pureFrame("score")
	frame.Set("case", projected)
	frame.Set("chunks", list)
	result, err := p.call(ctx, frame)
	if err != nil {
		return nil, err
	}
	if len(result.Score) == 0 {
		return nil, errorOf(failed(FailResult))
	}
	row, err := pyvalue.JSONLoads(string(result.Score), maxJSONDepth, pyvalue.SurrogateRefuse)
	if err != nil {
		return nil, errorOf(failed(FailResult))
	}
	dict, isDict := row.(*pyvalue.Dict)
	if !isDict {
		return nil, errorOf(failed(FailResult))
	}
	return dict, nil
}

// finite reports whether a JSONLoads value holds no NaN or infinity.
func finite(value any) bool {
	switch x := value.(type) {
	case float64:
		return !math.IsNaN(x) && !math.IsInf(x, 0)
	case []any:
		for _, item := range x {
			if !finite(item) {
				return false
			}
		}
	case *pyvalue.Dict:
		for _, key := range x.Keys() {
			item, _ := x.Get(key)
			if !finite(item) {
				return false
			}
		}
	}
	return true
}
