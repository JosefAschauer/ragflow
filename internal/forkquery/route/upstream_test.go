package route

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// Pins of the kind dispatch's classification (unit 7b design §3.1, §4 D2-D14):
// Handler.Upstream over the golden world "T1 text, one dataset" (its dataset
// KB1 carries the fork profile) with upstream datasets beside it. Every
// fork-bound cell keeps every other step upstream-eligible, so the cell's own
// step is the only reason the request goes to the fork route, and the fork
// route then answers exactly as it answers the same request alone.

// upstreamLimit is the body limit of these pins; the golden body is far below it.
const upstreamLimit = 4096

// Ids of the datasets the pins add: two upstream datasets of KB1's owner and
// an upstream dataset of another tenant that KB1's owner cannot access.
const (
	upKB1     = "0a000000000000000000000000000001"
	upKB2     = "0a000000000000000000000000000002"
	foreignKB = "0f000000000000000000000000000001"
	unknownKB = "0e000000000000000000000000000001"
	// foreignTenant owns foreignKB.
	foreignTenant = "0f00000000000000000000000000000f"
)

type upstreamWorld struct {
	*t1
	handler     *Handler
	db          *gorm.DB
	contentType string
	identified  int
}

func newUpstreamWorld(t *testing.T) *upstreamWorld {
	t.Helper()
	v := newT1(t, "T1 text, one dataset")
	userID := v.g.IDMap["TA"]
	w := &upstreamWorld{t1: v, db: v.shell.Store.(*injectingStore).Store.(DBStore).DB,
		contentType: request(t, v.g, v.c).ContentType}
	w.handler = &Handler{Shell: v.shell, Secret: fixedSecret("s"), MaxContentLength: upstreamLimit,
		Auth: &fakeAuthStore{apiToken: map[string]string{"api-key": userID},
			byID: map[string]*AuthUser{userID: {ID: userID, AccessToken: "stored-token-of-TA"}}}}
	var kb1 entity.Knowledgebase
	if err := w.db.Where("id = ?", v.g.IDMap["KB1"]).Take(&kb1).Error; err != nil {
		t.Fatal(err)
	}
	for _, kb := range []struct{ id, tenant, permission string }{
		{upKB1, kb1.TenantID, kb1.Permission},
		{upKB2, kb1.TenantID, kb1.Permission},
		{foreignKB, foreignTenant, string(entity.TenantPermissionMe)},
	} {
		row := kb1
		row.ID, row.TenantID, row.Permission, row.Name = kb.id, kb.tenant, kb.permission, "kb-"+kb.id[:8]
		if err := w.db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}
	// The foreign tenant's owner membership: the tag's checker needs an active
	// owner (L29 M6), so foreignKB is a denial, not an error.
	valid := string(entity.StatusValid)
	if err := w.db.Create(&entity.UserTenant{ID: "ut-foreign-owner", UserID: foreignTenant, TenantID: foreignTenant,
		Role: "owner", InvitedBy: foreignTenant, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	return w
}

// identify is upstream's identity for these pins: the API key of TA.
func (w *upstreamWorld) identify(_ context.Context, authorization string) string {
	w.identified++
	if authorization == "Bearer api-key" {
		return w.g.IDMap["TA"]
	}
	return ""
}

// body is the golden request body with dataset_ids replaced (nil: removed).
func (w *upstreamWorld) body(t *testing.T, datasetIDs any) []byte {
	t.Helper()
	var payload map[string]any
	if err := json.Unmarshal(request(t, w.g, w.c).Body, &payload); err != nil {
		t.Fatal(err)
	}
	if datasetIDs == nil {
		delete(payload, "dataset_ids")
	} else {
		payload["dataset_ids"] = datasetIDs
	}
	raw, err := json.Marshal(payload)
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

func (w *upstreamWorld) kb1() string { return w.g.IDMap["KB1"] }

// newRequest is a request to the route; length -1 sends the body chunked.
func (w *upstreamWorld) newRequest(method string, body io.Reader, length int64, authorized bool) (*http.Request, *readRecorder) {
	rec := &readRecorder{ReadCloser: io.NopCloser(body)}
	r := httptest.NewRequest(method, "/api/v1/retrieval", nil)
	r.Body = rec
	r.ContentLength = length
	r.Header.Set("Content-Type", w.contentType)
	if authorized {
		r.Header.Set("Authorization", "Bearer api-key")
	}
	return r, rec
}

// answer is the fork route's answer to r.
func (w *upstreamWorld) answer(r *http.Request) (int, string) {
	rec := httptest.NewRecorder()
	w.handler.ServeHTTP(rec, r)
	return rec.Code, rec.Body.String()
}

// classify runs Upstream on a POST of body with TA's key and answers the
// verdict, the bytes the restored body holds and the request.
func (w *upstreamWorld) classify(t *testing.T, body []byte) (bool, *http.Request) {
	t.Helper()
	r, _ := w.newRequest(http.MethodPost, bytes.NewReader(body), int64(len(body)), true)
	return w.handler.Upstream(httptest.NewRecorder(), r, w.identify), r
}

// wantForkAsAlone checks that a request Upstream sent to the fork route is
// answered as the fork route answers the same body alone.
func (w *upstreamWorld) wantForkAsAlone(t *testing.T, r *http.Request, body []byte, contains string) {
	t.Helper()
	status, got := w.answer(r)
	alone, _ := w.newRequest(http.MethodPost, bytes.NewReader(body), int64(len(body)), true)
	wantStatus, want := w.answer(alone)
	if status != wantStatus || got != want {
		t.Errorf("fork answer after the dispatch %d %s, alone %d %s", status, got, wantStatus, want)
	}
	if !strings.Contains(got, contains) {
		t.Errorf("fork answer %s, want it to carry %q", got, contains)
	}
}

func restored(t *testing.T, r *http.Request) []byte {
	t.Helper()
	raw, err := io.ReadAll(r.Body)
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

// D2: every id carries the fork profile: the fork route, which receives the
// body's bytes and answers the golden success.
func TestUpstreamAllForkIDsGoToTheFork(t *testing.T) {
	w := newUpstreamWorld(t)
	body := w.body(t, []any{w.kb1()})
	up, r := w.classify(t, body)
	if up {
		t.Fatal("a fork-profile dataset classified as upstream")
	}
	w.wantForkAsAlone(t, r, body, `"code":0`)
}

// D3: a mixed selection stays with the fork route and its fork_profile refusal.
func TestUpstreamMixedSelectionGoesToTheFork(t *testing.T) {
	w := newUpstreamWorld(t)
	body := w.body(t, []any{upKB1, w.kb1()})
	up, r := w.classify(t, body)
	if up {
		t.Fatal("a mixed selection classified as upstream")
	}
	w.wantForkAsAlone(t, r, body, labMessage(refused(RefuseProfile)))
}

// fewerRows is a store whose row read answers fewer rows than ids (the
// collation's answer to two spellings of one id).
type fewerRows struct{ Store }

func (s fewerRows) KnowledgebasesByIDs(ctx context.Context, ids []string) ([]Knowledgebase, error) {
	rows, err := s.Store.KnowledgebasesByIDs(ctx, ids)
	if len(rows) > 1 {
		rows = rows[:len(rows)-1]
	}
	return rows, err
}

// D4: every id accessible but fewer rows than distinct ids: the fork route.
func TestUpstreamFewerRowsThanIDsGoToTheFork(t *testing.T) {
	w := newUpstreamWorld(t)
	w.shell.Store = fewerRows{w.shell.Store}
	body := w.body(t, []any{upKB1, upKB2})
	if up, _ := w.classify(t, body); up {
		t.Fatal("a row read with fewer rows than ids classified as upstream")
	}
}

// D4b: an unknown id beside an upstream one: the fork route's "You don't own".
func TestUpstreamUnknownIDGoesToTheFork(t *testing.T) {
	w := newUpstreamWorld(t)
	body := w.body(t, []any{upKB1, unknownKB})
	up, r := w.classify(t, body)
	if up {
		t.Fatal("an unknown id classified as upstream")
	}
	w.wantForkAsAlone(t, r, body, "You don't own the dataset "+unknownKB+".")
}

// D5: an existing upstream dataset the caller cannot access: the fork route's
// "You don't own", the same answer as for an unknown id.
func TestUpstreamInaccessibleIDGoesToTheFork(t *testing.T) {
	w := newUpstreamWorld(t)
	body := w.body(t, []any{upKB1, foreignKB})
	up, r := w.classify(t, body)
	if up {
		t.Fatal("an inaccessible dataset classified as upstream")
	}
	w.wantForkAsAlone(t, r, body, "You don't own the dataset "+foreignKB+".")
}

// failingReads fails one read of the classification while answering what an
// upstream selection would read.
type failingReads struct {
	Store
	accessible, rows bool
}

var errStoreRead = errors.New("store read failed")

func (s failingReads) Accessible(ctx context.Context, kbID, userID string) (bool, error) {
	if s.accessible {
		return true, errStoreRead
	}
	return s.Store.Accessible(ctx, kbID, userID)
}

func (s failingReads) KnowledgebasesByIDs(ctx context.Context, ids []string) ([]Knowledgebase, error) {
	rows, err := s.Store.KnowledgebasesByIDs(ctx, ids)
	if s.rows {
		return rows, errStoreRead
	}
	return rows, err
}

// §3.1 steps 6 and 7: a failed store read sends the request to the fork route.
func TestUpstreamStoreErrorGoesToTheFork(t *testing.T) {
	for _, store := range []failingReads{{accessible: true}, {rows: true}} {
		w := newUpstreamWorld(t)
		store.Store = w.shell.Store
		w.shell.Store = store
		if up, _ := w.classify(t, w.body(t, []any{upKB1})); up {
			t.Errorf("failed read %+v classified as upstream", store)
		}
	}
}

// countingStore counts the classification's reads.
type countingStore struct {
	Store
	reads *int
}

func (s countingStore) Accessible(ctx context.Context, kbID, userID string) (bool, error) {
	*s.reads++
	return s.Store.Accessible(ctx, kbID, userID)
}

func (s countingStore) KnowledgebasesByIDs(ctx context.Context, ids []string) ([]Knowledgebase, error) {
	*s.reads++
	return s.Store.KnowledgebasesByIDs(ctx, ids)
}

// D7: a GET with an upstream body and TA's key is the fork route's
// MethodNotAllowed; nothing is identified, read or looked up.
func TestUpstreamNonPostGoesToTheFork(t *testing.T) {
	w := newUpstreamWorld(t)
	var reads int
	w.shell.Store = countingStore{Store: w.shell.Store, reads: &reads}
	body := w.body(t, []any{upKB1})
	r, rec := w.newRequest(http.MethodGet, bytes.NewReader(body), int64(len(body)), true)
	if w.handler.Upstream(httptest.NewRecorder(), r, w.identify) {
		t.Fatal("a GET classified as upstream")
	}
	if w.identified != 0 || rec.n.Load() != 0 || reads != 0 {
		t.Errorf("GET: identified %d times, %d body bytes read, %d store reads", w.identified, rec.n.Load(), reads)
	}
	if status, got := w.answer(r); status != 200 || got != string(methodNotAllowed().Body) {
		t.Errorf("GET answer %d %s", status, got)
	}
}

// D8a: a fork-bound body reaches the fork route byte for byte: an encoding the
// decoder normalises (an escaped character, surrounding whitespace) survives
// the restore.
func TestUpstreamRestoresTheBodyBytes(t *testing.T) {
	w := newUpstreamWorld(t)
	golden := string(w.body(t, []any{w.kb1()}))
	escaped := fmt.Sprintf(`"\u%04x%s"`, w.kb1()[0], w.kb1()[1:])
	body := []byte(" \n" + strings.Replace(golden, `"`+w.kb1()+`"`, escaped, 1) + "\n\t")
	if !strings.Contains(string(body), escaped) {
		t.Fatalf("body %s does not carry the escaped id", body)
	}
	up, r := w.classify(t, body)
	if up {
		t.Fatal("a fork-profile dataset classified as upstream")
	}
	if got := restored(t, r); !bytes.Equal(got, body) {
		t.Fatalf("restored body %q, want %q", got, body)
	}
	r.Body = io.NopCloser(bytes.NewReader(body))
	w.wantForkAsAlone(t, r, body, `"code":0`)
}

// D8b: a declared length over the limit is the fork route's BodyTooLarge,
// with nothing read by the dispatch or the fork route.
func TestUpstreamDeclaredOversizeIsReadByNobody(t *testing.T) {
	w := newUpstreamWorld(t)
	body := append(w.body(t, []any{upKB1}), bytes.Repeat([]byte(" "), upstreamLimit)...)
	r, rec := w.newRequest(http.MethodPost, bytes.NewReader(body), int64(len(body)), true)
	if w.handler.Upstream(httptest.NewRecorder(), r, w.identify) {
		t.Fatal("an oversized body classified as upstream")
	}
	if rec.n.Load() != 0 {
		t.Errorf("the dispatch read %d bytes of a body declared over the limit", rec.n.Load())
	}
	if status, got := w.answer(r); status != 200 || got != string(BodyTooLarge().Body) || rec.n.Load() != 0 {
		t.Errorf("answer %d %s after %d bytes read", status, got, rec.n.Load())
	}
}

// D8c: a chunked body over the limit is the fork route's BodyTooLarge, read to
// limit+1 bytes in all.
func TestUpstreamChunkedOversizeIsTheForksTooLarge(t *testing.T) {
	w := newUpstreamWorld(t)
	body := append(w.body(t, []any{upKB1}), bytes.Repeat([]byte(" "), upstreamLimit)...)
	r, rec := w.newRequest(http.MethodPost, bytes.NewReader(body), -1, true)
	if w.handler.Upstream(httptest.NewRecorder(), r, w.identify) {
		t.Fatal("an oversized chunked body classified as upstream")
	}
	if status, got := w.answer(r); status != 200 || got != string(BodyTooLarge().Body) {
		t.Errorf("answer %d %s", status, got)
	}
	if got := rec.n.Load(); got != upstreamLimit+1 {
		t.Errorf("read %d bytes in all, want limit+1 = %d", got, upstreamLimit+1)
	}
}

// D9: bodies whose dataset_ids are not a non-empty list of strings, and an
// undecodable body, keep the fork route's answers.
func TestUpstreamBadDatasetIDsGoToTheFork(t *testing.T) {
	for _, tc := range []struct {
		name     string
		body     func(w *upstreamWorld) []byte
		contains string
	}{
		{"missing", func(w *upstreamWorld) []byte { return w.body(t, nil) }, "`dataset_ids` is required."},
		{"empty", func(w *upstreamWorld) []byte { return w.body(t, []any{}) }, "`dataset_ids` is required."},
		{"string", func(w *upstreamWorld) []byte { return w.body(t, upKB1) }, "`dataset_ids` should be a list"},
		{"non-string item", func(w *upstreamWorld) []byte { return w.body(t, []any{upKB1, 1}) },
			labMessage(refused(RefuseDatasetIDType))},
		{"undecodable", func(w *upstreamWorld) []byte {
			raw := w.body(t, []any{upKB1})
			return raw[:len(raw)-1]
		}, "<BadRequest '400: Bad Request'>"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w := newUpstreamWorld(t)
			body := tc.body(w)
			up, r := w.classify(t, body)
			if up {
				t.Fatal("classified as upstream")
			}
			w.wantForkAsAlone(t, r, body, tc.contains)
		})
	}
}

// D11: a repeated upstream id is one dataset: upstream, with the body intact.
func TestUpstreamDuplicateIDIsUpstream(t *testing.T) {
	w := newUpstreamWorld(t)
	body := w.body(t, []any{upKB1, upKB1, upKB2})
	up, r := w.classify(t, body)
	if !up {
		t.Fatal("a repeated upstream id classified as the fork's")
	}
	if got := restored(t, r); !bytes.Equal(got, body) {
		t.Errorf("restored body %q, want %q", got, body)
	}
}

// A second, case-folded spelling of dataset_ids goes to the fork: upstream's
// Go JSON binding would match it too (last match wins) and could search ids
// this check never saw.
func TestUpstreamCaseFoldedDatasetIDsKeyGoesToTheFork(t *testing.T) {
	w := newUpstreamWorld(t)
	var payload map[string]any
	if err := json.Unmarshal(w.body(t, []any{upKB1}), &payload); err != nil {
		t.Fatal(err)
	}
	for _, key := range []string{"DATASET_IDS", "Dataset_Ids", "dataſet_ids"} {
		t.Run(key, func(t *testing.T) {
			with := map[string]any{key: []any{upKB2}}
			for k, v := range payload {
				with[k] = v
			}
			body, err := json.Marshal(with)
			if err != nil {
				t.Fatal(err)
			}
			up, r := w.classify(t, body)
			if up {
				t.Fatalf("%s beside dataset_ids classified as upstream", key)
			}
			if got := restored(t, r); !bytes.Equal(got, body) {
				t.Errorf("restored body %q, want %q", got, body)
			}
		})
	}
}

// deadlineWriter is a ResponseWriter whose connection records the read
// deadlines set through the response controller.
type deadlineWriter struct {
	*httptest.ResponseRecorder
	read []time.Time
}

func (d *deadlineWriter) SetReadDeadline(t time.Time) error {
	d.read = append(d.read, t)
	return nil
}

// slowBody delivers its bytes in two halves with a pause between them and
// records the read deadlines set before its first read.
type slowBody struct {
	parts  [][]byte
	writer *deadlineWriter
	seen   []time.Time
	read   bool
}

func (s *slowBody) Read(p []byte) (int, error) {
	if !s.read {
		s.read = true
		s.seen = append([]time.Time{}, s.writer.read...)
	}
	if len(s.parts) == 0 {
		return 0, io.EOF
	}
	if len(s.parts) == 1 {
		time.Sleep(20 * time.Millisecond)
	}
	n := copy(p, s.parts[0])
	s.parts[0] = s.parts[0][n:]
	if len(s.parts[0]) == 0 {
		s.parts = s.parts[1:]
	}
	return n, nil
}

// D13: the dispatch extends the read deadline to the fork's body budget on the
// fork's clock before it reads; a slowly arriving body then reaches upstream
// or the fork route whole.
func TestUpstreamExtendsTheReadDeadlineBeforeTheRead(t *testing.T) {
	now := time.Date(2026, 11, 17, 12, 0, 0, 0, time.UTC)
	for _, tc := range []struct {
		ids []any
		up  bool
	}{{[]any{upKB1}, true}, {[]any{"KB1"}, false}} {
		w := newUpstreamWorld(t)
		w.shell.Now = func() time.Time { return now }
		for i, id := range tc.ids {
			if id == "KB1" {
				tc.ids[i] = w.kb1()
			}
		}
		body := w.body(t, tc.ids)
		writer := &deadlineWriter{ResponseRecorder: httptest.NewRecorder()}
		slow := &slowBody{parts: [][]byte{body[:len(body)/2], body[len(body)/2:]}, writer: writer}
		r, _ := w.newRequest(http.MethodPost, slow, -1, true)
		if got := w.handler.Upstream(writer, r, w.identify); got != tc.up {
			t.Errorf("%v: upstream %v, want %v", tc.ids, got, tc.up)
		}
		if len(slow.seen) != 1 || !slow.seen[0].Equal(now.Add(BodyTimeout)) {
			t.Errorf("%v: read deadlines before the first read %v, want [%v]", tc.ids, slow.seen, now.Add(BodyTimeout))
		}
		if got := restored(t, r); !bytes.Equal(got, body) {
			t.Errorf("%v: restored body %q, want %q", tc.ids, got, body)
		}
	}
}

// failOnce delivers its body, then fails one read, then reports EOF: an error
// that is not sticky.
type failOnce struct {
	body   []byte
	failed bool
}

var errBodyRead = errors.New("connection reset mid-body")

func (f *failOnce) Read(p []byte) (int, error) {
	if len(f.body) > 0 {
		n := copy(p, f.body)
		f.body = f.body[n:]
		return n, nil
	}
	if !f.failed {
		f.failed = true
		return 0, errBodyRead
	}
	return 0, io.EOF
}

// D14: a body read that fails once is the fork route's read-error answer, as
// the fork route alone answers it: the replay ends in the recorded error.
func TestUpstreamReplaysTheReadError(t *testing.T) {
	w := newUpstreamWorld(t)
	body := w.body(t, []any{upKB1})
	r, _ := w.newRequest(http.MethodPost, &failOnce{body: body}, -1, true)
	if w.handler.Upstream(httptest.NewRecorder(), r, w.identify) {
		t.Fatal("a failed body read classified as upstream")
	}
	status, got := w.answer(r)
	alone, _ := w.newRequest(http.MethodPost, &failOnce{body: body}, -1, true)
	wantStatus, want := w.answer(alone)
	if status != wantStatus || got != want || !strings.Contains(got, "<BadRequest '400: Bad Request'>") {
		t.Errorf("answer after the dispatch %d %s, alone %d %s", status, got, wantStatus, want)
	}
}
