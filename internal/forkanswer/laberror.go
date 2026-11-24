package forkanswer

import (
	"context"
	"encoding/json"
	"strconv"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery"
	"ragflow/internal/forkquery/route"
)

// LabError is the lab's own answer on the fork chat path: a refusal of a shape
// or feature the lab does not serve (W0 §6), or a failure of the lab's
// machinery. It is never a fork answer; its text is fixed and never contains
// "not_found", "401" or "unauthorized". It unwraps to a code-102 CodedError, so
// the chat handler's non-stream CodedError branch answers it without an arm
// of its own.
type LabError struct {
	Refusal bool
	Code    string
	// Sent reports that the fork turn already sent the frame itself; the
	// stream path's fail does not send it again.
	Sent   bool
	reason string
}

func (e *LabError) Error() string {
	if e.Refusal {
		return "lab refused " + e.Code + ": " + e.reason
	}
	return "lab failure " + e.Code + ": " + e.reason
}

// Coded is the error's envelope form: code 102 with the lab text.
func (e *LabError) Coded() *common.CodedError {
	return common.NewCodedError(common.CodeDataError, e.Error())
}

func (e *LabError) Unwrap() error { return e.Coded() }

// Refuse is the refusal code with its fixed reason.
func Refuse(code string) *LabError {
	return &LabError{Refusal: true, Code: code, reason: reason(refusalReasons, code)}
}

// RefuseWith is a refusal whose reason is the fork's own text (invalid_messages).
func RefuseWith(code, reason string) *LabError {
	return &LabError{Refusal: true, Code: code, reason: reason}
}

// Failure is the failure code with its fixed reason.
func Failure(code string) *LabError {
	return &LabError{Code: code, reason: reason(failureReasons, code)}
}

func reason(table map[string]string, code string) string {
	if text, ok := table[code]; ok {
		return text
	}
	return "unnamed lab code"
}

// Refusal codes of the chat path (W0 §6 as amended by w2d_design.md §4.2 B2):
// the query route's codes where the trigger is the same, chat-only codes
// beside them.
const (
	RefuseProfile             = route.RefuseProfile
	RefuseDatasetIDSpelling   = route.RefuseDatasetIDSpelling
	RefuseParserConfig        = route.RefuseParserConfig
	RefuseStreamFlag          = "stream_flag"
	RefuseInvalidMessages     = "invalid_messages"
	RefuseQuestionAndMessages = "question_and_messages"
	RefuseNoStoreHistory      = "no_store_history"
	RefusePassAllHistory      = "pass_all_history"
	RefuseChatModelOverride   = "chat_model_override"
	RefuseClientTools         = "client_tools"
	RefuseTTS                 = "tts"
	RefuseUseKG               = route.RefuseUseKG
	RefuseSQLRetrieval        = "sql_retrieval"
	RefuseWebSearch           = "web_search"
	RefuseReasoning           = "reasoning"
	RefuseKeyword             = route.RefuseKeyword
	RefuseCrossLanguages      = route.RefuseCrossLanguages
	RefuseTocEnhance          = route.RefuseTocEnhance
	RefuseTagKBs              = route.RefuseTagKBs
	RefuseAttachments         = "attachments"
	RefuseVisionRerank        = "vision_rerank"
	RefuseMetaFilterAuto      = route.RefuseMetaFilterAuto
	RefuseVisualGraphHarvest  = "visual_graph_harvest"
)

var refusalReasons = map[string]string{
	RefuseProfile:             "every dataset of the chat must carry the fork profile",
	RefuseDatasetIDSpelling:   "the dialog's dataset ids must be spelled as stored (case and trailing spaces)",
	RefuseStreamFlag:          "`stream` must be true or false (the route and the answer worker read null differently)",
	RefuseParserConfig:        "a dataset's parser_config cannot be sent to the answer worker (non-finite number or nesting)",
	RefuseInvalidMessages:     "every item of `messages` must be an object with `role` and `content`",
	RefuseQuestionAndMessages: "`question` and `messages` cannot both be given (the question is stored, the fork answers from messages)",
	RefuseNoStoreHistory:      "fork chats always store their history (store_history_messages false is not served)",
	RefusePassAllHistory:      "pass_all_history_messages is not served on fork chats (the stored history is the turn's)",
	RefuseChatModelOverride:   "llm_id is not served on fork chats (the dialog's chat model answers)",
	RefuseClientTools:         "`tools` and `toolcall_session` are not accepted in a chat request (client tool binding is refused)",
	RefuseTTS:                 "text-to-speech is not served on fork chats",
	RefuseUseKG:               "knowledge-graph retrieval is not served on fork chats",
	RefuseSQLRetrieval:        "datasets with a field_map (SQL retrieval) are not served on fork chats",
	RefuseWebSearch:           "web search is not served on fork chats",
	RefuseReasoning:           "the agentic reasoning loop is not served on fork chats",
	RefuseKeyword:             "keyword extraction is not served on fork chats",
	RefuseCrossLanguages:      "cross-language rewriting is not served on fork chats",
	RefuseTocEnhance:          "TOC enhancement is not served on fork chats",
	RefuseTagKBs:              "datasets with tag datasets are not served on fork chats",
	RefuseAttachments:         "message attachments are not served on fork chats",
	RefuseVisionRerank:        "a vision rerank model is not served on fork chats",
	RefuseMetaFilterAuto:      "metadata filter generation (auto, semi_auto) needs a chat model call the lab has not measured",
	RefuseVisualGraphHarvest:  "datasets with visual_graph_harvest push visual-graph harvests (not served in the lab)",
}

// Failure codes of the lab's machinery on the chat path.
const (
	FailDelegation = route.FailDelegation
	FailWorker     = route.FailWorker
	FailStart      = route.FailStart
	FailBusy       = route.FailBusy
	FailDeadline   = route.FailDeadline
	FailMemory     = route.FailMemory
	FailBoundary   = route.FailBoundary
	FailResult     = route.FailResult
	FailGateway    = route.FailGateway
	// FailDisconnect is a client gone before the answer ended: the worker is
	// killed and nothing is written (w2d_design.md §4.3 C3).
	FailDisconnect = "client_disconnected"
)

var failureReasons = map[string]string{
	FailDelegation: "the read delegation could not be registered",
	FailWorker:     "the answer worker did not answer",
	FailStart:      "the answer worker has not started",
	FailBusy:       "every answer worker is busy and the queue is full",
	FailDeadline:   "the turn's time budget ran out",
	FailMemory:     "the answer worker exceeded its memory bound",
	FailBoundary:   "the answer worker refused the turn at its boundary",
	FailResult:     "the answer worker's frame is malformed",
	FailGateway:    "the read gateway refused a request of the answer worker",
	FailDisconnect: "the client went away before the answer ended",
}

// RouteSuccess is a non-stream fork turn's answer: the route's JSON envelope
// as bytes, written by the handler as given (c.Data), so the worker's data
// keeps its numbers and strings and the lab marker has a carrier. It travels
// in ChatCompletions' error position (the handler is its only reader).
type RouteSuccess struct{ Body json.RawMessage }

func (*RouteSuccess) Error() string { return "fork answer: non-stream success" }

// RouteError is a non-stream fork turn's route exception: the fork's
// server_error_response body with its HTTP status, written as given.
type RouteError struct {
	Status int
	Body   json.RawMessage
}

func (e *RouteError) Error() string { return "fork answer: route error " + strconv.Itoa(e.Status) }

// Delegations is the read gateway's registry as a chat turn uses it
// (*forkquery.Registry): one delegation per turn, its deadline moved while
// the turn runs, released after it.
type Delegations interface {
	Register(d forkquery.Delegation) (string, error)
	Extend(token string, deadline time.Time)
	Refused(token string) []string
	Admitted(token string) map[string]int
	Release(token string)
}

var _ Delegations = (*forkquery.Registry)(nil)

// Service is what a chat turn needs from the answer workers: the Answerer,
// the registry its delegation is registered in, and the turn's bounds
// (fork_sidecar.answer.timeout and drain_timeout).
type Service struct {
	Answerer    Answerer
	Delegations Delegations
	// TenantDefaults reads a tenant's default models for the frame's
	// tenant_defaults (dao.TenantDefaultModels).
	TenantDefaults func(ctx context.Context, tenantID string) (*entity.UserTenant, error)
	// Timeout is the outer cap of a turn until its bound or draining frame
	// (inv-199a): a stream turn's bound frame replaces it by the fork's
	// silence bound, a draining frame by DrainTimeout.
	Timeout time.Duration
	// DrainTimeout bounds the drain after the answer (draining to terminal);
	// zero is DefaultDrainTimeout.
	DrainTimeout time.Duration
	// Now is the clock (tests); nil is time.Now.
	Now func() time.Time
	// KeepaliveInterval is the silence after which a stream turn sends a
	// keepalive comment (the fork's _SSE_KEEPALIVE_INTERVAL_SECONDS); zero
	// is DefaultKeepalive.
	KeepaliveInterval time.Duration
	// WriteMargin is the time between the stream's end and the delegation
	// deadline in which the terminal frames are written; zero is the route's
	// WriteMargin (tests shorten it).
	WriteMargin time.Duration
}

// Margin is the configured write margin.
func (s *Service) Margin() time.Duration {
	if s.WriteMargin > 0 {
		return s.WriteMargin
	}
	return route.WriteMargin
}

// DefaultKeepalive is the fork's SSE keepalive interval (chat_api.py:109).
const DefaultKeepalive = 15 * time.Second

// DefaultDrainTimeout is fork_sidecar.answer.drain_timeout's default.
const DefaultDrainTimeout = 120 * time.Second

// Drain is the configured drain bound.
func (s *Service) Drain() time.Duration {
	if s.DrainTimeout > 0 {
		return s.DrainTimeout
	}
	return DefaultDrainTimeout
}

// Keepalive is the configured keepalive interval.
func (s *Service) Keepalive() time.Duration {
	if s.KeepaliveInterval > 0 {
		return s.KeepaliveInterval
	}
	return DefaultKeepalive
}

// Clock is the service's time source.
func (s *Service) Clock() time.Time {
	if s.Now != nil {
		return s.Now()
	}
	return time.Now()
}

// Deadline is the delegation deadline a turn beginning at now registers
// with: the outer cap plus the route's write margin (w2d_design.md §3.4). The
// turn moves it (Delegations.Extend) on its bound, activity and draining
// frames.
func (s *Service) Deadline(now time.Time) time.Time {
	return now.Add(s.Timeout).Add(s.Margin())
}
