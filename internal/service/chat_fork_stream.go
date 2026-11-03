package service

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkanswer"
	"ragflow/internal/forkquery/worker"

	"go.uber.org/zap"
)

// The fork turn's stream loop (w2d_design.md §4.3, W0 §5): the worker's event
// frames relayed byte-preserving, a keepalive comment in every silence, one
// assistant/reference write holding the worker's persist, and the terminal
// frame's outcome, under the fork's silence bound (inv-199a). Every send goes
// through the turn's context-aware send;
// every failure after the stream began is sent here and returned as a
// LabError with Sent set, so ChatCompletions' fail never sends it again.

// forkTurnState is what forkTurn hands the relay: the registered delegation,
// the frame as sent and the session row.
type forkTurnState struct {
	answer  *forkanswer.Service
	token   string
	frame   *forkanswer.AnswerFrame
	session *entity.ChatSession
}

// Why a fork turn's stream context ended (inv-199a). forkRelay dispatches on
// context.Cause in this precedence: client gone > gateway refusal > silent >
// drain timeout > deadline. errForkClientGone also ends the relay from
// onEvent when a send fails: the pool kills the worker on it (W0 §4.4).
var (
	errForkClientGone       = errors.New("fork chat: the client went away")
	errForkSilent           = errors.New("fork chat: the producer went silent")
	errForkDrainTimeout     = errors.New("fork chat: the drain outlived its bound")
	errForkFallbackDeadline = fmt.Errorf("fork chat: the turn's outer cap passed: %w", context.DeadlineExceeded)
)

const (
	forkEndFrame               = "data:{\"code\": 0, \"message\": \"\", \"data\": true}\n\n"
	forkEndFrameRerankFallback = "data:{\"code\": 0, \"message\": \"\", \"data\": true, \"rerank_fallback\": true}\n\n"
	forkKeepaliveFrame         = ": keepalive\n\n"
	// forkSilentFrame is the fork relay's last frame when it cuts a silent
	// producer (chat_api.py:221); no end frame follows.
	forkSilentFrame = ": stream closed after producer went silent\n\n"
	// forkNoDeadline is how far a bound frame with no silence bound (the
	// fork never cuts the turn) moves the delegation deadline.
	forkNoDeadline = 100 * 365 * 24 * time.Hour
)

// forkRelay streams the worker's frames and ends the turn. The stream
// context has no deadline of its own (inv-199a): it ends with a named cause
// when the silence clock cuts the turn, the drain outlives its bound, the
// outer cap passes (a turn that sent no bound frame yet) or a send fails.
func (s *ChatSessionService) forkRelay(ctx context.Context, in forkTurnInput, st forkTurnState) (map[string]interface{}, error) {
	outcome, retire, events := "unknown", false, 0
	defer func() {
		// Every turn that did not end in a final answer is a Warn.
		log := common.Info
		if outcome != "final" {
			log = common.Warn
		}
		log("fork answer turn", zap.String("request_id", st.frame.RequestID), zap.String("session_id", st.session.ID),
			zap.String("outcome", outcome), zap.Bool("retire", retire), zap.Int("events", events),
			zap.Strings("refusals", st.answer.Delegations.Refused(st.token)), zap.Any("admitted", st.answer.Delegations.Admitted(st.token)))
	}()
	answer := st.answer
	streamCtx, cancel := context.WithCancelCause(ctx)
	defer cancel(nil)
	afterFunc := s.forkAfterFunc
	if afterFunc == nil {
		afterFunc = func(d time.Duration, f func()) forkStopper { return time.AfterFunc(d, f) }
	}
	// The outer cap until the bound or draining frame stops it; once it has
	// fired the stream context is cancelled and the turn is the deadline's.
	fallback := afterFunc(answer.Timeout, func() { cancel(errForkFallbackDeadline) })
	defer fallback.Stop()
	var drainTimer forkStopper
	defer func() {
		if drainTimer != nil {
			drainTimer.Stop()
		}
	}()
	clock := &forkSilence{now: answer.Clock, cancel: cancel}
	extend := func(d time.Duration) { answer.Delegations.Extend(st.token, answer.Clock().Add(d)) }
	// Every armed activity moves the delegation deadline past the next check.
	touch := func() {
		if bound, keepalive := clock.touch(); bound > 0 {
			extend(bound + keepalive + answer.Margin())
		}
	}
	var keepalive *forkKeepalive
	if in.stream {
		// Started before the stream so a turn waiting for a worker is kept
		// alive too; its ticks are the silence clock's checks. Stopped and
		// joined before any frame below and on every exit (the handler
		// closes the channel when ChatCompletions returns).
		keepalive = startForkKeepalive(ctx, answer.Keepalive(), in.send, s.forkTimer, clock)
		defer keepalive.stop()
	}
	onEvent := func(event *forkanswer.Event) error {
		if event == nil || event.Data == nil {
			return nil
		}
		events++
		touch()
		if !in.stream {
			return nil
		}
		if !in.send(streamCtx, "data:"+forkEventEnvelope(event.Data)+"\n\n") {
			return errForkClientGone
		}
		keepalive.signal()
		return nil
	}
	var held *forkanswer.Terminal
	onActivity := func(activity *forkanswer.Activity) error {
		switch activity.Type {
		case "bound":
			if !in.stream {
				// The worker reports liveness for stream turns only (ANSWER.md "bound").
				return fmt.Errorf("%w: bound frame in a non-stream turn", worker.ErrProtocol)
			}
			fallback.Stop()
			clock.arm(activity.IdleTimeout, activity.Keepalive)
			if activity.IdleTimeout == 0 {
				extend(forkNoDeadline)
			} else {
				extend(activity.IdleTimeout + activity.Keepalive + answer.Margin())
			}
		case "alive":
			touch()
		case "draining":
			// The answer is known: the silence clock and the outer cap stop,
			// the drain gets its own bound.
			clock.stop()
			fallback.Stop()
			held = activity.Draining
			extend(answer.Drain() + answer.Margin())
			drainTimer = afterFunc(answer.Drain(), func() { cancel(errForkDrainTimeout) })
		}
		return nil
	}
	terminal, err := answer.Answerer.Stream(streamCtx, st.frame, onEvent, onActivity)
	if terminal != nil {
		// Read before any return: a refused worker retires (canonical_answer.py),
		// and a refusal can also arrive with no terminal (a killed worker).
		retire = terminal.Retire
	}
	if keepalive != nil {
		keepalive.stop()
	}
	// The frames after the stream have their own short budget: a client that
	// stopped reading cannot hold the turn past it.
	post, cancelPost := context.WithTimeout(ctx, answer.Margin())
	defer cancelPost()
	send := func(data string) bool { return in.send(post, data) }
	fail := func(code string) (map[string]interface{}, error) {
		outcome = code
		return nil, s.forkFailure(post, in, code)
	}
	if ctx.Err() != nil {
		// The client went away: the worker was killed on the failed send or
		// the ended context; nothing is written (C3).
		return fail(forkanswer.FailDisconnect)
	}
	// A gateway refusal takes precedence over every answer of the worker and
	// over the way the stream ended (the Q1 route's order).
	if len(answer.Delegations.Refused(st.token)) > 0 {
		return fail(forkanswer.FailGateway)
	}
	if err != nil {
		cause := context.Cause(streamCtx)
		switch {
		case errors.Is(cause, errForkSilent):
			// The fork's relay: its comment, then the end of the stream; the
			// partial answer is not persisted (recorded deviation, inv-199b).
			outcome = "silent"
			send(forkSilentFrame)
			return nil, nil
		case errors.Is(cause, errForkDrainTimeout) && held != nil:
			// The fork never waits for a turn's siblings: the answer as of
			// the drain is the turn's (the worker was killed).
			common.Warn("fork answer drain timed out", zap.String("request_id", st.frame.RequestID))
			terminal, retire = held, true
		case streamCtx.Err() != nil:
			// The outer cap passed before a bound or draining frame (a
			// terminal that arrived with it is not an error).
			return fail(forkanswer.FailDeadline)
		default:
			common.Warn("fork answer worker call failed", zap.String("request_id", st.frame.RequestID), zap.Error(err))
			return fail(forkPoolFailure(err))
		}
	}
	if terminal == nil {
		return fail(forkanswer.FailResult)
	}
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
			send(forkEndFrameFor(terminal))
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
			if send("data:" + addJSONSpacesOutsideStrings(forkTerminalData(terminal)) + "\n\n") {
				send(forkEndFrameFor(terminal))
			}
			return nil, nil
		}
		// A setup-phase exception is the fork's plain JSON body: one frame,
		// no end frame (recorded deviation, W0 §5.1).
		send("data:" + addJSONSpacesOutsideStrings(forkTerminalData(terminal)) + "\n\n")
		return nil, nil
	}
	return fail(forkanswer.FailResult)
}

// forkFailure is the lab's failure of a turn after the stream began: the
// coded frame through the bounded send (never after a disconnect or past
// the post-stream budget), and the LabError that ChatCompletions' fail must
// not send again.
func (s *ChatSessionService) forkFailure(post context.Context, in forkTurnInput, code string) error {
	lab := forkanswer.Failure(code)
	if in.stream {
		if post.Err() == nil {
			in.send(post, codedSSEFrame(lab.Coded()))
		}
		lab.Sent = true
	}
	return lab
}

// forkPersist writes the worker's persist (the shadow state's last message
// and reference) once, as updateSessionMessages writes a turn, when the
// client is still there; a null persist writes nothing. False when the
// persist is not the assistant message the contract names or the write fails.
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
	// The turn's reference is stored on its assistant message (forkHistory
	// reads it back as the conversation's next reference entry).
	if latest, _ := reference.(map[string]interface{}); latest != nil {
		message["reference"] = latest
	}
	// The one writer's update (updateSessionMessages' shape), called here
	// directly so a failed save is seen: the fork's finally save would raise.
	updates := map[string]interface{}{"history_update": dao.ConversationHistoryUpdate{Message: message,
		QuestionID: stringValue(message["id"])}}
	if err := s.chatSessionDAO.UpdateByID(ctx, dao.DB, st.session.ID, updates); err != nil {
		common.Warn("fork answer persist write failed", zap.String("session_id", st.session.ID), zap.Error(err))
		return false
	}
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
	case errors.Is(err, worker.ErrDeadline), errors.Is(err, worker.ErrQueueTimeout):
		// A queue wait past answer.queue_timeout keeps the answer the turn
		// budget gave it before inv-199a.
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

// forkTimer is the keepalive's clock (time.Timer; tests inject one).
type forkTimer interface {
	C() <-chan time.Time
	Reset(d time.Duration)
	Stop()
}

type realForkTimer struct{ *time.Timer }

func (t realForkTimer) C() <-chan time.Time   { return t.Timer.C }
func (t realForkTimer) Reset(d time.Duration) { t.Timer.Reset(d) }
func (t realForkTimer) Stop()                 { t.Timer.Stop() }

func newForkTimer(d time.Duration) forkTimer { return realForkTimer{time.NewTimer(d)} }

// forkStopper is a pending call of the turn's outer cap or drain bound
// (*time.Timer from time.AfterFunc; tests inject one).
type forkStopper interface {
	Stop() bool
}

// forkSilence is a stream turn's silence clock (the fork's relay,
// chat_api.py:178-237, inv-199a): armed by the bound frame, reset by every
// event and alive frame, stopped by draining, and checked only on the
// keepalive's ticks. The relay's goroutine writes it, the keepalive's reads it.
type forkSilence struct {
	now    func() time.Time
	cancel context.CancelCauseFunc

	mu        sync.Mutex
	bound     time.Duration // 0: not armed (no bound frame, bound 0, cut or draining)
	keepalive time.Duration // the bound frame's keepalive interval; 0 before it
	last      time.Time
}

// arm starts the clock with the bound frame (the fork's clock starts with its
// producer, which Go sees end its setup).
func (c *forkSilence) arm(bound, keepalive time.Duration) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.bound, c.keepalive, c.last = bound, keepalive, c.now()
}

// touch records activity and returns the armed bound and keepalive interval.
func (c *forkSilence) touch() (time.Duration, time.Duration) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.bound > 0 {
		c.last = c.now()
	}
	return c.bound, c.keepalive
}

func (c *forkSilence) stop() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.bound = 0
}

// interval is the keepalive interval: the bound frame's once it arrived.
func (c *forkSilence) interval(fallback time.Duration) time.Duration {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.keepalive > 0 {
		return c.keepalive
	}
	return fallback
}

// cut is the check on a keepalive tick: a producer silent for the bound or
// longer ends the stream with errForkSilent (true).
func (c *forkSilence) cut() bool {
	c.mu.Lock()
	silent := c.bound > 0 && !c.now().Before(c.last.Add(c.bound))
	if silent {
		c.bound = 0
	}
	c.mu.Unlock()
	if silent {
		c.cancel(errForkSilent)
	}
	return silent
}

// forkKeepalive sends the fork's keepalive comment after every interval of
// silence on the stream and checks the silence clock on that tick. Events
// signal reset without blocking; a keepalive send is bounded by one interval,
// so a client that stopped reading cannot hold back the next check. The
// goroutine leaves on a cut or on stop, which ends a send in flight (its own
// context) and joins it.
type forkKeepalive struct {
	reset  chan struct{}
	done   chan struct{}
	cancel context.CancelFunc
	once   sync.Once
}

func startForkKeepalive(ctx context.Context, interval time.Duration, send func(context.Context, string) bool,
	newTimer func(time.Duration) forkTimer, clock *forkSilence) *forkKeepalive {
	if newTimer == nil {
		newTimer = newForkTimer
	}
	ctx, cancel := context.WithCancel(ctx)
	k := &forkKeepalive{reset: make(chan struct{}, 1), done: make(chan struct{}), cancel: cancel}
	go func() {
		defer close(k.done)
		timer := newTimer(interval)
		defer timer.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-k.reset:
				timer.Reset(clock.interval(interval))
			case <-timer.C():
				if clock.cut() {
					return
				}
				next := clock.interval(interval)
				// A failed send (client gone, stop, a full channel for one
				// interval) drops the tick; stop ends the loop.
				sendCtx, cancelSend := context.WithTimeout(ctx, next)
				send(sendCtx, forkKeepaliveFrame)
				cancelSend()
				timer.Reset(next)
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

// stop ends the goroutine, a send in flight included, and waits for it;
// safe to call more than once.
func (k *forkKeepalive) stop() {
	k.once.Do(k.cancel)
	<-k.done
}
