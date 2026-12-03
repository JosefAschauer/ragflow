package visioncanonical

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"unicode/utf8"

	"ragflow/internal/forkquery/worker"
)

// AdmitProtocol is the admission worker's wire version (vision_sidecar/ADMIT.md):
// the fork's admission() and toc_requested(), the functions plan mode calls, on
// a re-parse's records before anything is purged, in a long-lived worker.
const AdmitProtocol = "fork-admit.v1"

// MaxAdmitDocuments bounds one admit frame (canonical_admit.py
// MAX_ADMIT_DOCUMENTS); a caller sends one frame per dataset and splits a
// larger batch.
const MaxAdmitDocuments = 256

// admitLimits are the result-frame bounds: plan mode's identifier, depth and
// number bounds (forkrun.SidecarLimits) for ids and vision settings.
var admitLimits = Limits{MaxIdentifierBytes: 255, MaxJSONDepth: 64, MaxNumberBytes: 4300}

// The worker's identifier grammar (canonical.py identifier) for the request id
// and the scope; a value outside it would end the worker as a protocol error.
var (
	admitIdentifier = regexp.MustCompile(`^[A-Za-z0-9_.:-]{1,128}$`)
	// admitCode is a per-document invalid code (canonical_query.boundary_code).
	admitCode = regexp.MustCompile(`^[a-z_]{1,64}$`)
)

// AdmitContract is the admission worker's start frame and identity on the
// worker frames (internal/forkquery/worker).
type AdmitContract struct{}

func (AdmitContract) Frame() ([]byte, error) { return []byte(`{"type":"start"}`), nil }

func (AdmitContract) Protocol() string { return AdmitProtocol }

func (AdmitContract) Name() string { return "canonical-admit" }

// NewAdmitPool is a worker pool of admission workers: cfg's process, bounds
// and budgets, with the admission contract and answer check.
func NewAdmitPool(cfg worker.Config) (*worker.Pool, error) {
	cfg.Start = AdmitContract{}
	cfg.CheckAnswer = CheckAdmitAnswer
	return worker.NewPool(cfg)
}

// AdmitScope names one document of an admit frame.
type AdmitScope struct {
	TenantID string `json:"tenant_id"`
	KBID     string `json:"kb_id"`
	DocID    string `json:"doc_id"`
}

// AdmitDocument is one document's records: exactly plan mode's doc,
// kb_parser_config and chunking_config (PlanRequest), without the source.
type AdmitDocument struct {
	Scope          AdmitScope      `json:"scope"`
	Doc            json.RawMessage `json:"doc"`
	KBParserConfig json.RawMessage `json:"kb_parser_config"`
	ChunkingConfig json.RawMessage `json:"chunking_config"`
}

// AdmitRequest is one admit frame: the documents of one dataset.
type AdmitRequest struct {
	RequestID string
	Documents []AdmitDocument
}

type admitFrame struct {
	Type      string          `json:"type"`
	RequestID string          `json:"request_id"`
	Profile   string          `json:"profile"`
	Documents []AdmitDocument `json:"documents"`
}

// AdmitVerdict is the worker's answer for one document. Invalid is set when
// the document's records are outside the boundary or the fork's predicates
// raised (a fixed code): the document was not judged. Otherwise Refused lists
// the stages the lab does not run (admission()'s list); VisionSettings may be
// set beside a refusal and is meaningful only for an admitted document, as is
// FigureDescription, LLMExtras and ChatLLMID (PlanResult's).
type AdmitVerdict struct {
	DocID             string          `json:"doc_id"`
	Invalid           *string         `json:"invalid"`
	Refused           []string        `json:"refused"`
	Vision            bool            `json:"vision"`
	VisionSettings    *VisionSettings `json:"vision_settings"`
	TOC               bool            `json:"toc"`
	FigureDescription bool            `json:"figure_description"`
	LLMExtras         bool            `json:"llm_extras"`
	ChatLLMID         string          `json:"chat_llm_id"`
}

// Admitted reports a judged document with no refused stage.
func (v AdmitVerdict) Admitted() bool { return v.Invalid == nil && len(v.Refused) == 0 }

// AdmitResult is one verdict per requested document, in request order.
type AdmitResult struct {
	RequestID string
	Verdicts  []AdmitVerdict
}

// AdmitCaller is the worker pool (*worker.Pool).
type AdmitCaller interface {
	Call(ctx context.Context, request []byte) ([]byte, error)
}

// CallAdmit sends one admit frame to pool and returns the checked verdicts. A
// request this client must not send is ErrRequest before the pool; a pool error
// (busy, not started, deadline, crash, protocol, memory: worker.Err*) is
// returned as it is; an answer that does not match the request is
// worker.ErrProtocol.
func CallAdmit(ctx context.Context, pool AdmitCaller, req AdmitRequest) (*AdmitResult, error) {
	if err := checkAdmitRequest(req); err != nil {
		return nil, err
	}
	frame, err := json.Marshal(admitFrame{Type: "admit", RequestID: req.RequestID, Profile: Profile, Documents: req.Documents})
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrRequest, err)
	}
	if len(frame) > worker.MaxRequestFrame {
		return nil, fmt.Errorf("%w: admit frame of %d bytes over %d", ErrRequest, len(frame), worker.MaxRequestFrame)
	}
	raw, err := pool.Call(ctx, frame)
	if err != nil {
		return nil, err
	}
	result, err := CheckAdmitResult(req, raw)
	if err != nil {
		return nil, fmt.Errorf("%w: %v", worker.ErrProtocol, err)
	}
	return result, nil
}

// checkAdmitRequest refuses what the worker answers as a frame-level protocol
// error (ADMIT.md "Checks"), so no request of this client ends the worker.
func checkAdmitRequest(req AdmitRequest) error {
	if !admitIdentifier.MatchString(req.RequestID) {
		return fmt.Errorf("%w: admit request id", ErrRequest)
	}
	if len(req.Documents) == 0 || len(req.Documents) > MaxAdmitDocuments {
		return fmt.Errorf("%w: %d documents in one admit frame (1-%d)", ErrRequest, len(req.Documents), MaxAdmitDocuments)
	}
	seen := make(map[string]bool, len(req.Documents))
	first := req.Documents[0].Scope
	for _, d := range req.Documents {
		s := d.Scope
		if !admitIdentifier.MatchString(s.TenantID) || !admitIdentifier.MatchString(s.KBID) || !admitIdentifier.MatchString(s.DocID) {
			return fmt.Errorf("%w: admit scope", ErrRequest)
		}
		if s.TenantID != first.TenantID || s.KBID != first.KBID {
			return fmt.Errorf("%w: admit frame spans more than one dataset", ErrRequest)
		}
		if seen[s.DocID] {
			return fmt.Errorf("%w: document %s twice in one admit frame", ErrRequest, s.DocID)
		}
		seen[s.DocID] = true
		for _, raw := range []json.RawMessage{d.Doc, d.KBParserConfig, d.ChunkingConfig} {
			var m map[string]json.RawMessage
			if json.Unmarshal(raw, &m) != nil || m == nil {
				return fmt.Errorf("%w: document %s records are not JSON objects", ErrRequest, s.DocID)
			}
		}
	}
	return nil
}

// CheckAdmitResult checks a result frame against its request: the answer's
// shape (CheckAdmitAnswer), the request id, and one verdict per requested
// document with the same ids in the same order.
func CheckAdmitResult(req AdmitRequest, answer []byte) (*AdmitResult, error) {
	if err := CheckAdmitAnswer(answer); err != nil {
		return nil, err
	}
	var frame struct {
		RequestID string         `json:"request_id"`
		Verdicts  []AdmitVerdict `json:"verdicts"`
	}
	if err := json.Unmarshal(answer, &frame); err != nil {
		return nil, err
	}
	if frame.RequestID != req.RequestID {
		return nil, errors.New("answer for another request")
	}
	if len(frame.Verdicts) != len(req.Documents) {
		return nil, fmt.Errorf("%d verdicts for %d documents", len(frame.Verdicts), len(req.Documents))
	}
	for i, v := range frame.Verdicts {
		if v.DocID != req.Documents[i].Scope.DocID {
			return nil, fmt.Errorf("verdict %d is not for the requested document", i)
		}
	}
	return &AdmitResult{RequestID: frame.RequestID, Verdicts: frame.Verdicts}, nil
}

var verdictKeys = []string{"doc_id", "invalid", "refused", "vision", "vision_settings", "toc", "figure_description", "llm_extras",
	"chat_llm_id"}

// CheckAdmitAnswer validates a result frame's whole shape (ADMIT.md "result");
// the pool ends a worker whose frame it rejects. It sees the answer only: the
// ids against the request are CheckAdmitResult's.
func CheckAdmitAnswer(answer []byte) error {
	if err := inspectJSON(answer, admitLimits); err != nil {
		return err
	}
	var top map[string]json.RawMessage
	if err := json.Unmarshal(answer, &top); err != nil {
		return err
	}
	if !hasExactly(top, "type", "request_id", "verdicts") || string(top["type"]) != `"result"` {
		return errors.New("result frame keys")
	}
	var verdicts []json.RawMessage
	if json.Unmarshal(top["verdicts"], &verdicts) != nil || len(verdicts) == 0 || len(verdicts) > MaxAdmitDocuments {
		return errors.New("verdicts is not a list of 1-256 entries")
	}
	for i, raw := range verdicts {
		if err := checkVerdict(raw); err != nil {
			return fmt.Errorf("verdict %d: %w", i, err)
		}
	}
	return nil
}

func checkVerdict(raw json.RawMessage) error {
	var m map[string]json.RawMessage
	if json.Unmarshal(raw, &m) != nil || !hasExactly(m, verdictKeys...) {
		return errors.New("verdict keys")
	}
	var v struct {
		DocID             *string   `json:"doc_id"`
		Invalid           *string   `json:"invalid"`
		Refused           *[]string `json:"refused"`
		Vision            *bool     `json:"vision"`
		TOC               *bool     `json:"toc"`
		FigureDescription *bool     `json:"figure_description"`
		LLMExtras         *bool     `json:"llm_extras"`
		ChatLLMID         *string   `json:"chat_llm_id"`
	}
	// The key set is exact (above); vision_settings is checked below.
	if json.Unmarshal(raw, &v) != nil || v.DocID == nil || v.Refused == nil || v.Vision == nil || v.TOC == nil ||
		v.FigureDescription == nil || v.LLMExtras == nil || v.ChatLLMID == nil {
		return errors.New("verdict types")
	}
	if utf8.RuneCountInString(*v.ChatLLMID) > maxChatLLMIDRunes {
		return errors.New("chat_llm_id over 512 characters")
	}
	if !identifier(*v.DocID, admitLimits) {
		return errors.New("doc_id")
	}
	if !isNull(m["invalid"]) && (v.Invalid == nil || !admitCode.MatchString(*v.Invalid)) {
		return errors.New("invalid code")
	}
	seen := make(map[string]bool, len(*v.Refused))
	for _, stage := range *v.Refused {
		if !refusalLabel(stage) || seen[stage] {
			return errors.New("refused labels")
		}
		seen[stage] = true
	}
	settings := !isNull(m["vision_settings"])
	if *v.Vision != settings {
		return errors.New("vision flag and settings disagree")
	}
	if settings {
		if !exactObject(m["vision_settings"], "vision_quantization", "vision_sparse_mode", "vision_sparse_model_id",
			"vision_retrieval_id") {
			return errors.New("vision_settings keys")
		}
		sd := json.NewDecoder(bytes.NewReader(m["vision_settings"]))
		sd.DisallowUnknownFields()
		var s VisionSettings
		if sd.Decode(&s) != nil || !validVisionSettings(s, admitLimits) {
			return errors.New("vision_settings values")
		}
	}
	if v.Invalid != nil && (len(*v.Refused) > 0 || *v.Vision || *v.TOC || *v.FigureDescription || *v.LLMExtras || *v.ChatLLMID != "") {
		return errors.New("an invalid document carries a judgement")
	}
	return nil
}

// hasExactly reports whether m has exactly the given keys (values may be null).
func hasExactly(m map[string]json.RawMessage, keys ...string) bool {
	if m == nil || len(m) != len(keys) {
		return false
	}
	for _, key := range keys {
		if _, ok := m[key]; !ok {
			return false
		}
	}
	return true
}
