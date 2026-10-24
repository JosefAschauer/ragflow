package forkquery

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"reflect"
	"strings"
	"testing"
)

// answerRequest returns the recorded answer-path request of source ("tcm" or
// "music") and seq (testdata/answer_requests.json), its body checked against
// the recorded SHA-256 and its lab ids replaced by the golden generator's.
func answerRequest(t *testing.T, source string, seq int) recordedRequest {
	t.Helper()
	var file struct {
		IDs      map[string]string `json:"ids"`
		Requests []struct {
			Source    string `json:"source"`
			Seq       int    `json:"seq"`
			ReqSHA256 string `json:"req_sha256"`
			Method    string `json:"method"`
			Path      string `json:"path"`
			Body      string `json:"body"`
		} `json:"requests"`
	}
	if err := json.Unmarshal(readTestdata(t, "answer_requests.json"), &file); err != nil {
		t.Fatal(err)
	}
	names := map[string]string{"TA": TA, "KB1": KB1, "D1": D1, "D2": D2}
	for _, r := range file.Requests {
		if r.Seq != seq || !strings.HasSuffix(r.Source, "/"+source+"_store.jsonl") {
			continue
		}
		sum := sha256.Sum256([]byte(r.Body))
		if hex.EncodeToString(sum[:]) != r.ReqSHA256 {
			t.Fatalf("%s seq %d: body does not match req_sha256", source, seq)
		}
		path, body := r.Path, r.Body
		for recordedID, name := range file.IDs {
			id, ok := names[name]
			if !ok {
				t.Fatalf("unknown id name %q", name)
			}
			path, body = strings.ReplaceAll(path, recordedID, id), strings.ReplaceAll(body, recordedID, id)
		}
		return recordedRequest{Method: r.Method, Path: path, Body: json.RawMessage(body)}
	}
	t.Fatalf("no recorded answer request %s seq %d", source, seq)
	return recordedRequest{}
}

// The recorded section reads: S29 page windows (sinusitis_a seq 175, 27 pages;
// seq 202, one page as a list; music seq 20, 6 pages) and an S30 page (seq 154).
func sectionPages(t *testing.T) recordedRequest     { return answerRequest(t, "tcm", 175) }
func continuationPage(t *testing.T) recordedRequest { return answerRequest(t, "tcm", 154) }

func scrollFilter(body map[string]any) map[string]any { return body["filter"].(map[string]any) }

// onFilter returns r's body with change applied to its filter.
func onFilter(t *testing.T, r recordedRequest, change func(filter map[string]any)) []byte {
	return mutate(t, r, func(b map[string]any) { change(scrollFilter(b)) })
}

// wantAdmitted sends body as a text scroll and checks it is admitted as
// shape and forwarded verbatim.
func wantAdmitted(t *testing.T, v *env, token string, r recordedRequest, body []byte, shape string) {
	t.Helper()
	before := len(v.qdrant.forwarded())
	got := v.send(token, "POST", r.Path, body)
	if got.status != http.StatusOK || got.refusal != "" {
		t.Fatalf("status %d refusal %q body %s", got.status, got.refusal, got.body)
	}
	after := v.qdrant.forwarded()
	if len(after) != before+1 || !bytes.Equal(after[len(after)-1].Body, body) {
		t.Fatalf("not forwarded verbatim: %d forwarded", len(after)-before)
	}
	if got := shapeOf(t, v.reg.entries[token], recordedRequest{Method: r.Method, Path: r.Path, Body: body}); got != shape {
		t.Fatalf("shape %s, want %s", got, shape)
	}
}

func wantRefused(t *testing.T, v *env, token, path string, body []byte, code string) {
	t.Helper()
	before := len(v.qdrant.forwarded())
	got := v.send(token, "POST", path, body)
	if got.status != http.StatusForbidden || got.refusal != code {
		t.Fatalf("got %d %q %s, want refusal %q", got.status, got.refusal, got.body, code)
	}
	if code != RefusalScroll && len(v.qdrant.forwarded()) != before {
		t.Fatalf("a refused request reached Qdrant")
	}
}

// P1-P3, P6, P7: the recorded section reads are admitted and counted as text
// scrolls; S30's three identical pull-ins of one page (herpes_table seq 1188,
// 1190, 1200) are three first pages.
func TestSectionReadsAreAdmitted(t *testing.T) {
	for name, c := range map[string]struct {
		requests []recordedRequest
		shape    string
	}{
		"P1 page window":           {[]recordedRequest{sectionPages(t)}, shapeSectionPages},
		"P2 one page as a list":    {[]recordedRequest{answerRequest(t, "tcm", 202)}, shapeSectionPages},
		"P3 music page window":     {[]recordedRequest{answerRequest(t, "music", 20)}, shapeSectionPages},
		"P6 continuation page":     {[]recordedRequest{continuationPage(t)}, shapeContinuation},
		"P7 repeated continuation": {[]recordedRequest{answerRequest(t, "tcm", 1188), answerRequest(t, "tcm", 1190), answerRequest(t, "tcm", 1200)}, shapeContinuation},
	} {
		t.Run(name, func(t *testing.T) {
			v := newEnv(t)
			token := v.register(TA, datasets(KB1), nil, false)
			for _, r := range c.requests {
				wantAdmitted(t, v, token, r, r.bytes(), c.shape)
			}
			if got := v.reg.Admitted(token); !reflect.DeepEqual(got, map[string]int{"text_scroll": len(c.requests)}) {
				t.Fatalf("admitted %v", got)
			}
			if refused := v.reg.Refused(token); refused != nil {
				t.Fatalf("refusals %v", refused)
			}
		})
	}
}

// P4: the recorded drain and restart of one chain (sinusitis_a seq 190 first
// page, 191 its continuation, 193 the identical first page again, 194 the
// identical continuation): every page is admitted and the chain is forgotten
// after the last page.
func TestSectionChainDrainAndRestart(t *testing.T) {
	const offset = "88e6603d-c302-56fc-8dc7-3182850dbf2f" // the recorded continuation's offset
	v := newEnv(t)
	v.qdrant.paginate, v.qdrant.next = true, offset
	token := v.register(TA, datasets(KB1), nil, false)
	for _, seq := range []int{190, 191, 193, 194} {
		r := answerRequest(t, "tcm", seq)
		if got := v.send(token, "POST", r.Path, r.bytes()); got.status != http.StatusOK || got.refusal != "" {
			t.Fatalf("seq %d: %+v %s", seq, got, got.body)
		}
	}
	if chains := pendingChains(v, token); len(chains) != 0 {
		t.Fatalf("%d chains kept after the last page", len(chains))
	}
	if got := v.reg.Admitted(token); got["text_scroll"] != 4 {
		t.Fatalf("admitted %v", got)
	}
}

// P5: a first page restarts its S29 chain; the pending offset of the earlier
// run no longer continues it.
func TestSectionChainRestartForgetsEarlierOffsets(t *testing.T) {
	const offsetX, offsetY = "00000000-0000-0000-0000-0000000000a1", "00000000-0000-0000-0000-0000000000b2"
	first := sectionPages(t)
	withOffset := func(offset string) []byte {
		return mutate(t, first, func(b map[string]any) { b["offset"] = offset })
	}
	v := newEnv(t)
	v.qdrant.paginate = true
	token := v.register(TA, datasets(KB1), nil, false)
	v.qdrant.next = offsetX
	wantAdmitted(t, v, token, first, first.bytes(), shapeSectionPages)
	v.qdrant.next = offsetY
	wantAdmitted(t, v, token, first, first.bytes(), shapeSectionPages)
	wantRefused(t, v, token, first.Path, withOffset(offsetX), RefusalContinuation)
	if got := v.send(token, "POST", first.Path, withOffset(offsetY)); got.status != http.StatusOK || got.refusal != "" {
		t.Fatalf("continuation of the current run: %+v", got)
	}
}

// P8-P10: the section reads are scoped like the retrieval reads: the value
// doc_id is one of the delegation's documents when it names any, kb_id one of
// its datasets.
func TestSectionReadsAreScoped(t *testing.T) {
	pages, next := sectionPages(t), continuationPage(t)
	t.Run("P8 document in scope", func(t *testing.T) {
		v := newEnv(t)
		token := v.register(TA, datasets(KB1), []string{D1}, false)
		wantAdmitted(t, v, token, pages, pages.bytes(), shapeSectionPages)
		wantAdmitted(t, v, token, next, next.bytes(), shapeContinuation)
	})
	for name, r := range map[string]recordedRequest{"S29": pages, "S30": next} {
		t.Run("P9 document out of scope "+name, func(t *testing.T) {
			v := newEnv(t)
			token := v.register(TA, datasets(KB1), []string{D2}, false)
			wantRefused(t, v, token, r.Path, r.bytes(), RefusalDocScope)
		})
		t.Run("P10 foreign kb_id "+name, func(t *testing.T) {
			v := newEnv(t)
			token := v.register(TA, datasets(KB1), nil, false)
			wantRefused(t, v, token, r.Path, onFilter(t, r, func(f map[string]any) { setAny(f, "kb_id", KB2) }), RefusalKBScope)
		})
	}
}

// P11-P16, P20: malformed section filters are refused as filter, before any
// scope check (an unrestricted delegation, so a value doc_id meets only the
// string check).
func TestSectionFilterRefusals(t *testing.T) {
	pages, next := sectionPages(t), continuationPage(t)
	cases := map[string]struct {
		r      recordedRequest
		change func(f map[string]any)
	}{
		"P11 page as string":  {pages, func(f map[string]any) { setAny(f, "page_num_int", "3") }},
		"P11 fractional page": {pages, func(f map[string]any) { setAny(f, "page_num_int", json.Number("3.5")) }},
		"P11 negative page":   {pages, func(f map[string]any) { setAny(f, "page_num_int", json.Number("-1")) }},
		"P11 exponent page":   {pages, func(f map[string]any) { setAny(f, "page_num_int", json.Number("1e2")) }},
		"P12 empty page list": {pages, func(f map[string]any) { setAny(f, "page_num_int", []any{}...) }},
		"P13 without compile_kwd": {pages, func(f map[string]any) {
			dropMust(f, func(c map[string]any) bool { return clauseKey(c) != "is_empty:compile_kwd" })
		}},
		"P13 extra match key": {pages, func(f map[string]any) { setAny(f, "important_kwd", "x") }},
		"P14 page as list (an S29 body without its exclusions)": {next, func(f map[string]any) { setAny(f, "page_num_int", json.Number("86")) }},
		"P14 without page_num_int": {next, func(f map[string]any) {
			dropMust(f, func(c map[string]any) bool { return clauseKey(c) != "page_num_int" })
		}},
		"P14 page as string":  {next, func(f map[string]any) { setValue(f, "page_num_int", "86") }},
		"P14 fractional page": {next, func(f map[string]any) { setValue(f, "page_num_int", json.Number("86.5")) }},
		"P14 negative page":   {next, func(f map[string]any) { setValue(f, "page_num_int", json.Number("-1")) }},
		"P14 without the navigation": {next, func(f map[string]any) {
			dropMust(f, func(c map[string]any) bool { return clauseKey(c) != "is_empty:navigation_kind_kwd" })
		}},
		"P14 extra match key": {next, func(f map[string]any) { setAny(f, "important_kwd", "x") }},
		"P14 extra exclusion": {next, func(f map[string]any) {
			f["must"] = append(f["must"].([]any), map[string]any{"is_empty": map[string]any{"key": "compile_kwd"}})
		}},
		"P15 S29 empty doc_id":  {pages, func(f map[string]any) { setValue(f, "doc_id", "") }},
		"P15 S29 number doc_id": {pages, func(f map[string]any) { setValue(f, "doc_id", json.Number("3")) }},
		"P15 S29 object doc_id": {pages, func(f map[string]any) { setValue(f, "doc_id", map[string]any{}) }},
		"P15 S30 empty doc_id":  {next, func(f map[string]any) { setValue(f, "doc_id", "") }},
		"P15 S30 number doc_id": {next, func(f map[string]any) { setValue(f, "doc_id", json.Number("3")) }},
		"P15 S30 object doc_id": {next, func(f map[string]any) { setValue(f, "doc_id", map[string]any{}) }},
		"P16 doc_id as value and as any": {pages, func(f map[string]any) {
			f["must"] = append(f["must"].([]any), map[string]any{"key": "doc_id", "match": map[string]any{"any": []any{D1}}})
		}},
		"P20 extra value and foreign kb": {pages, func(f map[string]any) { setAny(f, "kb_id", KBX); setValue(f, "important_kwd", "x") }},
	}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			v := newEnv(t)
			token := v.register(TA, datasets(KB1), nil, false)
			wantRefused(t, v, token, c.r.Path, onFilter(t, c.r, c.change), RefusalFilter)
		})
	}
}

// P17-P19: a value clause stays refused on every earlier shape: the hybrid
// query (S2), the document scroll (S16, which a value doc_id dispatches to S30)
// and the relation scroll (S24).
func TestValueClausesStayRefusedOnEarlierShapes(t *testing.T) {
	t.Run("P17 S2 with a value doc_id", func(t *testing.T) {
		hybrid := recorded(t, "T7d", "/points/query", 0)
		v := newEnv(t)
		token := v.register(TA, datasets(KB1), []string{D1}, false)
		body := mutate(t, hybrid, func(b map[string]any) { bothFilters(b, func(f map[string]any) { setValue(f, "doc_id", D1) }) })
		wantRefused(t, v, token, hybrid.Path, body, RefusalFilter)
	})
	t.Run("P18 S16 with a value doc_id", func(t *testing.T) {
		scroll := recorded(t, "T7d", "/points/scroll", 0)
		v := newEnv(t)
		token := v.register(TA, datasets(KB1), []string{D1}, false)
		wantRefused(t, v, token, scroll.Path, onFilter(t, scroll, func(f map[string]any) { setValue(f, "doc_id", D1) }), RefusalFilter)
	})
	t.Run("P19 S24 with a value clause", func(t *testing.T) {
		var relation recordedRequest
		for _, r := range recordedCases(t)["VG"] {
			if strings.HasSuffix(r.Path, "/points/scroll") && bytes.Contains(r.bytes(), []byte("visual_graph_kwd")) {
				relation = r
				break
			}
		}
		v := newEnv(t)
		token := v.register(TA, datasets(KBV), nil, true)
		wantRefused(t, v, token, relation.Path, onFilter(t, relation, func(f map[string]any) { setValue(f, "doc_id", DV) }), RefusalFilter)
	})
}

// P21: a section read on a vision or a doc-meta collection is no section read.
func TestSectionReadsOnlyOnTextCollections(t *testing.T) {
	for name, r := range map[string]recordedRequest{"S29": sectionPages(t), "S30": continuationPage(t)} {
		for _, collection := range []string{"ragflow_" + TA + "_" + KB1 + "_vision", "ragflow_" + TA + "_vision", "ragflow_doc_meta_" + TA} {
			t.Run(name+" "+collection, func(t *testing.T) {
				v := newEnv(t)
				token := v.register(TA, datasets(KB1), nil, true)
				wantRefused(t, v, token, "/qdrant/collections/"+collection+"/points/scroll", r.bytes(), RefusalFilter)
			})
		}
	}
}

// P22, P23: every section page is checked: a point of another dataset, or of
// another document under a restriction, refuses the page.
func TestSectionPagesAreCheckedAfterTheRead(t *testing.T) {
	t.Run("P22 S29 foreign dataset", func(t *testing.T) {
		r := sectionPages(t)
		v := newEnv(t)
		token := v.register(TA, datasets(KB1), nil, false)
		v.qdrant.scrollPoints = []any{map[string]any{"id": "p", "payload": map[string]any{"kb_id": KBX, "doc_id": D1}}}
		wantRefused(t, v, token, r.Path, r.bytes(), RefusalScroll)
	})
	t.Run("P23 S30 another document, restricted", func(t *testing.T) {
		r := continuationPage(t)
		v := newEnv(t)
		token := v.register(TA, datasets(KB1), []string{D1}, false)
		v.qdrant.scrollPoints = []any{map[string]any{"id": "p", "payload": map[string]any{"kb_id": KB1, "doc_id": D2}}}
		wantRefused(t, v, token, r.Path, r.bytes(), RefusalScroll)
	})
}

// P24: a refused section page leaves no chain behind; the next first page is
// admitted and the ledger holds only the refusal.
func TestRefusedSectionPageLeavesNoState(t *testing.T) {
	r := sectionPages(t)
	v := newEnv(t)
	token := v.register(TA, datasets(KB1), nil, false)
	wantRefused(t, v, token, r.Path, onFilter(t, r, func(f map[string]any) { setAny(f, "kb_id", KB2) }), RefusalKBScope)
	if chains := pendingChains(v, token); len(chains) != 0 {
		t.Fatalf("%d chains after a refused page", len(chains))
	}
	wantAdmitted(t, v, token, r, r.bytes(), shapeSectionPages)
	if refused := v.reg.Refused(token); !reflect.DeepEqual(refused, []string{RefusalKBScope}) {
		t.Fatalf("ledger %v", refused)
	}
}
