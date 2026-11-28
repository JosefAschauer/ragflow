package route

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"math"
	"math/big"
	"unicode/utf8"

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
// R-10 (fork fc9848db9): AvailableError is the repr of the exception the
// worker's map-name listing raised for this request (Available is then
// empty), nil when it listed; ListingErrors are the map locations the
// worker's lexicon could not list at start (fixed for the worker's life,
// never null on the wire).
type SymbolMaps struct {
	Maps           []SymbolMapFile `json:"maps"`
	Available      []string        `json:"available"`
	AvailableError *string         `json:"available_error"`
	KnownDomains   []string        `json:"known_domains"`
	ListingErrors  []string        `json:"listing_errors"`
}

// Failed reports whether this answer's map-name listing raised.
func (m *SymbolMaps) Failed() bool { return m.AvailableError != nil }

// SymbolMapFile is one loaded map file; SHA256 is nil when it did not read.
type SymbolMapFile struct {
	Name   string  `json:"name"`
	SHA256 *string `json:"sha256"`
}

// CoveragePlan is the coverage_plan answer: a map's probes and vocabulary
// gaps, Unknown when no file carries the name, or ReadError (the repr of the
// exception the worker's map-name listing raised, R-10) when the names could
// not be listed.
type CoveragePlan struct {
	Unknown        bool                `json:"unknown,omitempty"`
	Probes         []CoverageProbe     `json:"probes,omitempty"`
	VocabularyGaps map[string][]string `json:"vocabulary_gaps,omitempty"`
	ReadError      *string             `json:"read_error,omitempty"`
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

// GenerationCaller is a Caller that also reports the generation of the
// worker that answered (*worker.Pool).
type GenerationCaller interface {
	CallGeneration(ctx context.Context, request []byte) ([]byte, uint64, error)
}

var _ GenerationCaller = (*worker.Pool)(nil)

// call sends one pure frame (frame without request_id) and checks its answer.
func (p *Probe) call(ctx context.Context, frame *pyvalue.Dict) (*probeResult, error) {
	result, _, err := p.callGeneration(ctx, frame)
	return result, err
}

// callGeneration is call with the answering worker's generation (0 when the
// pool does not report one).
func (p *Probe) callGeneration(ctx context.Context, frame *pyvalue.Dict) (*probeResult, uint64, error) {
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
	// A lone surrogate (JSONLoads' SurrogatePass form) is not UTF-8: the
	// worker's frame decoder would fail and end the worker (review r1).
	if len(body) > worker.MaxRequestFrame || !utf8.Valid(body) {
		return nil, 0, errorOf(failed(FailProbeValue))
	}
	var answer []byte
	var generation uint64
	var err error
	if pool, reports := p.Pool.(GenerationCaller); reports {
		answer, generation, err = pool.CallGeneration(ctx, body)
	} else {
		answer, err = p.Pool.Call(ctx, body)
	}
	if err != nil {
		return nil, 0, errorOf(workerFailure(err))
	}
	result, err := decodeProbe(answer)
	if err != nil || result.RequestID != id {
		return nil, 0, errorOf(failed(FailResult))
	}
	switch {
	case result.Boundary != "":
		return nil, 0, errorOf(&labError{code: FailBoundary, boundary: result.Boundary})
	case result.Refused:
		return nil, 0, errorOf(failed(FailGateway))
	case result.Error != nil:
		return nil, 0, &Error{Code: codeException, Message: result.Error.Str, Exception: true, Str: result.Error.Str}
	}
	return result, generation, nil
}

func pureFrame(kind string) *pyvalue.Dict {
	frame := pyvalue.NewDict()
	frame.Set("type", kind)
	return frame
}

// SymbolMaps asks the worker's map files, map names and known domains.
func (p *Probe) SymbolMaps(ctx context.Context) (*SymbolMaps, error) {
	maps, _, err := p.symbolMaps(ctx)
	return maps, err
}

// symbolMaps is SymbolMaps with the answering worker's generation.
func (p *Probe) symbolMaps(ctx context.Context) (*SymbolMaps, uint64, error) {
	result, generation, err := p.callGeneration(ctx, pureFrame("symbol_maps"))
	if err != nil {
		return nil, 0, err
	}
	if result.Maps == nil || result.Maps.ListingErrors == nil {
		return nil, 0, errorOf(failed(FailResult))
	}
	return result.Maps, generation, nil
}

// CoveragePlan asks a map's probes and vocabulary gaps.
func (p *Probe) CoveragePlan(ctx context.Context, symbolMap string) (*CoveragePlan, error) {
	frame := pureFrame("coverage_plan")
	frame.Set("symbol_map", symbolMap)
	result, err := p.call(ctx, frame)
	if err != nil {
		return nil, err
	}
	plan := result.Plan
	if plan == nil || (plan.ReadError != nil && (plan.Unknown || plan.Probes != nil || plan.VocabularyGaps != nil)) {
		return nil, errorOf(failed(FailResult))
	}
	return plan, nil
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
// JSONLoads' value domain) is sent as {question, gold_citations, negatives}
// in the order the fork's _gold_citations reads it (positives, then
// negatives), each citation projected to {doc, page, region} with the
// conversions it applies, so the frame stays finite: a citation whose doc is
// empty is dropped (the fork skips it before reading its page); a NaN page
// (or one holding a non-finite number) is sent as null (int() fails, the fork
// reads None); a doc or region holding a non-finite number is sent as its
// str(). A ±Infinity page is the fork's OverflowError: Score answers the
// evaluation runner's error row {question, error} without a frame. A part the
// fork cannot read (a truthy citation list that is not a list, a truthy
// citation that is not an object) is sent unprojected, a non-finite one
// replaced by a finite value of the same type, and nothing after it: the
// worker's scorer raises the fork's exception, which Score answers as the
// runner's row {question, error: str(exc)} (evaluation_api.py one()). A
// question holding a non-finite number is refused as FailProbeValue.
func (p *Probe) Score(ctx context.Context, gold *pyvalue.Dict, chunks []*pyvalue.Dict) (*pyvalue.Dict, error) {
	question, _ := gold.Get("question")
	if !finite(question) {
		return nil, errorOf(failed(FailProbeValue))
	}
	projected := pyvalue.NewDict()
	projected.Set("question", question)
	malformed := false
	for _, key := range []string{"gold_citations", "negatives"} {
		out := []any{}
		raw, _ := gold.Get(key)
		if malformed || !pyvalue.Truthy(raw) {
			projected.Set(key, out)
			continue
		}
		items, isList := raw.([]any)
		if !isList {
			projected.Set(key, finiteStandIn(raw))
			malformed = true
			continue
		}
		for _, item := range items {
			if !pyvalue.Truthy(item) {
				continue // (g or {}): no doc, skipped
			}
			cite, isDict := item.(*pyvalue.Dict)
			if !isDict {
				out = append(out, finiteStandIn(item))
				malformed = true
				break
			}
			doc, _ := cite.Get("doc")
			if !pyvalue.Truthy(doc) || pyvalue.Strip(pyvalue.Str(doc)) == "" {
				continue
			}
			page, _ := cite.Get("page")
			if f, isFloat := page.(float64); isFloat && math.IsInf(f, 0) {
				return runnerRow(question, overflowMessage), nil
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
		var routeErr *Error
		if errors.As(err, &routeErr) && routeErr.Exception {
			return runnerRow(question, routeErr.Message), nil
		}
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

// runnerRow is the evaluation runner's error row of a case:
// {"question": str(question or "").strip(), "error": message}.
func runnerRow(question any, message string) *pyvalue.Dict {
	text := ""
	if pyvalue.Truthy(question) {
		text = pyvalue.Strip(pyvalue.Str(question))
	}
	row := pyvalue.NewDict()
	row.Set("question", text)
	row.Set("error", message)
	return row
}

// finiteStandIn is a malformed citation value as the frame can carry it: the
// value itself when finite, else a finite value of the same Python type
// (1.0 for a float; [0] for a list; an object's values nulled, its keys kept),
// which raises the same exception in _gold_citations.
func finiteStandIn(value any) any {
	if finite(value) {
		return value
	}
	switch x := value.(type) {
	case float64:
		return 1.0
	case []any:
		return []any{big.NewInt(0)}
	case *pyvalue.Dict:
		out := pyvalue.NewDict()
		for _, key := range x.Keys() {
			out.Set(key, nil)
		}
		return out
	}
	return value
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
