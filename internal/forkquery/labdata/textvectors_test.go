package labdata

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/ingestion/forkindex"
)

// The payloads and selection below were digested by the Python selector's own
// functions (fq21b_measure.py canonical, evidence_sha256, selection_sha256)
// on 2026-10-15: the digests are the cross-language golden.
const (
	payloadC1 = `{"id":"c1","kb_id":"kb-a","doc_id":"doc-1","content_with_weight":"","content_ltks":""}`
	payloadC2 = `{"id":"c2","kb_id":"kb-a","doc_id":"doc-1","question_kwd":["","Ω q"],` +
		`"content_with_weight":"<b>&\"\\\n\t\u0001 中文 é\u007f","artifact_label":"Figure 1","content_ltks":""}`
	payloadC3 = `{"id":"c3","kb_id":"kb-b","doc_id":"doc-2","question_kwd":[],"content_with_weight":"  ","artifact_label":"",` +
		`"content_ltks":"","other":"x"}`
	testSelection = `{"collection":"ragflow_t","generated_at":"2026-10-15T00:00:00Z",` +
		`"predicate_source":{"path":"/w/string_utils.py","sha256":"abababababababababababababababababababababababababababababababab"},"rows":[` +
		`{"kb_id":"kb-a","doc_id":"doc-1","id":"c2","storage_id":"1ac5cb10-04ac-5abb-a06a-8595513e44cb","evidence_sha256":"60af6f6eb12040df9d6e4825fe1a0ef80b92d330169905aa09517bcc8bd25dbb"},` +
		`{"kb_id":"kb-a","doc_id":"doc-1","id":"c1","storage_id":"b9a508b5-c460-56e2-9c07-6d6a53cb1284","evidence_sha256":"bfadc7daf40c7ec0e9e548b6d3c3f46145fe875bbdc158387bd33171cb9260b7"},` +
		`{"kb_id":"kb-b","doc_id":"doc-2","id":"c3","storage_id":"d86ca3bf-29f3-5c1f-bfab-0e9be0964f2d","evidence_sha256":"4d14600cf9d44a3f58e07dbdc47b7c6e42e18bd84115cee259fbe1826e2140cc"}],` +
		`"sha256":"02064c4de6ffdd22b45364dac69cfd492f8895fd196f5ea5ae2856982134168f"}`
)

func TestEvidenceDigestMatchesThePythonSelector(t *testing.T) {
	for raw, want := range map[string]string{
		payloadC1: "bfadc7daf40c7ec0e9e548b6d3c3f46145fe875bbdc158387bd33171cb9260b7",
		payloadC2: "60af6f6eb12040df9d6e4825fe1a0ef80b92d330169905aa09517bcc8bd25dbb",
		payloadC3: "4d14600cf9d44a3f58e07dbdc47b7c6e42e18bd84115cee259fbe1826e2140cc",
	} {
		var payload map[string]any
		d := json.NewDecoder(strings.NewReader(raw))
		d.UseNumber()
		if err := d.Decode(&payload); err != nil {
			t.Fatal(err)
		}
		if got, err := evidenceSHA256(payload); err != nil || got != want {
			t.Fatalf("%s: %s %v, want %s", raw, got, err, want)
		}
	}
	if _, err := evidenceSHA256(map[string]any{"question_kwd": []any{json.Number("1.50")}}); err == nil {
		t.Fatal("a non-integer number was digested")
	}
}

// G6: the selection schema is validated before any read.
func TestTextVectorSelectionSchema(t *testing.T) {
	sel, err := parseTextVectorSelection([]byte(testSelection))
	if err != nil {
		t.Fatal(err)
	}
	if sel.Collection != "ragflow_t" || len(sel.Rows) != 3 || sel.Rows[1] != (TextVectorRow{"kb-a", "doc-1", "c1", "b9a508b5-c460-56e2-9c07-6d6a53cb1284",
		"bfadc7daf40c7ec0e9e548b6d3c3f46145fe875bbdc158387bd33171cb9260b7"}) {
		t.Fatalf("selection %+v", sel)
	}
	edit := func(change func(m map[string]any)) string {
		parsed, err := forkindex.StrictJSON([]byte(testSelection))
		if err != nil {
			t.Fatal(err)
		}
		change(parsed.(map[string]any))
		out, _ := json.Marshal(parsed)
		return string(out)
	}
	row := func(m map[string]any, i int) map[string]any { return m["rows"].([]any)[i].(map[string]any) }
	for name, text := range map[string]string{
		"not json":              "{",
		"duplicate key":         strings.Replace(testSelection, `{"collection":"ragflow_t",`, `{"collection":"ragflow_t","collection":"ragflow_t",`, 1),
		"missing generated_at":  edit(func(m map[string]any) { delete(m, "generated_at") }),
		"extra top-level key":   edit(func(m map[string]any) { m["scanned"] = 1 }),
		"predicate path empty":  edit(func(m map[string]any) { m["predicate_source"].(map[string]any)["path"] = "" }),
		"predicate extra key":   edit(func(m map[string]any) { m["predicate_source"].(map[string]any)["x"] = "y" }),
		"sha256 not hex":        edit(func(m map[string]any) { m["sha256"] = strings.ToUpper(m["sha256"].(string)) }),
		"vision collection":     edit(func(m map[string]any) { m["collection"] = "ragflow_t_vision" }),
		"metadata collection":   edit(func(m map[string]any) { m["collection"] = "ragflow_doc_meta_t" }),
		"no rows":               edit(func(m map[string]any) { m["rows"] = []any{} }),
		"row missing doc_id":    edit(func(m map[string]any) { delete(row(m, 0), "doc_id") }),
		"row extra key":         edit(func(m map[string]any) { row(m, 0)["content"] = "" }),
		"row id not a string":   edit(func(m map[string]any) { row(m, 0)["id"] = 2 }),
		"evidence not hex":      edit(func(m map[string]any) { row(m, 0)["evidence_sha256"] = "x" }),
		"storage id of another": edit(func(m map[string]any) { row(m, 0)["id"] = "c9" }),
		"rows unsorted": edit(func(m map[string]any) {
			rows := m["rows"].([]any)
			rows[0], rows[1] = rows[1], rows[0]
		}),
		"rows changed (sha256)": edit(func(m map[string]any) { row(m, 2)["doc_id"] = "doc-3" }),
		"other predicate file":  edit(func(m map[string]any) { m["predicate_source"].(map[string]any)["sha256"] = strings.Repeat("cd", 32) }),
	} {
		if _, err := parseTextVectorSelection([]byte(text)); err == nil {
			t.Errorf("%s: admitted", name)
		}
	}
}

// fakeTextQdrant serves a text collection's by-id reads from payloads and
// records every other request.
type fakeTextQdrant struct {
	t        *testing.T
	mu       sync.Mutex
	payloads map[string]string // storage id -> payload JSON
	deletes  [][]any           // has_id lists of the vector deletes
	writes   []string          // every request that is not a read
}

func (f *fakeTextQdrant) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	body, _ := io.ReadAll(r.Body)
	f.mu.Lock()
	defer f.mu.Unlock()
	respond := func(result string) { fmt.Fprintf(w, `{"status":"ok","result":%s}`, result) }
	switch {
	case r.Method == http.MethodGet && r.URL.Path == "/collections/ragflow_t/exists":
		respond(`{"exists":true}`)
	case r.Method == http.MethodPost && r.URL.Path == "/collections/ragflow_t/points":
		var req struct {
			IDs []string `json:"ids"`
		}
		if err := json.Unmarshal(body, &req); err != nil {
			f.t.Errorf("read body %s: %v", body, err)
		}
		var points []string
		for _, id := range req.IDs {
			if payload, ok := f.payloads[id]; ok {
				points = append(points, fmt.Sprintf(`{"id":%q,"payload":%s}`, id, payload))
			}
		}
		respond("[" + strings.Join(points, ",") + "]")
	default:
		f.writes = append(f.writes, r.Method+" "+r.URL.String())
		var req struct {
			Filter struct {
				Must []map[string]any `json:"must"`
			} `json:"filter"`
		}
		if r.URL.Path == "/collections/ragflow_t/points/vectors/delete" && json.Unmarshal(body, &req) == nil && len(req.Filter.Must) == 3 {
			f.deletes = append(f.deletes, req.Filter.Must[2]["has_id"].([]any))
		}
		respond(`{"status":"completed"}`)
	}
}

func textVectorFixture(t *testing.T, change func(payloads map[string]string)) (*fakeTextQdrant, *qdrant.Client, *TextVectorSelection) {
	t.Helper()
	f := &fakeTextQdrant{t: t, payloads: map[string]string{
		"1ac5cb10-04ac-5abb-a06a-8595513e44cb": payloadC2,
		"b9a508b5-c460-56e2-9c07-6d6a53cb1284": payloadC1,
		"d86ca3bf-29f3-5c1f-bfab-0e9be0964f2d": payloadC3,
	}}
	if change != nil {
		change(f.payloads)
	}
	server := httptest.NewServer(f)
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, server.Client())
	if err != nil {
		t.Fatal(err)
	}
	sel, err := parseTextVectorSelection([]byte(testSelection))
	if err != nil {
		t.Fatal(err)
	}
	return f, client, sel
}

// G6: the run deletes each batch only after its re-read matched, journals the
// intent before and the completion after each delete, and a rerun of the same
// selection skips the done batches.
func TestDeleteTextVectorsAppliesAfterTheReRead(t *testing.T) {
	f, client, sel := textVectorFixture(t, nil)
	dir := t.TempDir()
	report, err := DeleteTextVectors(context.Background(), TextVectorDeleteConfig{Selection: sel, Store: client, StateDir: dir})
	if err != nil {
		t.Fatal(err)
	}
	if report != (TextVectorDeleteReport{Batches: 2, Rows: 3, Checked: 3, Deleted: 3}) {
		t.Fatalf("report %+v", report)
	}
	want := [][]any{{"1ac5cb10-04ac-5abb-a06a-8595513e44cb", "b9a508b5-c460-56e2-9c07-6d6a53cb1284"}, {"d86ca3bf-29f3-5c1f-bfab-0e9be0964f2d"}}
	if !reflect.DeepEqual(f.deletes, want) || len(f.writes) != 2 {
		t.Fatalf("deletes %v writes %v", f.deletes, f.writes)
	}
	journal, err := os.ReadFile(filepath.Join(dir, textVectorJournalName))
	if err != nil {
		t.Fatal(err)
	}
	var states []string
	for _, line := range strings.Split(strings.TrimSpace(string(journal)), "\n") {
		var e textVectorEntry
		if err := json.Unmarshal([]byte(line), &e); err != nil {
			t.Fatal(err)
		}
		states = append(states, strings.TrimSpace(e.Kind+" "+e.Key+" "+e.State))
	}
	if !reflect.DeepEqual(states, []string{"header", "batch kb-a/doc-1/0 begin", "batch kb-a/doc-1/0 done", "batch kb-b/doc-2/0 begin", "batch kb-b/doc-2/0 done"}) {
		t.Fatalf("journal %v", states)
	}
	report, err = DeleteTextVectors(context.Background(), TextVectorDeleteConfig{Selection: sel, Store: client, StateDir: dir})
	if err != nil || report.Skipped != 3 || report.Deleted != 0 || len(f.writes) != 2 {
		t.Fatalf("rerun: %+v %v, writes %v", report, err, f.writes)
	}
	other := *sel
	other.SHA256 = strings.Repeat("0", 64)
	if _, err := DeleteTextVectors(context.Background(), TextVectorDeleteConfig{Selection: &other, Store: client, StateDir: dir}); err == nil {
		t.Fatal("a journal of another selection was reused")
	}
}

// G6: a missing point, a changed evidence field or a point now in another
// document stops the run before its batch is deleted.
func TestDeleteTextVectorsRefusesChangedPoints(t *testing.T) {
	const c1 = "b9a508b5-c460-56e2-9c07-6d6a53cb1284"
	for name, c := range map[string]struct {
		change func(map[string]string)
		reason string
	}{
		"missing point": {func(p map[string]string) { delete(p, c1) }, "missing"},
		"content changed": {func(p map[string]string) {
			p[c1] = strings.Replace(payloadC1, `"content_with_weight":""`, `"content_with_weight":"x"`, 1)
		}, "evidence digest"},
		"questions added": {func(p map[string]string) {
			p[c1] = strings.Replace(payloadC1, `"content_ltks":""`, `"content_ltks":"","question_kwd":["q"]`, 1)
		}, "evidence digest"},
		"tokens changed": {func(p map[string]string) {
			p[c1] = strings.Replace(payloadC1, `"content_ltks":""`, `"content_ltks":"a"`, 1)
		}, "evidence digest"},
		"label added": {func(p map[string]string) {
			p[c1] = strings.Replace(payloadC1, `"content_ltks":""`, `"content_ltks":"","artifact_label":"T"`, 1)
		}, "evidence digest"},
		"doc_id changed":        {func(p map[string]string) { p[c1] = strings.Replace(payloadC1, `"doc-1"`, `"doc-9"`, 1) }, "re-read"},
		"kb_id changed":         {func(p map[string]string) { p[c1] = strings.Replace(payloadC1, `"kb-a"`, `"kb-z"`, 1) }, "re-read"},
		"another row at the id": {func(p map[string]string) { p[c1] = strings.Replace(payloadC1, `"id":"c1"`, `"id":"c9"`, 1) }, "re-read"},
		"a non-integer in fields": {func(p map[string]string) {
			p[c1] = strings.Replace(payloadC1, `"content_ltks":""`, `"content_ltks":1.5`, 1)
		}, "non-integer"},
	} {
		t.Run(name, func(t *testing.T) {
			f, client, sel := textVectorFixture(t, c.change)
			_, err := DeleteTextVectors(context.Background(), TextVectorDeleteConfig{Selection: sel, Store: client, StateDir: t.TempDir()})
			if err == nil || !strings.Contains(err.Error(), c.reason) {
				t.Fatalf("err %v, want %q", err, c.reason)
			}
			if len(f.writes) != 0 {
				t.Fatalf("the refused batch (the first) was written: %v", f.writes)
			}
		})
	}
}

// G7: a dry run reads and checks every batch, sends no write and creates no
// journal or lock file; it refuses what an apply run refuses.
func TestDeleteTextVectorsDryRunWritesNothing(t *testing.T) {
	f, client, sel := textVectorFixture(t, nil)
	dir := t.TempDir()
	report, err := DeleteTextVectors(context.Background(), TextVectorDeleteConfig{Selection: sel, Store: client, StateDir: dir, DryRun: true})
	if err != nil || report != (TextVectorDeleteReport{DryRun: true, Batches: 2, Rows: 3, Checked: 3}) {
		t.Fatalf("dry run %+v %v", report, err)
	}
	if entries, _ := os.ReadDir(dir); len(f.writes) != 0 || len(entries) != 0 {
		t.Fatalf("dry run wrote: requests %v, files %v", f.writes, entries)
	}
	f, client, sel = textVectorFixture(t, func(p map[string]string) { delete(p, "d86ca3bf-29f3-5c1f-bfab-0e9be0964f2d") })
	if _, err := DeleteTextVectors(context.Background(), TextVectorDeleteConfig{Selection: sel, Store: client, DryRun: true}); err == nil || len(f.writes) != 0 {
		t.Fatalf("dry run over a missing point: %v, writes %v", err, f.writes)
	}
}

// A chunk id already in UUID form keeps its spelling in StorageID, while Qdrant
// (and so the selector's str(point.id)) reports the canonical lower-case
// hyphenated form: the selection check compares that form.
func TestSelectionStorageIDIsTheCanonicalPointID(t *testing.T) {
	for id, want := range map[string]string{
		"0123456789ABCDEF0123456789ABCDEF":              "01234567-89ab-cdef-0123-456789abcdef",
		"{01234567-89ab-cdef-0123-456789abcdef}":        "01234567-89ab-cdef-0123-456789abcdef",
		"urn:uuid:01234567-89AB-cdef-0123-456789abcdef": "01234567-89ab-cdef-0123-456789abcdef",
		"chunk-alpha": "99488333-91cb-54d5-85e8-751ef7f70f7d",
		"URN:UUID:01234567-89ab-cdef-0123-456789abcdef": "f9925cc0-ddf2-5825-8522-e9907f092ce0",
	} {
		if got, err := pointIDString(id); err != nil || got != want {
			t.Errorf("%s: %s %v, want %s", id, got, err, want)
		}
	}
	rows := []any{map[string]any{"kb_id": "kb-a", "doc_id": "doc-1", "id": "0123456789ABCDEF0123456789ABCDEF",
		"storage_id": "01234567-89ab-cdef-0123-456789abcdef", "evidence_sha256": strings.Repeat("e", 64)}}
	predicate := strings.Repeat("ab", 32)
	sum, err := pyCanonicalSHA256(map[string]any{"predicate_sha256": predicate, "rows": rows})
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(map[string]any{"collection": "ragflow_t", "generated_at": "2026-10-15T00:00:00Z",
		"predicate_source": map[string]any{"path": "/w/string_utils.py", "sha256": predicate}, "rows": rows, "sha256": sum})
	if _, err := parseTextVectorSelection(raw); err != nil {
		t.Fatalf("a UUID-form chunk id with its canonical storage id was refused: %v", err)
	}
}
