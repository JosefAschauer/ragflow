package service

import (
	"context"
	"errors"
	"sync"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkanswer"
	"ragflow/internal/forkquery/worker"

	"go.uber.org/zap"
)

// The fork turn's stream loop (w2d_design.md §4.3, W0 §5): the worker's event
// frames relayed byte-preserving, a keepalive comment in every silence, one
// assistant/reference write holding the worker's persist, and the terminal
// frame's outcome. Every send goes through the turn's context-aware send;
// every failure after the stream began is sent here and returned as a
// LabError with Sent set, so ChatCompletions' fail never sends it again.

// forkTurnState is what forkTurn hands the relay: the registered delegation,
// the frame as sent, the session row and its history, the question written
// at turn start and the delegation deadline.
type forkTurnState struct {
	answer   *forkanswer.Service
	token    string
	frame    *forkanswer.AnswerFrame
	session  *entity.ChatSession
	history  []interface{}
	question map[string]interface{}
	deadline time.Time
}

// errForkClientGone ends the relay from onEvent when a send fails: the pool
// kills the worker on it (W0 §4.4).
var errForkClientGone = errors.New("fork chat: the client went away")

const (
	forkEndFrame               = "data:{\"code\": 0, \"message\": \"\", \"data\": true}\n\n"
	forkEndFrameRerankFallback = "data:{\"code\": 0, \"message\": \"\", \"data\": true, \"rerank_fallback\": true}\n\n"
	forkKeepaliveFrame         = ": keepalive\n\n"
)

// forkRelay streams the worker's frames and ends the turn.
func (s *ChatSessionService) forkRelay(ctx context.Context, in forkTurnInput, st forkTurnState) (map[string]interface{}, error) {
	outcome, retire, events := "unknown", false, 0
	defer func() {
		common.Info("fork answer turn", zap.String("request_id", st.frame.RequestID), zap.String("session_id", st.session.ID),
			zap.String("outcome", outcome), zap.Bool("retire", retire), zap.Int("events", events),
			zap.Strings("refusals", st.answer.Delegations.Refused(st.token)), zap.Any("admitted", st.answer.Delegations.Admitted(st.token)))
	}()
	var keepalive *forkKeepalive
	if in.stream {
		// Started before the stream so a turn waiting for a worker is kept
		// alive too; stopped and joined before any frame below and on every
		// exit (the handler closes the channel when ChatCompletions returns).
		keepalive = startForkKeepalive(st.answer.Keepalive(), in.send)
		defer keepalive.stop()
	}
	onEvent := func(event *forkanswer.Event) error {
		if event == nil || event.Data == nil {
			return nil
		}
		events++
		if !in.stream {
			return nil
		}
		if !in.send("data:" + forkEventEnvelope(event.Data) + "\n\n") {
			return errForkClientGone
		}
		keepalive.signal()
		return nil
	}
	streamCtx, cancel := st.answer.StreamContext(ctx, st.deadline)
	defer cancel()
	terminal, err := st.answer.Answerer.Stream(streamCtx, st.frame, onEvent)
	if keepalive != nil {
		keepalive.stop()
	}
	fail := func(code string) (map[string]interface{}, error) {
		outcome = code
		return nil, s.forkFailure(ctx, in, code)
	}
	if ctx.Err() != nil {
		// The client went away: the worker was killed on the failed send or
		// the ended context; nothing is written (C3).
		return fail(forkanswer.FailDisconnect)
	}
	// A gateway refusal takes precedence over every answer of the worker.
	if len(st.answer.Delegations.Refused(st.token)) > 0 {
		return fail(forkanswer.FailGateway)
	}
	if err != nil {
		common.Warn("fork answer worker call failed", zap.String("request_id", st.frame.RequestID), zap.Error(err))
		return fail(forkPoolFailure(err))
	}
	if terminal == nil {
		return fail(forkanswer.FailResult)
	}
	retire = terminal.Retire
	if len(terminal.RerankFallback) > 0 {
		kinds := make([]string, 0, len(terminal.RerankFallback))
		for _, f := range terminal.RerankFallback {
			kinds = append(kinds, f.Kind)
		}
		common.Warn("fork answer rerank fallback", zap.String("session_id", st.session.ID), zap.Strings("kinds", kinds))
	}
	switch terminal.Type {
	case "refused":
		return fail(forkanswer.FailGateway)
	case "boundary":
		common.Warn("fork answer boundary", zap.String("request_id", st.frame.RequestID), zap.String("code", terminal.Code),
			zap.String("detail", terminal.Detail))
		return fail(forkanswer.FailBoundary)
	case "final":
		if !s.forkPersist(ctx, st, terminal.Persist) {
			return fail(forkanswer.FailResult)
		}
		outcome = "final"
		if in.stream {
			in.send(forkEndFrameFor(terminal))
			return nil, nil
		}
		return nil, &forkanswer.RouteSuccess{Body: forkSuccessBody(terminal)}
	case "error":
		outcome = "error_" + terminal.Phase
		if !in.stream {
			return nil, &forkanswer.RouteError{Status: forkErrorStatus(terminal), Body: forkTerminalData(terminal)}
		}
		if terminal.Phase == "generate" {
			// The fork's stream saves its shadow state in finally, then
			// sends the 500 payload and the end frame.
			if !s.forkPersist(ctx, st, terminal.Persist) {
				return fail(forkanswer.FailResult)
			}
			if in.send("data:" + addJSONSpacesOutsideStrings(forkTerminalData(terminal)) + "\n\n") {
				in.send(forkEndFrame)
			}
			return nil, nil
		}
		// A setup-phase exception is the fork's plain JSON body: one frame,
		// no end frame (recorded deviation, W0 §5.1).
		in.send("data:" + addJSONSpacesOutsideStrings(forkTerminalData(terminal)) + "\n\n")
		return nil, nil
	}
	return fail(forkanswer.FailResult)
}

// forkFailure is the lab's failure of a turn after the stream began: the
// coded frame through the context-aware send (never after a disconnect),
// and the LabError that ChatCompletions' fail must not send again.
func (s *ChatSessionService) forkFailure(ctx context.Context, in forkTurnInput, code string) error {
	lab := forkanswer.Failure(code)
	if in.stream {
		if ctx.Err() == nil {
			in.send(codedSSEFrame(lab.Coded()))
		}
		lab.Sent = true
	}
	return lab
}

// forkPersist writes the worker's persist (the shadow state's last message
// and reference) once, through updateSessionMessages, when the client is
// still there; a null persist writes nothing. False when the persist is not
// the assistant message the contract names.
func (s *ChatSessionService) forkPersist(ctx context.Context, st forkTurnState, persist *forkanswer.Persist) bool {
	if persist == nil || ctx.Err() != nil {
		return true
	}
	decoded, err := decodeNumbers(persist.Message)
	message, isObject := decoded.(map[string]interface{})
	if err != nil || !isObject || stringValue(message["role"]) != "assistant" {
		common.Warn("fork answer persist is not an assistant message", zap.String("session_id", st.session.ID), zap.Error(err))
		return false
	}
	reference, err := decodeNumbers(persist.Reference)
	if err != nil {
		common.Warn("fork answer persist reference", zap.String("session_id", st.session.ID), zap.Error(err))
		return false
	}
	messages := make([]map[string]interface{}, 0, len(st.history)+2)
	for _, item := range st.history {
		if m, ok := item.(map[string]interface{}); ok {
			messages = append(messages, m)
		}
	}
	messages = append(messages, st.question, message)
	s.updateSessionMessages(ctx, st.session, messages, []interface{}{reference})
	return true
}

// forkPoolFailure maps the pool's errors to the lab's failure codes (the Q1
// route's map).
func forkPoolFailure(err error) string {
	switch {
	case errors.Is(err, worker.ErrBusy):
		return forkanswer.FailBusy
	case errors.Is(err, worker.ErrNotStarted):
		return forkanswer.FailStart
	case errors.Is(err, worker.ErrDeadline):
		return forkanswer.FailDeadline
	case errors.Is(err, worker.ErrMemory):
		return forkanswer.FailMemory
	case errors.Is(err, worker.ErrProtocol), errors.Is(err, forkanswer.ErrMalformedFrame):
		return forkanswer.FailResult
	}
	return forkanswer.FailWorker
}

// forkEventEnvelope is the stream envelope around one event's data, assembled
// by concatenation: the worker's compact bytes with the fork's json.dumps
// spaces, never re-marshalled (no HTML escaping, numbers as written).
func forkEventEnvelope(data []byte) string {
	return `{"code": 0, "message": "", "data": ` + addJSONSpacesOutsideStrings(data) + `}`
}

func forkEndFrameFor(terminal *forkanswer.Terminal) string {
	if len(terminal.RerankFallback) > 0 {
		return forkEndFrameRerankFallback
	}
	return forkEndFrame
}

// forkSuccessBody is the non-stream envelope of a final: the route's
// get_json_result with the worker's data, the lab marker at the top level.
func forkSuccessBody(terminal *forkanswer.Terminal) []byte {
	body := `{"code": 0, "message": "success", "data": ` + addJSONSpacesOutsideStrings(forkTerminalData(terminal))
	if len(terminal.RerankFallback) > 0 {
		body += `, "rerank_fallback": true`
	}
	return []byte(body + "}")
}

func forkTerminalData(terminal *forkanswer.Terminal) []byte {
	if len(terminal.Data) == 0 {
		return []byte("null")
	}
	return terminal.Data
}

func forkErrorStatus(terminal *forkanswer.Terminal) int {
	if terminal.HTTPStatus != nil && *terminal.HTTPStatus > 0 {
		return *terminal.HTTPStatus
	}
	return 200
}

// forkKeepalive sends the fork's keepalive comment after every interval of
// silence on the stream. Events signal reset without blocking; the goroutine
// leaves only on stop, which joins it.
type forkKeepalive struct {
	reset chan struct{}
	quit  chan struct{}
	done  chan struct{}
	once  sync.Once
}

func startForkKeepalive(interval time.Duration, send func(string) bool) *forkKeepalive {
	k := &forkKeepalive{reset: make(chan struct{}, 1), quit: make(chan struct{}), done: make(chan struct{})}
	go func() {
		defer close(k.done)
		timer := time.NewTimer(interval)
		defer timer.Stop()
		for {
			select {
			case <-k.quit:
				return
			case <-k.reset:
				timer.Reset(interval)
			case <-timer.C:
				// A failed send (client gone) drops the tick; stop ends the loop.
				send(forkKeepaliveFrame)
				timer.Reset(interval)
			}
		}
	}()
	return k
}

// signal restarts the silence clock without waiting on the goroutine.
func (k *forkKeepalive) signal() {
	select {
	case k.reset <- struct{}{}:
	default:
	}
}

// stop ends the goroutine and waits for it; safe to call more than once.
func (k *forkKeepalive) stop() {
	k.once.Do(func() { close(k.quit) })
	<-k.done
}
