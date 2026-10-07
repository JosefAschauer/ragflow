package forkindex

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"strings"
	"testing"
	"unicode/utf8"

	"ragflow/internal/engine/qdrant"
)

// tocCases is the fork-side oracle of the TOC chunk id and of the source row
// (vision_sidecar/harness/gen_toc_cases.py, run on the vendored fork).
type tocCases struct {
	IDs []struct {
		Name     string           `json:"name"`
		DocID    string           `json:"doc_id"`
		Wire     string           `json:"wire"`
		ID       string           `json:"id"`
		Entries  []map[string]any `json:"entries"`
		ChunkIDs []string         `json:"chunk_ids"`
	} `json:"ids"`
	Sorts []struct {
		Name string `json:"name"`
		Rows []struct {
			ID      string          `json:"id"`
			Page    json.RawMessage `json:"page_num_int"`
			Top     json.RawMessage `json:"top_int"`
			Marker  int             `json:"marker"`
			Content string          `json:"content_with_weight"`
		} `json:"rows"`
		Fork struct {
			Marker *int   `json:"marker"`
			Error  string `json:"error"`
		} `json:"fork"`
		GoRefuses bool `json:"go_refuses"`
	} `json:"sorts"`
}

func loadTOCCases(t *testing.T) tocCases {
	t.Helper()
	raw, err := os.ReadFile("../../../vision_sidecar/testdata/toc_cases.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases tocCases
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases.IDs) < 10 || len(cases.Sorts) < 20 {
		t.Fatalf("fixture too small: %d ids, %d sorts", len(cases.IDs), len(cases.Sorts))
	}
	return cases
}

// The TOC id is xxh64 of the UTF-8 bytes of content + doc_id with
// "surrogatepass": pinned against ids the vendored _build_toc computed, for
// non-ASCII, an astral character and lone surrogates, parsed from the JSON
// literal an HTTP client sends for the content.
func TestTOCChunkIDMatchesTheFork(t *testing.T) {
	for _, c := range loadTOCCases(t).IDs {
		t.Run(c.Name+"/"+c.DocID[:3], func(t *testing.T) {
			parsed, err := strictJSON([]byte(`{"content_with_weight":` + c.Wire + `}`))
			if err != nil {
				t.Fatal(err)
			}
			content := parsed.(map[string]any)["content_with_weight"].(string)
			if got := TOCChunkID(content, c.DocID); got != c.ID {
				t.Fatalf("id = %s, the fork computed %s (content %q)", got, c.ID, content)
			}
			if strings.Contains(c.Name, "lone") {
				// The default decoder would substitute U+FFFD and hash other bytes.
				if utf8.ValidString(content) {
					t.Fatal("a lone surrogate must stay a lone surrogate (invalid UTF-8) in the parsed string")
				}
				if TOCChunkID(strings.ToValidUTF8(content, "�"), c.DocID) == c.ID {
					t.Fatal("the U+FFFD substitute hashes like the fork's string: the case proves nothing")
				}
			}
		})
	}
}

func TestStrictJSONKeepsLoneSurrogatesAndNothingElseChanges(t *testing.T) {
	// "~u" stands for a backslash and u: the escape spelled in the JSON text.
	for wire, want := range map[string]string{
		`"a~ud800b"`:            "a\xed\xa0\x80b",
		`"~udfff"`:              "\xed\xbf\xbf",
		`"~ud83d~ude00"`:        "\U0001F600",
		`"~ud83d"`:              "\xed\xa0\xbd",
		`"~ud83dx"`:             "\xed\xa0\xbdx",
		`"~ude00~ud83d"`:        "\xed\xb8\x80\xed\xa0\xbd",
		`"\\ud800"`:             "\\ud800",
		`"\"~ud800\""`:          "\"\xed\xa0\x80\"",
		"\"\U0001F600\"":        "\U0001F600",
		`"plain \n ~u00e9 \/"`:  "plain \n \u00e9 /",
		`"~uD800~uDC00"`:        "\U00010000",
		`"~uFFFD"`:              "\uFFFD",
		`"x~ud800\\~ud800y"`:    "x\xed\xa0\x80\\\xed\xa0\x80y",
		"\"\xef\xbf\xbd\"":      "\uFFFD",
		`"~ud800~ud800~udc00"`:  "\xed\xa0\x80\U00010000",
		`"~ud800~u0041"`:        "\xed\xa0\x80A",
		`"tail\\"`:              `tail\`,
		`"\\\"~ud800\\\\"`:      "\\\"\xed\xa0\x80\\\\",
		`"\\\\\\\\~ud800"`:      "\\\\\\\\\xed\xa0\x80",
		`"\\\\\\\"~ud800 end"`:  "\\\\\\\"\xed\xa0\x80 end",
		`"~u00e9~ud800~u00e9"`:  "\u00e9\xed\xa0\x80\u00e9",
		`"~ud800~ud83d~ude00"`:  "\xed\xa0\x80\U0001F600",
		`"~udc00~udc00"`:        "\xed\xb0\x80\xed\xb0\x80",
		`"~ud800~udbff"`:        "\xed\xa0\x80\xed\xaf\xbf",
		`"a~ud800b~ud800c"`:     "a\xed\xa0\x80b\xed\xa0\x80c",
		`"~uD800"`:              "\xed\xa0\x80",
		`"A~u0000B"`:            "A\x00B",
		`"~ud800~uD83D~uDE00z"`: "\xed\xa0\x80\U0001F600z",
	} {
		wire = strings.ReplaceAll(wire, "~u", "\\u")
		want = strings.ReplaceAll(want, "~u", "\\u")
		parsed, err := strictJSON([]byte(`{"k":` + wire + `,` + wire + `:1}`))
		if err != nil {
			t.Errorf("%s: %v", wire, err)
			continue
		}
		object := parsed.(map[string]any)
		if got := object["k"]; got != want {
			t.Errorf("%s decoded as %q, want %q", wire, got, want)
		}
		if _, ok := object[want]; !ok {
			t.Errorf("%s as a key decoded differently from the value", wire)
		}
	}
}

// tocRow is one canonical row of the TOC fixtures.
func tocRow(id string, page, top string) Chunk {
	row := fmt.Sprintf(`{"id":%q`, id)
	if page != "" {
		row += `,"page_num_int":` + page
	}
	if top != "" {
		row += `,"top_int":` + top
	}
	chunk, err := ChunkFromRow(json.RawMessage(row + `}`))
	if err != nil {
		panic(err)
	}
	return chunk
}

// The source row is the one the fork's stable sort leaves last, for every key
// shape the fork's oracle ran; an unorderable key leaves none.
func TestTOCSourceRowFollowsTheForksSort(t *testing.T) {
	for _, c := range loadTOCCases(t).Sorts {
		t.Run(c.Name, func(t *testing.T) {
			chunks := make([]Chunk, 0, len(c.Rows))
			byID := map[string]int{}
			for _, row := range c.Rows {
				raw := fmt.Sprintf(`{"id":%q`, row.ID)
				if row.Page != nil {
					raw += `,"page_num_int":` + string(row.Page)
				}
				if row.Top != nil {
					raw += `,"top_int":` + string(row.Top)
				}
				chunk, err := ChunkFromRow(json.RawMessage(raw + `}`))
				if err != nil {
					t.Fatal(err)
				}
				chunks = append(chunks, chunk)
				byID[row.ID] = row.Marker
			}
			g, err := New(Attempt{Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
				Chunks: chunks, Chat: &ChatModel{Name: "m", Mode: "stub", InputLimit: 1 << 20}},
				"http://qdrant.invalid", http.DefaultClient, nil, nil, nil, nil)
			if err != nil {
				t.Fatal(err)
			}
			switch {
			case c.Fork.Marker == nil:
				if g.toc.sourceID != "" || g.toc.sourceErr == "" {
					t.Fatalf("the fork's sort fails (%s), Go chose %q", c.Fork.Error, g.toc.sourceID)
				}
			case c.GoRefuses:
				if g.toc.sourceID != "" {
					t.Fatalf("a key Go does not order must leave no source row, got %q", g.toc.sourceID)
				}
			default:
				if got, ok := byID[g.toc.sourceID]; !ok || got != *c.Fork.Marker {
					t.Fatalf("source row marker %d (%q, %s), the fork's docs[-1] is marker %d", got, g.toc.sourceID, g.toc.sourceErr, *c.Fork.Marker)
				}
			}
		})
	}
}

func TestChunkFromRowTOCSortKey(t *testing.T) {
	for raw, want := range map[string][3]string{
		`{"id":"c"}`: {"0", "0", ""},
		`{"id":"c","page_num_int":[3],"top_int":[7]}`:      {"3", "7", ""},
		`{"id":"c","page_num_int":[3,9],"top_int":5}`:      {"3", "5", ""},
		`{"id":"c","page_num_int":[2.5],"top_int":[0.5]}`:  {"5/2", "1/2", ""},
		`{"id":"c","page_num_int":[true],"top_int":false}`: {"1", "0", ""},
		`{"id":"c","page_num_int":[]}`:                     {"", "", tocKeyEmptyList},
		`{"id":"c","top_int":[]}`:                          {"", "", tocKeyEmptyList},
		`{"id":"c","page_num_int":null}`:                   {"", "", tocKeyUnsupported},
		`{"id":"c","page_num_int":["1"]}`:                  {"", "", tocKeyUnsupported},
		`{"id":"c","top_int":{"a":1}}`:                     {"", "", tocKeyUnsupported},
		`{"id":"c","top_int":[[1]]}`:                       {"", "", tocKeyUnsupported},
	} {
		chunk, err := ChunkFromRow(json.RawMessage(raw))
		if err != nil || [3]string{chunk.TOCPage, chunk.TOCTop, chunk.TOCKeyBad} != want {
			t.Errorf("%s: key %q %q bad %q (%v), want %v", raw, chunk.TOCPage, chunk.TOCTop, chunk.TOCKeyBad, err, want)
		}
	}
}

// --- gateway admission ---

const (
	tocSource = "c2" // page 3, top 72: the last row after the fork's sort, not the last canonical row
	tocDoc    = "doc1"
)

func tocAttempt() Attempt {
	return Attempt{Collection: testCollection, KBID: "kb1", DocID: tocDoc, TaskID: "task1", DocEnabled: true,
		Chunks: []Chunk{tocRow("c1", "[1]", "[10]"), tocRow(tocSource, "[3]", "[72]"), tocRow("c3", "[2]", "[5]")},
		Chat:   &ChatModel{Name: "chat-model", Mode: "stub", InputLimit: 1 << 20}}
}

// textPoint is the upsert point the fork's _make_point makes for a text chunk.
func textPoint(id string, mutate func(map[string]any)) map[string]any {
	storage, _ := storageString(id)
	point := map[string]any{"id": storage, "vector": map[string]any{
		"dense":        []any{0.25, 0.5, 0.125},
		"sparse":       map[string]any{"indices": []any{1, 5}, "values": []any{0.5, 0.25}},
		"text_lexical": map[string]any{"indices": []any{7, 9}, "values": []any{1.5, 2.5}},
	}, "payload": map[string]any{"id": id, "kb_id": "kb1", "doc_id": tocDoc, "available_int": 1,
		"content_with_weight": "Closing words", "page_num_int": []any{3}, "top_int": []any{72}, "position_int": []any{[]any{3, 10, 20, 70, 80}},
		"docnm_kwd": "doc.pdf", "img_id": "kb1-" + id, "title_tks": "doc", "text_lexical_generation_kwd": "gen-v2", "create_timestamp_flt": 1.7e9}}
	if mutate != nil {
		mutate(point)
	}
	return point
}

func storageString(id string) (string, error) {
	s, err := qdrant.StorageID(id)
	return fmt.Sprint(s), err
}

// tocContent is the content the fork writes for entries naming canonical ids.
func tocContent(ids ...string) string {
	entries := []any{map[string]any{"level": "1", "title": "Introduction", "ids": stringsToAny(ids)},
		map[string]any{"level": "2", "title": "Closing"}}
	raw, _ := json.Marshal(entries)
	return string(raw)
}

func stringsToAny(values []string) []any {
	out := make([]any, len(values))
	for i, v := range values {
		out[i] = v
	}
	return out
}

// tocPointFor builds the fork's TOC point: the source point deep-copied with
// the five overrides.
func tocPointFor(t *testing.T, source map[string]any, content string, mutate func(map[string]any)) map[string]any {
	t.Helper()
	raw, err := json.Marshal(source)
	if err != nil {
		t.Fatal(err)
	}
	var point map[string]any
	if err := json.Unmarshal(raw, &point); err != nil {
		t.Fatal(err)
	}
	id := TOCChunkID(content, tocDoc)
	storage, _ := storageString(id)
	point["id"] = storage
	payload := point["payload"].(map[string]any)
	payload["id"], payload["toc_kwd"], payload["content_with_weight"] = id, "toc", content
	payload["available_int"], payload["page_num_int"] = 0, []any{100000000}
	if mutate != nil {
		mutate(point)
	}
	return point
}

const textPoints = "/qdrant/collections/" + testCollection + "/points?wait=true"

func (h *visionHarness) upsertText(t *testing.T, points ...map[string]any) int {
	t.Helper()
	code, _ := h.request(t, http.MethodPut, textPoints, upsertBody(t, points...))
	return code
}

// tocHarness has the three rows admitted: the TOC may follow.
func tocHarness(t *testing.T) *visionHarness {
	t.Helper()
	h := newVisionHarness(t, tocAttempt())
	for _, id := range []string{"c1", tocSource, "c3"} {
		if code := h.upsertText(t, textPoint(id, nil)); code != 200 {
			t.Fatalf("row %s = %d", id, code)
		}
	}
	return h
}

func TestTOCPointIsAdmittedOnceAndReUpsertsAreIdentical(t *testing.T) {
	h := tocHarness(t)
	source := textPoint(tocSource, nil)
	content := tocContent("c1", tocSource)
	toc := tocPointFor(t, source, content, nil)
	if code := h.upsertText(t, toc); code != 200 {
		t.Fatalf("TOC upsert = %d, refusal %v", code, h.gateway.Refusal())
	}
	id := TOCChunkID(content, tocDoc)
	if got := h.gateway.AdmittedTOCID(); got != id {
		t.Fatalf("admitted id = %q, want %q", got, id)
	}
	// The fork's insert retries an upsert with the same points: admitted again, still one TOC id.
	if code := h.upsertText(t, toc); code != 200 {
		t.Fatalf("byte-identical re-upsert = %d, refusal %v", code, h.gateway.Refusal())
	}
	if h.gateway.AdmittedTOCID() != id {
		t.Fatal("the re-upsert changed the admitted id")
	}
	// The TOC point is journalled like any admitted write, so a failed attempt deletes it.
	if journal := h.gateway.Upserted(); !contains(journal, pointKey(toc["id"])) {
		t.Fatalf("journal %v lacks the TOC point", journal)
	}
	// A different TOC id is a second TOC chunk.
	other := tocPointFor(t, source, tocContent(tocSource), nil)
	if code := h.upsertText(t, other); code/100 == 2 {
		t.Fatal("a second distinct TOC id was admitted")
	}
	if refusal := h.gateway.Refusal(); refusal == nil || !strings.Contains(refusal.Error(), "second TOC chunk") {
		t.Fatalf("refusal = %v, want the second-TOC reason", refusal)
	}
	if h.gateway.AdmittedTOCID() != id {
		t.Fatal("a refused second TOC replaced the admitted id")
	}
	// The same id with another (otherwise admissible) payload is not a byte-identical re-upsert.
	h = tocHarness(t)
	if code := h.upsertText(t, toc); code != 200 {
		t.Fatal(code)
	}
	changed := tocPointFor(t, source, content, func(p map[string]any) { payloadOf(p)[provenanceKey] = provenance("ocr") })
	if code := h.upsertText(t, changed); code/100 == 2 {
		t.Fatal("a re-upsert of the TOC id with another payload was admitted")
	}
	if refusal := h.gateway.Refusal(); refusal == nil || !strings.Contains(refusal.Error(), "re-upsert that differs") {
		t.Fatalf("refusal = %v, want the differing re-upsert reason", refusal)
	}
}

func TestTOCPointRefusals(t *testing.T) {
	source := textPoint(tocSource, nil)
	content := tocContent("c1", tocSource)
	wrongPage := func(pages ...any) func(map[string]any) {
		return func(p map[string]any) { payloadOf(p)["page_num_int"] = pages }
	}
	reid := func(id string) func(map[string]any) {
		return func(p map[string]any) {
			s, _ := storageString(id)
			p["id"] = s
			payloadOf(p)["id"] = id
		}
	}
	cases := map[string]struct {
		mutate func(map[string]any)
		reason string
	}{
		"forged id":                   {reid("0123456789abcdef"), "xxh64"},
		"point id is not the payload": {func(p map[string]any) { s, _ := storageString("0123456789abcdef"); p["id"] = s }, "point id"},
		"payload id missing":          {func(p map[string]any) { delete(payloadOf(p), "id") }, "payload has no id"},
		"toc_kwd other":               {func(p map[string]any) { payloadOf(p)["toc_kwd"] = "TOC" }, "toc_kwd"},
		"toc_kwd missing":             {func(p map[string]any) { delete(payloadOf(p), "toc_kwd") }, "toc_kwd"},
		"available 1":                 {func(p map[string]any) { payloadOf(p)["available_int"] = 1 }, "available_int"},
		"available missing":           {func(p map[string]any) { delete(payloadOf(p), "available_int") }, "available_int"},
		"available string":            {func(p map[string]any) { payloadOf(p)["available_int"] = "0" }, "available_int"},
		"page [1]":                    {wrongPage(1), "page_num_int"},
		"page two entries":            {wrongPage(100000000, 1), "page_num_int"},
		"page a string":               {wrongPage("100000000"), "page_num_int"},
		"page not a list":             {func(p map[string]any) { payloadOf(p)["page_num_int"] = 100000000 }, "page_num_int"},
		"foreign dataset":             {func(p map[string]any) { payloadOf(p)["kb_id"] = "kb2" }, "dataset or document"},
		"foreign document":            {func(p map[string]any) { payloadOf(p)["doc_id"] = "doc2" }, "dataset or document"},
		"differing field":             {func(p map[string]any) { payloadOf(p)["top_int"] = []any{73} }, "differs from its source"},
		"differing image":             {func(p map[string]any) { payloadOf(p)["img_id"] = "kb1-other" }, "differs from its source"},
		"extra field":                 {func(p map[string]any) { payloadOf(p)["extra_kwd"] = "x" }, "differs from its source"},
		"missing field":               {func(p map[string]any) { delete(payloadOf(p), "docnm_kwd") }, "differs from its source"},
		"differing dense vector":      {func(p map[string]any) { p["vector"].(map[string]any)["dense"] = []any{0.25, 0.5, 0.0} }, "differs from its source"},
		"differing sparse vector": {func(p map[string]any) {
			p["vector"].(map[string]any)["sparse"] = map[string]any{"indices": []any{1}, "values": []any{0.5}}
		}, "differs from its source"},
		"differing text_lexical vector": {func(p map[string]any) { delete(p["vector"].(map[string]any), "text_lexical") }, "differs from its source"},
		"extra vector":                  {func(p map[string]any) { p["vector"].(map[string]any)["late"] = []any{1.0} }, "differs from its source"},
		"another row's payload": {func(p map[string]any) {
			for k, v := range textPoint("c1", nil)["payload"].(map[string]any) {
				if k != "id" && k != "content_with_weight" && k != "available_int" && k != "page_num_int" && k != "toc_kwd" {
					payloadOf(p)[k] = v
				}
			}
			p["vector"] = textPoint("c1", func(q map[string]any) { q["vector"].(map[string]any)["dense"] = []any{9.0, 9.0, 9.0} })["vector"]
		}, "differs from its source"},
		"provenance malformed kind": {func(p map[string]any) { payloadOf(p)[provenanceKey] = provenance("other") }, "shape"},
		"provenance extra key":      {func(p map[string]any) { s := provenance("ocr"); s["x"] = 1; payloadOf(p)[provenanceKey] = s }, "shape"},
		"provenance negative count": {func(p map[string]any) {
			s := provenance("ocr")
			s["visible_glyphs"] = -1
			payloadOf(p)[provenanceKey] = s
		}, "shape"},
		"provenance version 2": {func(p map[string]any) { s := provenance("ocr"); s["version"] = 2; payloadOf(p)[provenanceKey] = s }, "shape"},
		"provenance unresolved text": {func(p map[string]any) {
			s := provenance("ocr")
			s["unresolved"] = "no"
			payloadOf(p)[provenanceKey] = s
		}, "shape"},
		"provenance not an object": {func(p map[string]any) { payloadOf(p)[provenanceKey] = "native" }, "shape"},
		"provenance missing key":   {func(p map[string]any) { s := provenance("ocr"); delete(s, "version"); payloadOf(p)[provenanceKey] = s }, "shape"},
		"provenance counts a float": {func(p map[string]any) {
			s := provenance("ocr")
			s["source_images"] = 1.5
			payloadOf(p)[provenanceKey] = s
		}, "shape"},
		"provenance version a string": {func(p map[string]any) { s := provenance("ocr"); s["version"] = "1"; payloadOf(p)[provenanceKey] = s }, "shape"},
		"provenance null":             {func(p map[string]any) { payloadOf(p)[provenanceKey] = nil }, "shape"},
		"content not json":            {contentOf("not json"), "content"},
		"content not a list":          {contentOf(`{"level":"1","title":"t"}`), "content"},
		"content empty list":          {contentOf(`[]`), "content"},
		"entry not an object":         {contentOf(`["t"]`), "entry"},
		"entry extra key":             {contentOf(`[{"level":"1","title":"t","chunk_id":"0"}]`), "entry"},
		"entry without level":         {contentOf(`[{"title":"t"}]`), "level"},
		"entry without title":         {contentOf(`[{"level":"1"}]`), "title"},
		"ids outside the attempt":     {contentOf(`[{"level":"1","title":"t","ids":["c1","zz"]}]`), "outside this attempt"},
		"ids the source's neighbours": {contentOf(`[{"level":"1","title":"t","ids":["other-doc-chunk"]}]`), "outside this attempt"},
		"ids empty":                   {contentOf(`[{"level":"1","title":"t","ids":[]}]`), "ids"},
		"ids not strings":             {contentOf(`[{"level":"1","title":"t","ids":[1]}]`), "ids"},
		"ids not a list":              {contentOf(`[{"level":"1","title":"t","ids":"c1"}]`), "ids"},
		"duplicate key in content":    {contentOf(`[{"level":"1","level":"2","title":"t"}]`), "content"},
	}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			h := tocHarness(t)
			point := tocPointFor(t, source, content, c.mutate)
			if code := h.upsertText(t, point); code/100 == 2 {
				t.Fatalf("admitted a TOC point that %s", name)
			}
			refusal := h.gateway.Refusal()
			if refusal == nil || !strings.Contains(refusal.Error(), c.reason) {
				t.Fatalf("refusal = %v, want a reason containing %q", refusal, c.reason)
			}
			if h.gateway.AdmittedTOCID() != "" {
				t.Fatal("a refused point became the admitted TOC")
			}
			if journal := h.gateway.Upserted(); len(journal) != 3 {
				t.Fatalf("a refused TOC point was journalled: %v", journal)
			}
		})
	}
}

// contentOf rewrites the TOC's content and re-derives its id, so only the content check can refuse it.
func contentOf(content string) func(map[string]any) {
	return func(p map[string]any) {
		payload := payloadOf(p)
		id := TOCChunkID(content, tocDoc)
		payload["content_with_weight"], payload["id"] = content, id
		storage, _ := storageString(id)
		p["id"] = storage
	}
}

func provenance(kind string) map[string]any {
	return map[string]any{"kind": kind, "visible_glyphs": 0, "invisible_glyphs": 3, "source_images": 1, "unresolved": false, "version": 1}
}

func TestTOCPointNeedsItsSourceRowAdmittedFirst(t *testing.T) {
	h := newVisionHarness(t, tocAttempt())
	source := textPoint(tocSource, nil)
	toc := tocPointFor(t, source, tocContent(tocSource), nil)
	if code := h.upsertText(t, toc); code/100 == 2 {
		t.Fatal("a TOC point before its source row was admitted")
	}
	// Another row admitted is not the source row.
	h = newVisionHarness(t, tocAttempt())
	if code := h.upsertText(t, textPoint("c1", nil)); code != 200 {
		t.Fatal(code)
	}
	if code := h.upsertText(t, toc); code/100 == 2 {
		t.Fatal("a TOC point copied from a row the fork's sort does not leave last was admitted")
	}
}

func TestTOCPointIsRefusedWithoutAChatModel(t *testing.T) {
	attempt := tocAttempt()
	attempt.Chat = nil
	h := newVisionHarness(t, attempt)
	for _, id := range []string{"c1", tocSource, "c3"} {
		h.upsertText(t, textPoint(id, nil))
	}
	toc := tocPointFor(t, textPoint(tocSource, nil), tocContent(tocSource), nil)
	if code := h.upsertText(t, toc); code/100 == 2 {
		t.Fatal("a TOC point in an attempt that builds no TOC was admitted")
	}
	if refusal := h.gateway.Refusal(); refusal == nil || !strings.Contains(refusal.Error(), "outside this attempt") {
		t.Fatalf("refusal = %v", refusal)
	}
}

// An empty page_num_int makes the fork's sort raise IndexError: the task fails
// and no TOC point exists, so none is admitted.
func TestTOCPointIsRefusedWhereTheForksSortFails(t *testing.T) {
	for name, attempt := range map[string]func(*Attempt){
		"empty page list": func(a *Attempt) { a.Chunks[0] = tocRow("c1", "[]", "[10]") },
		"empty top list":  func(a *Attempt) { a.Chunks[2] = tocRow("c3", "[2]", "[]") },
		"null page":       func(a *Attempt) { a.Chunks[0] = tocRow("c1", "null", "[10]") },
	} {
		t.Run(name, func(t *testing.T) {
			a := tocAttempt()
			attempt(&a)
			h := newVisionHarness(t, a)
			for _, id := range []string{"c1", tocSource, "c3"} {
				if code := h.upsertText(t, textPoint(id, nil)); code != 200 {
					t.Fatal(code)
				}
			}
			toc := tocPointFor(t, textPoint(tocSource, nil), tocContent(tocSource), nil)
			if code := h.upsertText(t, toc); code/100 == 2 {
				t.Fatal("a TOC point was admitted where the fork's sort fails")
			}
			if refusal := h.gateway.Refusal(); refusal == nil || !strings.Contains(refusal.Error(), "leaves no source row") {
				t.Fatalf("refusal = %v", refusal)
			}
		})
	}
}

// A row id repeated with another payload (equal content, different position)
// leaves two admitted copies; the fork's copy is either.
func TestTOCPointMatchesAnyAdmittedCopyOfTheSourceID(t *testing.T) {
	h := tocHarness(t)
	other := textPoint(tocSource, func(p map[string]any) { payloadOf(p)["top_int"] = []any{99} })
	if code := h.upsertText(t, other); code != 200 {
		t.Fatal(code)
	}
	for name, source := range map[string]map[string]any{"first copy": textPoint(tocSource, nil), "second copy": other} {
		toc := tocPointFor(t, source, tocContent(tocSource), nil)
		if code := h.upsertText(t, toc); code != 200 {
			t.Errorf("%s: TOC refused: %v", name, h.gateway.Refusal())
		}
		h.gateway.toc.admittedID, h.gateway.toc.admitted = "", nil
	}
	// A copy that was never admitted does not match.
	stranger := textPoint(tocSource, func(p map[string]any) { payloadOf(p)["top_int"] = []any{5} })
	if code := h.upsertText(t, tocPointFor(t, stranger, tocContent(tocSource), nil)); code/100 == 2 {
		t.Fatal("a TOC point copied from a payload never upserted was admitted")
	}
}

func TestTOCSourceCopiesAreDeduplicatedAndBounded(t *testing.T) {
	h := tocHarness(t)
	for i := 0; i < 3; i++ {
		h.upsertText(t, textPoint(tocSource, nil)) // the fork's retry
	}
	if n := len(h.gateway.toc.copies); n != 1 {
		t.Fatalf("%d copies kept for a retried upsert, want 1", n)
	}
	for i := 0; i < maxTOCSourceCopies+5; i++ {
		h.upsertText(t, textPoint(tocSource, func(p map[string]any) { payloadOf(p)["top_int"] = []any{1000 + i} }))
	}
	if n := len(h.gateway.toc.copies); n != maxTOCSourceCopies {
		t.Fatalf("%d copies kept, want the bound %d", n, maxTOCSourceCopies)
	}
	// Only the source id is kept: the other rows' points are not.
	h = tocHarness(t)
	if n := len(h.gateway.toc.copies); n != 1 {
		t.Fatalf("%d copies after three rows, want only the source row's", n)
	}
}

// The vision step may have stamped the source chunk before the TOC thread copied it.
func TestTOCProvenanceMayBePresentOrAbsentButNeverOffShape(t *testing.T) {
	h := tocHarness(t)
	source := textPoint(tocSource, nil)
	absent := tocPointFor(t, source, tocContent(tocSource), nil)
	if code := h.upsertText(t, absent); code != 200 {
		t.Fatalf("absent provenance: %v", h.gateway.Refusal())
	}
	for _, kind := range []string{"native", "mixed", "ocr", "unknown"} {
		h := tocHarness(t)
		present := tocPointFor(t, source, tocContent(tocSource), func(p map[string]any) { payloadOf(p)[provenanceKey] = provenance(kind) })
		if code := h.upsertText(t, present); code != 200 {
			t.Errorf("%s provenance without a region unit: %v", kind, h.gateway.Refusal())
		}
	}
}

// With an ordinary region unit for the source chunk in the attempt, a stamp on
// the TOC point equals that unit's; an absent stamp stays admitted.
func TestTOCProvenanceEqualsTheSourceChunksRegionUnit(t *testing.T) {
	_, _, region1, _ := unitHashes("doc1")
	build := func(t *testing.T) (*visionHarness, map[string]any) {
		attempt := visionAttempt("none")
		attempt.Chunks = []Chunk{
			{ID: "c1", ImgID: "kb1-canon1", DisplayImgID: "kb1-disp1", RegionPage: 1, TOCPage: "9", TOCTop: "9"},
			{ID: "c2", SourceBlocks: json.RawMessage(`[{"id":"b1","text":"t","positions":[[2,0,1,0,1],[7,0,1,0,1]]}]`), TOCPage: "1", TOCTop: "1"},
		}
		attempt.Chat = &ChatModel{Name: "chat-model", Mode: "stub", InputLimit: 1 << 20}
		h := newVisionHarness(t, attempt)
		source := textPoint("c1", nil)
		for _, id := range []string{"c1", "c2"} {
			if code := h.upsertText(t, textPoint(id, nil)); code != 200 {
				t.Fatalf("row %s = %d %v", id, code, h.gateway.Refusal())
			}
		}
		return h, source
	}
	region := func(stamp map[string]any) map[string]any {
		return visionPoint(region1, func(p map[string]any) {
			payloadOf(p)[provenanceKey] = stamp
			payloadOf(p)["position_int"] = []any{[]any{3, 10, 20, 70, 80}} // the source row's positions
		})
	}
	vision := func(h *visionHarness, p map[string]any) int {
		code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, p))
		return code
	}
	content := tocContent("c1")
	toc := func(source map[string]any, stamp any) map[string]any {
		return tocPointFor(t, source, content, func(p map[string]any) {
			if stamp != nil {
				payloadOf(p)[provenanceKey] = stamp
			}
		})
	}

	h, source := build(t)
	if code := vision(h, region(provenance("ocr"))); code != 200 {
		t.Fatalf("region unit: %v", h.gateway.Refusal())
	}
	if code := h.upsertText(t, toc(source, provenance("ocr"))); code != 200 {
		t.Fatalf("equal stamp refused: %v", h.gateway.Refusal())
	}

	h, source = build(t)
	vision(h, region(provenance("ocr")))
	if code := h.upsertText(t, toc(source, provenance("native"))); code/100 == 2 {
		t.Fatal("a stamp that differs from the region unit's was admitted")
	}
	if r := h.gateway.Refusal(); r == nil || !strings.Contains(r.Error(), "region unit") {
		t.Fatalf("refusal = %v", r)
	}

	h, source = build(t)
	other := provenance("ocr")
	other["source_images"] = 2
	vision(h, region(provenance("ocr")))
	if code := h.upsertText(t, toc(source, other)); code/100 == 2 {
		t.Fatal("a stamp with other counts was admitted")
	}

	// The TOC thread finished before the vision step stamped: no stamp, still admitted.
	h, source = build(t)
	vision(h, region(provenance("ocr")))
	if code := h.upsertText(t, toc(source, nil)); code != 200 {
		t.Fatalf("an absent stamp with a region unit refused: %v", h.gateway.Refusal())
	}

	// A region unit with other positions does not bind the source row's stamp; one with the same
	// positions does, whichever chunk it belongs to (a stamp is a function of the positions).
	for name, c := range map[string]struct {
		positions []any
		admitted  bool
	}{"other positions": {[]any{[]any{2, 1, 2, 3, 4}}, true}, "same positions": {[]any{[]any{3, 10, 20, 70, 80}}, false},
		"same positions, spelled as floats and extra values": {[]any{[]any{3.0, 10.0, 20.0, 70.0, 80.0, 99}}, false},
		"same positions among dropped entries":               {[]any{"junk", []any{1, 2}, []any{3, 10, 20, 70, 80}}, false},
		"no positions":                                       {[]any{}, true}} {
		t.Run(name, func(t *testing.T) {
			attempt := visionAttempt("none")
			attempt.Chunks = []Chunk{
				{ID: "c1", ImgID: "kb1-canon1", DisplayImgID: "kb1-disp1", RegionPage: 1, TOCPage: "9", TOCTop: "9"},
				{ID: "c4", ImgID: "kb1-canon4", RegionPage: 2, TOCPage: "1", TOCTop: "1"},
			}
			attempt.Chat = &ChatModel{Name: "chat-model", Mode: "stub", InputLimit: 1 << 20}
			attempt.Objects = [][2]string{{"kb1", "canon1"}, {"kb1", "canon4"}}
			attempt.ObjectKeys = attempt.Objects
			h := newVisionHarness(t, attempt)
			for _, id := range []string{"c1", "c4"} {
				if code := h.upsertText(t, textPoint(id, nil)); code != 200 {
					t.Fatalf("row %s = %d %v", id, code, h.gateway.Refusal())
				}
			}
			other := visionUnitHash("vision::doc1::region::c4")
			unit := visionPoint(other, func(p map[string]any) {
				payload := payloadOf(p)
				payload["page_num_int"] = []any{2}
				payload[visionScopeField] = "region"
				payload[visionSourceField] = []any{"c4"}
				payload[visionRegionField] = "c4"
				payload["img_id"] = "kb1-canon4"
				payload["position_int"] = c.positions
				payload[provenanceKey] = provenance("mixed")
			})
			if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, unit)); code != 200 {
				t.Fatalf("region unit of c4: %v", h.gateway.Refusal())
			}
			toc := tocPointFor(t, textPoint("c1", nil), tocContent("c1"), func(p map[string]any) { payloadOf(p)[provenanceKey] = provenance("ocr") })
			if code := h.upsertText(t, toc); (code == 200) != c.admitted {
				t.Fatalf("%s: code %d, refusal %v; admitted should be %v", name, code, h.gateway.Refusal(), c.admitted)
			}
		})
	}

	// A row without positions has no region unit of its own and is bound by none: units without
	// positions are not recorded, and empty positions never match.
	{
		attempt := visionAttempt("none")
		attempt.Chunks = []Chunk{
			{ID: "c1", ImgID: "kb1-canon1", DisplayImgID: "kb1-disp1", RegionPage: 1, TOCPage: "9", TOCTop: "9"},
			{ID: "c2", SourceBlocks: json.RawMessage(`[{"id":"b1","text":"t","positions":[[2,0,1,0,1],[7,0,1,0,1]]}]`), TOCPage: "1", TOCTop: "1"},
		}
		attempt.Chat = &ChatModel{Name: "chat-model", Mode: "stub", InputLimit: 1 << 20}
		h := newVisionHarness(t, attempt)
		bare := func(id string) map[string]any {
			return textPoint(id, func(p map[string]any) { delete(payloadOf(p), "position_int") })
		}
		for _, id := range []string{"c1", "c2"} {
			if code := h.upsertText(t, bare(id)); code != 200 {
				t.Fatalf("row %s = %d %v", id, code, h.gateway.Refusal())
			}
		}
		unit := visionPoint(region1, func(p map[string]any) {
			payloadOf(p)[provenanceKey] = provenance("mixed")
			payloadOf(p)["position_int"] = []any{}
		})
		if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, unit)); code != 200 {
			t.Fatalf("region unit without positions: %v", h.gateway.Refusal())
		}
		toc := tocPointFor(t, bare("c1"), content, func(p map[string]any) { payloadOf(p)[provenanceKey] = provenance("ocr") })
		if code := h.upsertText(t, toc); code != 200 {
			t.Fatalf("a row without positions bound by a unit without positions: %v", h.gateway.Refusal())
		}
	}

	// A page unit is not an ordinary region unit: it does not bind the source chunk's stamp.
	h, source = build(t)
	page1, _, _, _ := unitHashes("doc1")
	h.putImage(t, page1)
	if code := vision(h, visionPoint(page1, func(p map[string]any) { payloadOf(p)[provenanceKey] = provenance("unknown") })); code != 200 {
		t.Fatalf("page unit: %v", h.gateway.Refusal())
	}
	if code := h.upsertText(t, toc(source, provenance("native"))); code != 200 {
		t.Fatalf("a stamp with only a page unit refused: %v", h.gateway.Refusal())
	}
}

// A title with a lone surrogate reaches the gateway as the escape the HTTP
// client sends: the id the fork computed over its surrogatepass bytes is the
// one admitted, and the U+FFFD reading of the same bytes is not.
func TestTOCPointWithALoneSurrogateTitle(t *testing.T) {
	found := false
	for _, c := range loadTOCCases(t).IDs {
		if c.Name != "lone surrogate" || c.DocID != "doc" {
			continue
		}
		found = true
		attempt := tocAttempt()
		attempt.DocID = "doc"
		for i := range attempt.Chunks {
			attempt.Chunks[i].ID = c.ChunkIDs[i]
		}
		rowPoint := func(id string) map[string]any {
			return textPoint(id, func(p map[string]any) { payloadOf(p)["doc_id"] = "doc" })
		}
		build := func() *visionHarness {
			h := newVisionHarness(t, attempt)
			for _, id := range c.ChunkIDs {
				if code := h.upsertText(t, rowPoint(id)); code != 200 {
					t.Fatalf("row %s = %d %v", id, code, h.gateway.Refusal())
				}
			}
			return h
		}
		// c.ChunkIDs[1] is the row with page 3, top 72 (the fork's docs[-1]).
		storage, _ := storageString(c.ID)
		toc := tocPointFor(t, rowPoint(c.ChunkIDs[1]), "@@CONTENT@@", func(p map[string]any) {
			p["id"] = storage
			payloadOf(p)["id"] = c.ID
			payloadOf(p)["doc_id"] = "doc"
		})
		// Splice the fork's content literal (a \ud800 escape) into the body unchanged.
		body := strings.Replace(string(upsertBody(t, toc)), `"@@CONTENT@@"`, c.Wire, 1)
		if !strings.Contains(body, `\ud800`) {
			t.Fatal("the body does not carry the lone surrogate escape")
		}
		h := build()
		if code, _ := h.request(t, http.MethodPut, textPoints, []byte(body)); code != 200 {
			t.Fatalf("lone surrogate TOC refused: %v", h.gateway.Refusal())
		}
		if h.gateway.AdmittedTOCID() != c.ID {
			t.Fatalf("admitted %q, the fork's id is %s", h.gateway.AdmittedTOCID(), c.ID)
		}
		// The same body with the surrogate replaced by U+FFFD hashes differently and is refused.
		h = build()
		replaced := strings.Replace(body, `\ud800`, "\uFFFD", 1)
		if code, _ := h.request(t, http.MethodPut, textPoints, []byte(replaced)); code/100 == 2 {
			t.Fatal("the U+FFFD reading of the title was admitted under the fork's id")
		}
	}
	if !found {
		t.Fatal("the fixture has no lone surrogate case")
	}
}

// forkUpserts are the upsert bodies the vendored fork's own point construction and
// qdrant client send for a TOC range, recorded on the real index step with a
// stand-in chat peer (vision_sidecar/testdata/fork_toc_upserts.json, regenerated
// and compared by test_canonical_index_toc.py): two text bulks, then the TOC chunk.
// "stamped" is the run where the vision step stamped the chunks before the TOC
// thread copied the last one, "unstamped" the run where it had not.
type forkUpserts map[string][]struct {
	Path string `json:"path"`
	Body string `json:"body"`
}

func loadForkUpserts(t *testing.T) forkUpserts {
	t.Helper()
	raw, err := os.ReadFile("../../../vision_sidecar/testdata/fork_toc_upserts.json")
	if err != nil {
		t.Fatal(err)
	}
	var out forkUpserts
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

// forkAttempt is the attempt of the recorded run: the golden TOC request's rows.
func forkAttempt(t *testing.T) Attempt {
	t.Helper()
	raw, err := os.ReadFile("../../../vision_sidecar/testdata/go_toc_index_request.json")
	if err != nil {
		t.Fatal(err)
	}
	var request struct {
		Scope struct {
			TenantID string `json:"tenant_id"`
			KBID     string `json:"kb_id"`
			DocID    string `json:"doc_id"`
		} `json:"scope"`
		Task   struct{ ID string }
		Chunks []json.RawMessage `json:"chunks"`
	}
	if err := json.Unmarshal(raw, &request); err != nil {
		t.Fatal(err)
	}
	chunks := make([]Chunk, 0, len(request.Chunks))
	for _, row := range request.Chunks {
		chunk, err := ChunkFromRow(row)
		if err != nil {
			t.Fatal(err)
		}
		chunks = append(chunks, chunk)
	}
	return Attempt{Collection: "ragflow_" + request.Scope.TenantID, KBID: request.Scope.KBID, DocID: request.Scope.DocID, TaskID: "task1",
		DocEnabled: true, Chunks: chunks, Chat: &ChatModel{Name: "chat-model", Mode: "stub", InputLimit: 1 << 20}}
}

const forkTOCID = "a9aed32582c7b506"

func (h *visionHarness) replay(t *testing.T, bodies []string) []int {
	t.Helper()
	var codes []int
	for _, body := range bodies {
		code, _ := h.request(t, http.MethodPut, "/qdrant/collections/"+h.gateway.attempt.Collection+"/points?wait=true", []byte(body))
		codes = append(codes, code)
	}
	return codes
}

func forkBodies(t *testing.T, run string) []string {
	t.Helper()
	var bodies []string
	for _, request := range loadForkUpserts(t)[run] {
		bodies = append(bodies, request.Body)
	}
	if len(bodies) != 3 {
		t.Fatalf("%s: %d recorded upserts, want two text bulks and the TOC chunk", run, len(bodies))
	}
	return bodies
}

// The gateway admits what the fork really sends: the text rows and the TOC copy
// of the sorted-last row, with the vision stamp present or absent.
func TestGatewayAdmitsTheForksOwnTOCUpserts(t *testing.T) {
	for _, run := range []string{"happy", "unstamped", "stamped"} {
		t.Run(run, func(t *testing.T) {
			h := newVisionHarness(t, forkAttempt(t))
			for i, code := range h.replay(t, forkBodies(t, run)) {
				if code != 200 {
					t.Fatalf("upsert %d = %d, refusal %v", i, code, h.gateway.Refusal())
				}
			}
			if got := h.gateway.AdmittedTOCID(); got != forkTOCID {
				t.Fatalf("admitted TOC %q, want %s", got, forkTOCID)
			}
		})
	}
	// The stamped run really carries the stamp, the others do not.
	for run, want := range map[string]bool{"happy": false, "unstamped": false, "stamped": true} {
		if got := strings.Contains(forkBodies(t, run)[2], provenanceKey); got != want {
			t.Fatalf("%s: TOC body carries the stamp = %v, want %v", run, got, want)
		}
	}
}

// The same recorded bodies, edited the way a faulty sidecar could, are refused.
func TestGatewayRefusesEditedForkTOCUpserts(t *testing.T) {
	edits := map[string]func(body string) string{
		"a vector value": func(b string) string { return strings.Replace(b, `"dense":[`, `"dense":[9.5,`, 1) },
		"the lexical vector": func(b string) string {
			return strings.Replace(b, `"text_lexical":{"indices":[`, `"text_lexical":{"indices":[1,`, 1)
		},
		"the position": func(b string) string { return strings.Replace(b, `"top_int":[72]`, `"top_int":[73]`, 1) },
		"the image reference": func(b string) string {
			return strings.Replace(b, `"img_id":"trial-kb-dcfbdb6d1031ea8b"`, `"img_id":"trial-kb-x"`, 1)
		},
		"the title tokens": func(b string) string {
			return strings.Replace(b, `"title_tks":"outlin fixtur"`, `"title_tks":"other"`, 1)
		},
		"the generation marker": func(b string) string {
			return strings.Replace(b, `"text_lexical_generation_kwd":"rag_tokenizer-nfkc-blake2b32-logtf-v2"`, `"text_lexical_generation_kwd":"x"`, 1)
		},
		"the availability": func(b string) string { return strings.Replace(b, `"available_int":0`, `"available_int":1`, 1) },
		"the page": func(b string) string {
			return strings.Replace(b, `"page_num_int":[100000000]`, `"page_num_int":[3]`, 1)
		},
		"the kind":               func(b string) string { return strings.Replace(b, `"toc_kwd":"toc"`, `"toc_kwd":"other"`, 1) },
		"an entry's chunk ids":   func(b string) string { return strings.Replace(b, `c6163a4d964b96cb`, `ffffffffffffffff`, 1) },
		"the title":              func(b string) string { return strings.Replace(b, `Introduction`, `Introductions`, 1) },
		"the id (content kept)":  func(b string) string { return strings.ReplaceAll(b, forkTOCID, "0123456789abcdef") },
		"an extra payload field": func(b string) string { return strings.Replace(b, `"toc_kwd":"toc"`, `"toc_kwd":"toc","x":1`, 1) },
	}
	for name, edit := range edits {
		t.Run(name, func(t *testing.T) {
			bodies := forkBodies(t, "happy")
			edited := edit(bodies[2])
			if edited == bodies[2] {
				t.Fatal("the edit changed nothing")
			}
			bodies[2] = edited
			h := newVisionHarness(t, forkAttempt(t))
			codes := h.replay(t, bodies)
			if codes[0] != 200 || codes[1] != 200 || codes[2]/100 == 2 {
				t.Fatalf("codes %v; the edited TOC upsert must be the only refusal", codes)
			}
			if h.gateway.AdmittedTOCID() != "" {
				t.Fatal("an edited TOC became the admitted one")
			}
		})
	}
	// A TOC copied from another row than the one the fork's sort leaves last.
	t.Run("another source row", func(t *testing.T) {
		attempt := forkAttempt(t)
		attempt.Chunks[0].TOCPage, attempt.Chunks[0].TOCTop = "9", "9" // now the first row sorts last
		h := newVisionHarness(t, attempt)
		codes := h.replay(t, forkBodies(t, "happy"))
		if codes[2]/100 == 2 {
			t.Fatalf("codes %v; a TOC whose source is not the sorted-last row was admitted", codes)
		}
	})
}
