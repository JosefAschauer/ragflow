package qdrant

import (
	"context"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"syscall"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"

	"ragflow/internal/common"
)

// D6 (U10): the client's errors carry no Qdrant reply text, host or address;
// the client logs the detail once per failure.

const sendPath = "/collections/c1/points"

// observeQdrantLogs routes the global logger into an observer for one test.
func observeQdrantLogs(t *testing.T) *observer.ObservedLogs {
	t.Helper()
	core, logs := observer.New(zapcore.DebugLevel)
	old := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = old })
	return logs
}

// replyClient answers every request with one status and raw body below base.
func replyClient(t *testing.T, base string, status int, body string) (*Client, *[]string) {
	t.Helper()
	var seen []string
	hc := &http.Client{Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
		seen = append(seen, r.URL.Path)
		w := httptest.NewRecorder()
		w.WriteHeader(status)
		_, _ = w.WriteString(body)
		return w.Result(), nil
	})}
	c, err := NewClient(base, hc)
	if err != nil {
		t.Fatal(err)
	}
	return c, &seen
}

func wantText(t *testing.T, err error, want string, absent ...string) {
	t.Helper()
	if err == nil {
		t.Fatalf("error = nil, want %q", want)
	}
	if err.Error() != want {
		t.Fatalf("error = %q, want %q", err.Error(), want)
	}
	for _, s := range absent {
		if strings.Contains(err.Error(), s) {
			t.Fatalf("error %q carries %q", err.Error(), s)
		}
	}
}

// Q1: a refused connection is "transport: connection refused" (from the
// errno), with no host or port; the dial error stays reachable under the
// *url.Error.
func TestSendClosedPortIsTransport(t *testing.T) {
	srv := httptest.NewServer(http.NotFoundHandler())
	u := srv.URL
	srv.Close()
	c, err := NewClient(u, nil)
	if err != nil {
		t.Fatal(err)
	}
	host, port, _ := net.SplitHostPort(strings.TrimPrefix(u, "http://"))
	err = c.send(context.Background(), "POST", sendPath+"?wait=true", map[string]any{"a": 1}, nil)
	wantText(t, err, "qdrant POST "+sendPath+": transport: connection refused", host, ":"+port)
	var op *net.OpError
	if !errors.As(err, &op) {
		t.Fatalf("error %v does not unwrap to *net.OpError", err)
	}
}

// Q2: a DNS failure names no host; the *net.DNSError stays reachable.
func TestSendDNSFailureIsTransport(t *testing.T) {
	hc := &http.Client{Transport: &http.Transport{DialContext: func(context.Context, string, string) (net.Conn, error) {
		return nil, &net.DNSError{Err: "no such host", Name: "sentinel-dns.invalid", IsNotFound: true}
	}}}
	c, err := NewClient("http://sentinel-dns.invalid:6333", hc)
	if err != nil {
		t.Fatal(err)
	}
	err = c.send(context.Background(), "GET", "/collections", nil, nil)
	wantText(t, err, "qdrant GET /collections: transport", "sentinel-dns", "6333")
	var dns *net.DNSError
	if !errors.As(err, &dns) {
		t.Fatalf("error %v does not unwrap to *net.DNSError", err)
	}
}

// Q3: a client timeout is "timeout" and still a deadline error.
func TestSendTimeoutIsTimeout(t *testing.T) {
	release := make(chan struct{})
	srv := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) { <-release }))
	t.Cleanup(srv.Close)
	t.Cleanup(func() { close(release) }) // runs first: unblocks the handler before Close
	c, err := NewClient(srv.URL, &http.Client{Timeout: 50 * time.Millisecond})
	if err != nil {
		t.Fatal(err)
	}
	err = c.send(context.Background(), "GET", "/collections", nil, nil)
	wantText(t, err, "qdrant GET /collections: timeout")
	if !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("error %v is not context.DeadlineExceeded", err)
	}
}

// Q4: a refused redirect does not carry the server's Location.
func TestSendRefusedRedirectHidesLocation(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "http://sentinel-loc/qdrant/storage/x", http.StatusFound)
	}))
	t.Cleanup(srv.Close)
	c, err := NewClient(srv.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	err = c.send(context.Background(), "GET", "/collections", nil, nil)
	wantText(t, err, "qdrant GET /collections: transport", "sentinel-loc", "storage")
}

type cutBody struct{ err error }

func (b cutBody) Read([]byte) (int, error) { return 0, b.err }
func (cutBody) Close() error               { return nil }

// Q5: a cut reply body is "response read", with no address.
func TestSendBodyReadCutIsResponseRead(t *testing.T) {
	cut := &net.OpError{Op: "read", Net: "tcp",
		Source: &net.TCPAddr{IP: net.ParseIP("192.0.2.7"), Port: 41111},
		Addr:   &net.TCPAddr{IP: net.ParseIP("198.51.100.9"), Port: 6334},
		Err:    errors.New("connection reset by peer")}
	hc := &http.Client{Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 200, Header: http.Header{}, Body: cutBody{cut}, Request: r}, nil
	})}
	c, err := NewClient("http://qdrant.test", hc)
	if err != nil {
		t.Fatal(err)
	}
	err = c.send(context.Background(), "GET", "/collections", nil, nil)
	wantText(t, err, "qdrant GET /collections: response read", "192.0.2.7", "198.51.100.9", "41111", "6334")
	var op *net.OpError
	if !errors.As(err, &op) {
		t.Fatalf("error %v does not unwrap to *net.OpError", err)
	}
}

// Q10 (diff r1 F1): a reset connection adds "connection reset" on the Do and
// the read path, decided by the errno; a cause that only reads like a refused
// connection adds nothing.
func TestSendConnectionTokensComeFromErrno(t *testing.T) {
	reset := &net.OpError{Op: "read", Net: "tcp", Err: os.NewSyscallError("read", syscall.ECONNRESET)}
	for _, tc := range []struct {
		name  string
		rt    roundTripFunc
		want  string
		errno error
	}{
		{"reset on the read path", func(r *http.Request) (*http.Response, error) {
			return &http.Response{StatusCode: 200, Header: http.Header{}, Body: cutBody{reset}, Request: r}, nil
		}, "qdrant GET /collections: response read: connection reset", syscall.ECONNRESET},
		{"reset on the Do path", func(*http.Request) (*http.Response, error) { return nil, reset },
			"qdrant GET /collections: transport: connection reset", syscall.ECONNRESET},
		{"refused text without errno", func(*http.Request) (*http.Response, error) {
			return nil, errors.New("dial tcp 192.0.2.7:6333: connect: connection refused")
		}, "qdrant GET /collections: transport", nil},
	} {
		t.Run(tc.name, func(t *testing.T) {
			c, err := NewClient("http://qdrant.test", &http.Client{Transport: tc.rt})
			if err != nil {
				t.Fatal(err)
			}
			err = c.send(context.Background(), "GET", "/collections", nil, nil)
			wantText(t, err, tc.want, "192.0.2.7")
			if tc.errno != nil && !errors.Is(err, tc.errno) {
				t.Fatalf("error %v does not unwrap to %v", err, tc.errno)
			}
		})
	}
}

// Q11 (diff r1 F1): a status error names the code's standard status text, and
// nothing for a code without one.
func TestStatusErrorNamesTheStandardStatusText(t *testing.T) {
	for status, want := range map[int]string{
		http.StatusRequestTimeout:  "qdrant GET /collections: HTTP 408 Request Timeout",
		http.StatusTooManyRequests: "qdrant GET /collections: HTTP 429 Too Many Requests",
		599:                        "qdrant GET /collections: HTTP 599",
	} {
		c, _ := replyClient(t, "http://qdrant.test", status, `{"status":{"error":"sentinel temporary timeout"}}`)
		wantText(t, c.send(context.Background(), "GET", "/collections", nil, nil), want, "sentinel")
	}
}

const sentinelBody = `{"status":{"error":"Service internal error: /qdrant/storage/sentinel/wal: No space left"},"time":0.1}`

// Q6: a non-2xx answer is the status error without body; Path is the
// operation path, not the endpoint's base path.
func TestSendStatusErrorCarriesNoBody(t *testing.T) {
	c, seen := replyClient(t, "http://qdrant.test/sentinel-base", http.StatusInternalServerError, sentinelBody)
	err := c.send(context.Background(), "POST", sendPath+"?wait=true", map[string]any{"a": 1}, nil)
	wantText(t, err, "qdrant POST "+sendPath+": HTTP 500 Internal Server Error", "sentinel", "storage")
	var status *StatusError
	if !errors.As(err, &status) || status.Status != http.StatusInternalServerError {
		t.Fatalf("error %T %v is not the 500 status error", err, err)
	}
	if status.Path != sendPath {
		t.Fatalf("Path = %q, want %q", status.Path, sendPath)
	}
	if len(*seen) != 1 || (*seen)[0] != "/sentinel-base"+sendPath {
		t.Fatalf("requests = %v, want the base-prefixed path", *seen)
	}
}

// Q7: neither the envelope status nor a result's status reaches the text.
func TestSendEnvelopeStatusTextsAreFixed(t *testing.T) {
	c, _ := replyClient(t, "http://qdrant.test", 200, `{"status":"sentinel-status","result":null}`)
	wantText(t, c.send(context.Background(), "GET", "/collections", nil, nil),
		"qdrant GET /collections: status not ok", "sentinel")
	c, _ = replyClient(t, "http://qdrant.test", 200, `{"status":"ok","result":{"status":"sentinel-acknowledged"}}`)
	wantText(t, c.send(context.Background(), "PUT", sendPath, map[string]any{"a": 1}, nil),
		"qdrant PUT "+sendPath+": operation not completed", "sentinel")
}

// Q7b: a reply that does not decode, a result of the wrong type and a false
// result each have a fixed class and no reply bytes.
func TestSendDecodeFailuresAreFixed(t *testing.T) {
	c, _ := replyClient(t, "http://qdrant.test", 200, `Zsentinel`)
	err := c.send(context.Background(), "GET", "/collections", nil, nil)
	wantText(t, err, "qdrant GET /collections: invalid response", "Z", "sentinel")
	var syntax *json.SyntaxError
	if !errors.As(err, &syntax) {
		t.Fatalf("error %v does not unwrap to *json.SyntaxError", err)
	}

	c, _ = replyClient(t, "http://qdrant.test", 200, `{"status":"ok","result":"sentinel-string"}`)
	var out []int
	err = c.send(context.Background(), "GET", "/collections", nil, &out)
	wantText(t, err, "qdrant GET /collections: invalid response", "sentinel", "[]int", "string")

	c, _ = replyClient(t, "http://qdrant.test", 200, `{"status":"ok","result":false}`)
	wantText(t, c.send(context.Background(), "DELETE", "/collections/c1", nil, nil),
		"qdrant DELETE /collections/c1: operation not completed")
}

// Q7c: a payload batch op that is not completed hides Qdrant's status in the
// text and logs it.
func TestUpdatePayloadBatchStatusIsLogged(t *testing.T) {
	f := &fakeQdrant{t: t, collections: map[string]*fakeCollection{}, fail: map[string]int{}}
	batch := "POST /collections/" + u7Coll + "/points/batch"
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method+" "+r.URL.Path == batch {
			fakeReply(w, 200, []any{map[string]any{"status": "sentinel-batch"}})
			return
		}
		f.serve(w, r)
	}))
	t.Cleanup(srv.Close)
	c, err := NewClient(srv.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	s := NewChunkStore(c)
	mustInsert(t, s, map[string]any{"id": "a1", "doc_id": "dA", "title_tks": "old name", "content_ltks": "body",
		"q_4_vec": vec4(1, 0, 0, 0)})
	logs := observeQdrantLogs(t)
	err = s.UpdateChunks(bg, map[string]any{"doc_id": "dA"}, map[string]any{"docnm_kwd": "new.pdf", "title_tks": "new name"}, u7Base, u7DS)
	wantText(t, err, "Qdrant payload batch on "+u7Coll+": not completed", "sentinel")
	warn := logs.FilterLevelExact(zapcore.WarnLevel).All()
	if len(warn) != 1 || warn[0].ContextMap()["status"] != "sentinel-batch" || warn[0].ContextMap()["collection"] != u7Coll {
		t.Fatalf("warn logs = %v, want one with the batch status", warn)
	}
}

// Q8: one log entry per failure; 404 and 409 at Debug, the rest at Warn with
// the body; body and cause bounded by logBodyBytes.
func TestSendLogsEachFailureOnce(t *testing.T) {
	ctx := context.Background()
	t.Run("500 at Warn with body", func(t *testing.T) {
		logs := observeQdrantLogs(t)
		c, _ := replyClient(t, "http://qdrant.test/sentinel-base", http.StatusInternalServerError, sentinelBody)
		_ = c.send(ctx, "POST", sendPath, nil, nil)
		all := logs.All()
		if len(all) != 1 || all[0].Level != zapcore.WarnLevel {
			t.Fatalf("logs = %v, want one Warn", all)
		}
		m := all[0].ContextMap()
		if m["body"] != sentinelBody || m["method"] != "POST" || m["path"] != sendPath || m["status"] != int64(500) {
			t.Fatalf("fields = %v", m)
		}
	})
	for _, status := range []int{http.StatusNotFound, http.StatusConflict} {
		t.Run(http.StatusText(status)+" at Debug", func(t *testing.T) {
			logs := observeQdrantLogs(t)
			c, _ := replyClient(t, "http://qdrant.test", status, `{"status":{"error":"Not found"}}`)
			_ = c.send(ctx, "GET", sendPath, nil, nil)
			all := logs.All()
			if len(all) != 1 || all[0].Level != zapcore.DebugLevel {
				t.Fatalf("logs = %v, want one Debug", all)
			}
			if all[0].ContextMap()["body"] != `{"status":{"error":"Not found"}}` {
				t.Fatalf("fields = %v", all[0].ContextMap())
			}
		})
	}
	t.Run("over-cap body truncated", func(t *testing.T) {
		logs := observeQdrantLogs(t)
		c, _ := replyClient(t, "http://qdrant.test", http.StatusInternalServerError, strings.Repeat("b", logBodyBytes+904))
		_ = c.send(ctx, "GET", sendPath, nil, nil)
		all := logs.All()
		if len(all) != 1 {
			t.Fatalf("logs = %v", all)
		}
		if body, _ := all[0].ContextMap()["body"].(string); body != strings.Repeat("b", logBodyBytes) {
			t.Fatalf("body field length %d, want %d", len(body), logBodyBytes)
		}
	})
	t.Run("over-cap cause truncated", func(t *testing.T) {
		logs := observeQdrantLogs(t)
		hc := &http.Client{Transport: roundTripFunc(func(*http.Request) (*http.Response, error) {
			return nil, errors.New(strings.Repeat("c", logBodyBytes+904))
		})}
		c, err := NewClient("http://qdrant.test", hc)
		if err != nil {
			t.Fatal(err)
		}
		_ = c.send(ctx, "GET", sendPath, nil, nil)
		all := logs.All()
		if len(all) != 1 || all[0].Level != zapcore.WarnLevel || all[0].ContextMap()["class"] != "transport" {
			t.Fatalf("logs = %v, want one transport Warn", all)
		}
		if cause, _ := all[0].ContextMap()["cause"].(string); len(cause) != logBodyBytes || !strings.HasSuffix(cause, "ccc") {
			t.Fatalf("cause field length %d, want %d", len(cause), logBodyBytes)
		}
	})
}
