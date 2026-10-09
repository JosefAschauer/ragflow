package route

import (
	"bytes"
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/forkquery"
)

// readRecorder counts the bytes a handler reads of a request body.
type readRecorder struct {
	io.ReadCloser
	n atomic.Int64
}

func (r *readRecorder) Read(p []byte) (int, error) {
	n, err := r.ReadCloser.Read(p)
	r.n.Add(int64(n))
	return n, err
}

// handlerWorld is the golden world "T1 text, one dataset" behind a Handler on
// a real server: an API token of user TA, a scripted secret and body limit.
type handlerWorld struct {
	*t1
	handler *Handler
	store   *fakeAuthStore
	reads   atomic.Int64
	server  *httptest.Server
	body    []byte
}

func newHandlerWorld(t *testing.T, configure func(*http.Server)) *handlerWorld {
	t.Helper()
	v := newT1(t, "T1 text, one dataset")
	userID := v.g.IDMap["TA"]
	w := &handlerWorld{t1: v, body: request(t, v.g, v.c).Body}
	w.store = &fakeAuthStore{apiToken: map[string]string{"api-key": userID},
		byID: map[string]*AuthUser{userID: {ID: userID, AccessToken: "stored-token-of-TA"}}}
	w.handler = &Handler{Shell: v.shell, Auth: w.store, Secret: fixedSecret("s"), MaxContentLength: int64(len(w.body))}
	w.server = httptest.NewUnstartedServer(http.HandlerFunc(func(rw http.ResponseWriter, r *http.Request) {
		rec := &readRecorder{ReadCloser: r.Body}
		r.Body = rec
		w.handler.ServeHTTP(rw, r)
		w.reads.Store(rec.n.Load())
	}))
	if configure != nil {
		configure(w.server.Config)
	}
	w.server.Start()
	t.Cleanup(w.server.Close)
	return w
}

func (w *handlerWorld) do(t *testing.T, method string, body io.Reader, headers map[string]string) (int, string) {
	t.Helper()
	req, err := http.NewRequest(method, w.server.URL+"/api/v1/retrieval", body)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	resp, err := w.server.Client().Do(req)
	if err != nil {
		t.Fatalf("%s: %v", method, err)
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(resp.Body)
	if ct := resp.Header.Get("Content-Type"); ct != "application/json" {
		t.Errorf("Content-Type %q", ct)
	}
	return resp.StatusCode, string(raw)
}

var authorized = map[string]string{"Authorization": "Bearer api-key"}

// chunked is a body without a known length: the client sends it chunked.
type chunked struct{ io.Reader }

// The handler's order (plan v2 A6): method, then login_required, then the
// bounded body, then the shell; nothing is read before the user is known.
func TestHandlerOrder(t *testing.T) {
	w := newHandlerWorld(t, nil)
	status, body := w.do(t, http.MethodGet, bytes.NewReader(w.body), authorized)
	if status != 200 || !strings.Contains(body, "<MethodNotAllowed '405: Method Not Allowed'>") {
		t.Errorf("GET: %d %s", status, body)
	}
	if len(w.store.calls) != 0 || w.reads.Load() != 0 {
		t.Errorf("GET authenticated (%v) or read %d bytes", w.store.calls, w.reads.Load())
	}

	w.store.calls = nil
	status, body = w.do(t, http.MethodPost, bytes.NewReader(w.body), nil)
	if status != 401 || body != string(unauthenticated().Body) {
		t.Errorf("unauthenticated POST: %d %s", status, body)
	}
	if w.reads.Load() != 0 {
		t.Errorf("unauthenticated POST read %d bytes", w.reads.Load())
	}

	// Unauthenticated and oversized: still the 401, still unread.
	status, body = w.do(t, http.MethodPost, bytes.NewReader(append(w.body, ' ')), nil)
	if status != 401 || body != string(unauthenticated().Body) || w.reads.Load() != 0 {
		t.Errorf("unauthenticated oversized POST: %d %s, %d bytes read", status, body, w.reads.Load())
	}

	status, body = w.do(t, http.MethodPost, bytes.NewReader(w.body), authorized)
	if status != 200 || !strings.Contains(body, `"code":0`) {
		t.Errorf("authenticated POST: %d %s", status, body)
	}
	if len(w.worker.frames) != 1 {
		t.Errorf("worker called %d times", len(w.worker.frames))
	}
}

// The body limit (plan v2 A5, v3 B7): at the limit served; over it by
// Content-Length refused unread; over it chunked refused at limit+1.
func TestHandlerBodyLimit(t *testing.T) {
	w := newHandlerWorld(t, nil)
	over := append(append([]byte{}, w.body...), ' ')
	want := string(BodyTooLarge().Body)
	if !strings.Contains(want, "<RequestEntityTooLarge '413: Request Entity Too Large'>") || !strings.Contains(want, `"code":100`) {
		t.Fatalf("BodyTooLarge answer %s", want)
	}

	status, body := w.do(t, http.MethodPost, bytes.NewReader(over), authorized)
	if status != 200 || body != want || w.reads.Load() != 0 {
		t.Errorf("Content-Length over the limit: %d %s, %d bytes read", status, body, w.reads.Load())
	}
	status, body = w.do(t, http.MethodPost, chunked{bytes.NewReader(over)}, authorized)
	if status != 200 || body != want {
		t.Errorf("chunked over the limit: %d %s", status, body)
	}
	if got := w.reads.Load(); got != int64(len(w.body))+1 {
		t.Errorf("chunked over the limit read %d bytes, want limit+1 = %d", got, len(w.body)+1)
	}
	status, body = w.do(t, http.MethodPost, chunked{bytes.NewReader(w.body)}, authorized)
	if status != 200 || !strings.Contains(body, `"code":0`) {
		t.Errorf("chunked at the limit: %d %s", status, body)
	}
}

// The handler's own deadlines (plan v4 C7, C8) outlive the server's: an answer
// after the server's WriteTimeout, a body delivered past its ReadTimeout and
// an over-limit body refused past the WriteTimeout all reach the client.
func TestHandlerDeadlines(t *testing.T) {
	w := newHandlerWorld(t, func(s *http.Server) {
		s.ReadTimeout = 300 * time.Millisecond
		s.WriteTimeout = 200 * time.Millisecond
	})
	w.answerWith(func(_ *RetrieveFrame, golden *WorkerResult) (*WorkerResult, error) {
		time.Sleep(500 * time.Millisecond)
		return golden, nil
	})
	status, body := w.do(t, http.MethodPost, bytes.NewReader(w.body), authorized)
	if status != 200 || !strings.Contains(body, `"code":0`) {
		t.Errorf("answer after the server's WriteTimeout: %d %s", status, body)
	}

	// A chunked body that pauses past the server's ReadTimeout, then the slow answer.
	half := len(w.body) / 2
	slow := io.MultiReader(bytes.NewReader(w.body[:half]), pause(500*time.Millisecond), bytes.NewReader(w.body[half:]))
	status, body = w.do(t, http.MethodPost, chunked{slow}, authorized)
	if status != 200 || !strings.Contains(body, `"code":0`) {
		t.Errorf("slow body then a slow answer: %d %s", status, body)
	}

	// An over-limit chunked body arriving past the WriteTimeout.
	over := append(append([]byte{}, w.body...), ' ')
	slow = io.MultiReader(bytes.NewReader(over[:half]), pause(500*time.Millisecond), bytes.NewReader(over[half:]))
	status, body = w.do(t, http.MethodPost, chunked{slow}, authorized)
	if status != 200 || body != string(BodyTooLarge().Body) {
		t.Errorf("slow over-limit body: %d %s", status, body)
	}
}

// pause is a reader that waits once before reporting EOF.
func pause(d time.Duration) io.Reader {
	return &pauseReader{d: d}
}

type pauseReader struct {
	d    time.Duration
	done bool
}

func (p *pauseReader) Read([]byte) (int, error) {
	if !p.done {
		p.done = true
		time.Sleep(p.d)
	}
	return 0, io.EOF
}

// One deadline (plan v4 C7): the handler computes it after the body read and
// the delegation and the worker call both carry exactly it.
func TestHandlerSingleDeadline(t *testing.T) {
	w := newHandlerWorld(t, nil)
	w.shell.Timeout = 7 * time.Second
	var registered time.Time
	w.deleg.register = func(d forkquery.Delegation) { registered = d.Deadline }
	var workerDeadline time.Time
	w.worker.answer = func(frame *RetrieveFrame) (*WorkerResult, error) {
		return nil, context.DeadlineExceeded
	}
	w.shell.Worker = PoolWorker{Pool: callerFunc(func(ctx context.Context, request []byte) ([]byte, error) {
		workerDeadline, _ = ctx.Deadline()
		return nil, context.DeadlineExceeded
	})}
	before := time.Now()
	status, body := w.do(t, http.MethodPost, bytes.NewReader(w.body), authorized)
	after := time.Now()
	if status != 200 || !strings.Contains(body, labMessage(failed(FailWorker))) {
		t.Fatalf("answer: %d %s", status, body)
	}
	if registered.IsZero() || !registered.Equal(workerDeadline) {
		t.Errorf("delegation deadline %v, worker deadline %v: not one deadline", registered, workerDeadline)
	}
	if registered.Before(before.Add(7*time.Second)) || registered.After(after.Add(7*time.Second)) {
		t.Errorf("deadline %v is not now + Timeout (%v .. %v)", registered, before.Add(7*time.Second), after.Add(7*time.Second))
	}
}

// A direct caller's zero Deadline is filled at Serve entry with now + Timeout;
// a set Deadline wins over Timeout.
func TestServeDeadline(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	v.shell.Timeout = time.Hour
	var registered time.Time
	v.deleg.register = func(d forkquery.Delegation) { registered = d.Deadline }
	req := request(t, v.g, v.c)
	req.Deadline = time.Now().Add(5 * time.Second)
	if resp := v.shell.Serve(context.Background(), req); !strings.Contains(string(resp.Body), `"code":0`) {
		t.Fatalf("answer %s", resp.Body)
	}
	if !registered.Equal(req.Deadline) {
		t.Errorf("delegation deadline %v, want the request's %v", registered, req.Deadline)
	}
	registered = time.Time{}
	req.Deadline = time.Time{}
	before := time.Now()
	v.shell.Serve(context.Background(), req)
	if registered.Before(before.Add(time.Hour)) || registered.After(time.Now().Add(time.Hour)) {
		t.Errorf("zero deadline filled with %v, want now + Timeout", registered)
	}
}
