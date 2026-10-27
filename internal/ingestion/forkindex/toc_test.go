package forkindex

import (
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"net/http"
	"os"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"unicode/utf8"

	"ragflow/internal/engine/qdrant"
)

// tocCases is the fork-side oracle of the TOC chunk id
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
	if len(cases.IDs) < 10 {
		t.Fatalf("fixture too small: %d ids", len(cases.IDs))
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
			parsed, err := StrictJSON([]byte(`{"content_with_weight":` + c.Wire + `}`))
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
		parsed, err := StrictJSON([]byte(`{"k":` + wire + `,` + wire + `:1}`))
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
func tocRow(id string) Chunk { return Chunk{ID: id} }

// --- gateway admission ---

const (
	tocSource = "c2" // the row the fork copies in most tests; any admitted canonical row is admissible
	tocDoc    = "doc1"
)

func tocAttempt() Attempt {
	return Attempt{Collection: testCollection, KBID: "kb1", DocID: tocDoc, TaskID: "task1", DocEnabled: true,
		Chunks: []Chunk{tocRow("c1"), tocRow(tocSource), tocRow("c3")},
		Chat:   &ChatModel{Name: "chat-model", Mode: "stub", InputLimit: 1 << 20}}
}

// textPoint is the upsert point the fork's _make_point makes for a text chunk.
func textPoint(id string, mutate func(map[string]any)) map[string]any {
	storage, _ := storageString(id)
	point := map[string]any{"id": storage, "vector": map[string]any{
		"dense":        []any{0.25, 0.5, 0.125},
		"sparse":       map[string]any{"indices": []any{1, 5}, "values": []any{1.6931471805599454, 2.09861228866811}},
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

// tocSparse is a TOC point's re-encoded sparse vector in the encoder's shape
// (different from every textPoint's): indices ascending up to 2**32-1, weights
// from the minimum 1 + log1p(1) up.
func tocSparse() map[string]any {
	return map[string]any{"indices": []any{3, 8, 4294967295}, "values": []any{1.6931471805599454, 2.09861228866811, 1.6931471805599454}}
}

// tocPointFor builds the fork's TOC point: the source point deep-copied with
// the five overrides and its sparse vector re-encoded (tocSparse).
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
	point["vector"].(map[string]any)["sparse"] = tocSparse()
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
		"differing field":             {func(p map[string]any) { payloadOf(p)["top_int"] = []any{73} }, "equals no admitted canonical row"},
		"differing image":             {func(p map[string]any) { payloadOf(p)["img_id"] = "kb1-other" }, "equals no admitted canonical row"},
		"extra field":                 {func(p map[string]any) { payloadOf(p)["extra_kwd"] = "x" }, "equals no admitted canonical row"},
		"missing field":               {func(p map[string]any) { delete(payloadOf(p), "docnm_kwd") }, "equals no admitted canonical row"},
		"differing dense vector":      {func(p map[string]any) { p["vector"].(map[string]any)["dense"] = []any{0.25, 0.5, 0.0} }, "equals no admitted canonical row"},
		"sparse empty":                {setSparse(map[string]any{"indices": []any{}, "values": []any{}}), "empty"},
		"sparse missing":              {func(p map[string]any) { delete(p["vector"].(map[string]any), "sparse") }, "{indices, values}"},
		"sparse null":                 {setSparse(nil), "{indices, values}"},
		"sparse extra key":            {setSparse(map[string]any{"indices": []any{3}, "values": []any{2.0}, "x": 1}), "{indices, values}"},
		"sparse without values":       {setSparse(map[string]any{"indices": []any{3}}), "one length"},
		"sparse lengths differ":       {setSparse(map[string]any{"indices": []any{3, 4}, "values": []any{2.0}}), "one length"},
		"sparse indices unsorted":     {setSparse(map[string]any{"indices": []any{8, 3}, "values": []any{2.0, 2.0}}), "strictly ascending"},
		"sparse index repeated":       {setSparse(map[string]any{"indices": []any{3, 3}, "values": []any{2.0, 2.0}}), "strictly ascending"},
		"sparse index 2**32":          {setSparse(map[string]any{"indices": []any{4294967296}, "values": []any{2.0}}), "[0, 2**32)"},
		"sparse index negative":       {setSparse(map[string]any{"indices": []any{-1}, "values": []any{2.0}}), "[0, 2**32)"},
		"sparse index a float":        {setSparse(map[string]any{"indices": []any{3.5}, "values": []any{2.0}}), "[0, 2**32)"},
		"sparse index a string":       {setSparse(map[string]any{"indices": []any{"3"}, "values": []any{2.0}}), "not an integer"},
		"sparse weight below the minimum": {setSparse(map[string]any{"indices": []any{3},
			"values": []any{math.Nextafter(1.6931471805599454, 0)}}), "finite weight"},
		"sparse weight 1":               {setSparse(map[string]any{"indices": []any{3}, "values": []any{1.0}}), "finite weight"},
		"sparse weight negative":        {setSparse(map[string]any{"indices": []any{3}, "values": []any{-2.0}}), "finite weight"},
		"sparse weight a string":        {setSparse(map[string]any{"indices": []any{3}, "values": []any{"2.0"}}), "not a number"},
		"differing text_lexical vector": {func(p map[string]any) { delete(p["vector"].(map[string]any), "text_lexical") }, "equals no admitted canonical row"},
		"extra vector":                  {func(p map[string]any) { p["vector"].(map[string]any)["late"] = []any{1.0} }, "equals no admitted canonical row"},
		"another row's payload": {func(p map[string]any) {
			for k, v := range textPoint("c1", nil)["payload"].(map[string]any) {
				if k != "id" && k != "content_with_weight" && k != "available_int" && k != "page_num_int" && k != "toc_kwd" {
					payloadOf(p)[k] = v
				}
			}
			p["vector"] = textPoint("c1", func(q map[string]any) { q["vector"].(map[string]any)["dense"] = []any{9.0, 9.0, 9.0} })["vector"]
		}, "equals no admitted canonical row"},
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

// G4 (remedy B, plan Q3 TOC forward rule): when the range's last row was
// written without vectors, the fork copies the last row that has text vectors.
// That TOC is admitted under the unchanged digest; a copy of the vector-less
// row (only the re-encoded sparse vector) is refused.
func TestTOCFromTheLastRowWithVectorsIsAdmitted(t *testing.T) {
	vectorless := func(p map[string]any) { p["vector"] = map[string]any{} }
	content := tocContent("c1", tocSource)
	withRows := func(t *testing.T) *visionHarness {
		t.Helper()
		h := newVisionHarness(t, tocAttempt())
		for _, point := range []map[string]any{textPoint("c1", nil), textPoint(tocSource, nil), textPoint("c3", vectorless)} {
			if code := h.upsertText(t, point); code != 200 {
				t.Fatalf("row %v = %d, refusal %v", payloadOf(point)["id"], code, h.gateway.Refusal())
			}
		}
		return h
	}
	h := withRows(t)
	if code := h.upsertText(t, tocPointFor(t, textPoint(tocSource, nil), content, nil)); code != 200 {
		t.Fatalf("TOC copied from the last row with vectors = %d, refusal %v", code, h.gateway.Refusal())
	}
	if h.gateway.AdmittedTOCID() != TOCChunkID(content, tocDoc) {
		t.Fatal("the TOC was not admitted")
	}
	h = withRows(t)
	if code := h.upsertText(t, tocPointFor(t, textPoint("c3", vectorless), content, nil)); code/100 == 2 {
		t.Fatal("a TOC copied from a row without vectors was admitted")
	}
	if refusal := h.gateway.Refusal(); refusal == nil || !strings.Contains(refusal.Error(), "vectors are not the fork's dense, sparse and text_lexical") {
		t.Fatalf("refusal = %v", refusal)
	}
	if h.gateway.AdmittedTOCID() != "" {
		t.Fatal("a refused point became the admitted TOC")
	}
}

// setSparse replaces the TOC point's sparse vector.
func setSparse(sparse any) func(map[string]any) {
	return func(p map[string]any) { p["vector"].(map[string]any)["sparse"] = sparse }
}

// The TOC's sparse vector is the fork's re-encoding of its content
// (task_handler.py:1341): it is excluded from the canonical-row equality and
// admitted by shape only. A correct re-encoding may equal its source row's (the
// same token multiset, or a row whose sparse text is its questions), so a
// well-shaped vector equal to the source's is admitted; exactness is the
// sidecar's pin and the vector oracle's.
func TestTOCSparseIsAdmittedByShapeEvenWhenEqualToItsSourceRows(t *testing.T) {
	source := textPoint(tocSource, nil)
	inherited := source["vector"].(map[string]any)["sparse"]
	for name, sparse := range map[string]any{"equal to the source row's": inherited, "re-encoded": tocSparse(),
		"equal to another row's": map[string]any{"indices": []any{0, 9}, "values": []any{1.6931471805599454, 3.5}}} {
		h := tocHarness(t)
		if code := h.upsertText(t, tocPointFor(t, source, tocContent(tocSource), setSparse(sparse))); code != 200 {
			t.Fatalf("%s: a well-shaped TOC sparse vector refused: %v", name, h.gateway.Refusal())
		}
	}
	// The minimum weight itself is admitted (tocSparse carries it); the encoder writes it for one token.
	if tocSparseMinWeight != 1+math.Log1p(1) {
		t.Fatalf("tocSparseMinWeight %v is not 1 + log1p(1)", tocSparseMinWeight)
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

// The TOC point is judged against the canonical points the attempt admitted: one
// equal to any of them is admitted (the fork's choice of the row is proven by
// the oracle replay), one equal to none is not, and neither is one before any
// canonical point was admitted.
func TestTOCPointMustEqualAnAdmittedCanonicalRow(t *testing.T) {
	h := newVisionHarness(t, tocAttempt())
	toc := tocPointFor(t, textPoint(tocSource, nil), tocContent(tocSource), nil)
	if code := h.upsertText(t, toc); code/100 == 2 {
		t.Fatal("a TOC point before any canonical row was admitted")
	}
	// Only the rows admitted so far count.
	if code := h.upsertText(t, textPoint("c1", nil)); code != 200 {
		t.Fatal(code)
	}
	if code := h.upsertText(t, toc); code/100 == 2 {
		t.Fatal("a TOC point copied from a row not yet admitted was admitted")
	}
	// A non-last canonical row is admissible by design.
	h = tocHarness(t)
	first := tocPointFor(t, textPoint("c1", nil), tocContent("c1"), nil)
	if code := h.upsertText(t, first); code != 200 {
		t.Fatalf("a TOC equal to the first canonical row: %v", h.gateway.Refusal())
	}
	// A payload no canonical row has is refused, whatever its other fields.
	h = tocHarness(t)
	stranger := textPoint(tocSource, func(p map[string]any) { payloadOf(p)["top_int"] = []any{5} })
	if code := h.upsertText(t, tocPointFor(t, stranger, tocContent(tocSource), nil)); code/100 == 2 {
		t.Fatal("a TOC point equal to no canonical row was admitted")
	}
	if r := h.gateway.Refusal(); r == nil || !strings.Contains(r.Error(), "equals no admitted canonical row") {
		t.Fatalf("refusal = %v", r)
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

// A canonical id re-upserted with other payloads leaves every admitted payload
// a possible TOC source: nothing is capped, so the first and the last of many
// variants are both admissible.
func TestTOCPointMatchesAnyOfManyAdmittedCopies(t *testing.T) {
	h := tocHarness(t)
	variant := func(i int) map[string]any {
		return textPoint(tocSource, func(p map[string]any) { payloadOf(p)["top_int"] = []any{1000 + i} })
	}
	const copies = 60
	for i := 0; i < copies; i++ {
		if code := h.upsertText(t, variant(i)); code != 200 {
			t.Fatalf("copy %d = %d", i, code)
		}
	}
	for _, i := range []int{0, copies / 2, copies - 1} {
		h.gateway.mu.Lock()
		h.gateway.toc.admittedID, h.gateway.toc.admitted = "", nil
		h.gateway.mu.Unlock()
		if code := h.upsertText(t, tocPointFor(t, variant(i), tocContent(tocSource), nil)); code != 200 {
			t.Errorf("TOC copied from variant %d refused: %v", i, h.gateway.Refusal())
		}
	}
	if got := len(h.gateway.toc.canonical); got != copies+3 {
		t.Fatalf("%d digests, want %d distinct points (three rows and the variants)", got, copies+3)
	}
}

// Evidence of a body that is refused as a whole is not kept: a later point that
// fails leaves no canonical digest, no region stamp and no admitted TOC id.
func TestRefusedBodiesLeaveNoTOCEvidence(t *testing.T) {
	// A canonical point followed by a refused point.
	h := tocHarness(t)
	variant := textPoint(tocSource, func(p map[string]any) { payloadOf(p)["top_int"] = []any{4242} })
	bad := textPoint("0123456789abcdef", nil) // not a canonical row and not a TOC chunk
	if code := h.upsertText(t, variant, bad); code/100 == 2 {
		t.Fatal("a body with an unknown point was admitted")
	}
	if code := h.upsertText(t, tocPointFor(t, variant, tocContent(tocSource), nil)); code/100 == 2 {
		t.Fatal("a TOC point was admitted against a payload whose body was refused")
	}
	// A TOC point followed by a refused point does not become the admitted TOC.
	h = tocHarness(t)
	toc := tocPointFor(t, textPoint(tocSource, nil), tocContent(tocSource), nil)
	if code := h.upsertText(t, toc, bad); code/100 == 2 {
		t.Fatal("a body with an unknown point was admitted")
	}
	if h.gateway.AdmittedTOCID() != "" {
		t.Fatal("the TOC of a refused body became the admitted one")
	}
	other := tocPointFor(t, textPoint("c1", nil), tocContent("c1"), nil)
	if code := h.upsertText(t, other); code != 200 {
		t.Fatalf("a different TOC id after a refused body: %v", h.gateway.Refusal())
	}
	// Two distinct TOC ids in one body are a second TOC chunk; the same point twice is a retry.
	h = tocHarness(t)
	one := tocPointFor(t, textPoint(tocSource, nil), tocContent(tocSource), nil)
	two := tocPointFor(t, textPoint(tocSource, nil), tocContent("c1"), nil)
	if code := h.upsertText(t, one, two); code/100 == 2 {
		t.Fatal("two distinct TOC ids in one body were admitted")
	}
	if h.gateway.AdmittedTOCID() != "" {
		t.Fatal("a refused body left an admitted TOC id")
	}
	if code := h.upsertText(t, one, one); code != 200 {
		t.Fatalf("the same TOC point twice in one body: %v", h.gateway.Refusal())
	}
	// Within one admitted body the canonical point counts for the TOC point after it.
	h = tocHarness(t)
	if code := h.upsertText(t, variant, tocPointFor(t, variant, tocContent(tocSource), nil)); code != 200 {
		t.Fatalf("canonical point and its TOC in one body: %v", h.gateway.Refusal())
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
			{ID: "c1", ImgID: "kb1-canon1", DisplayImgID: "kb1-disp1", RegionPage: 1},
			{ID: "c2", SourceBlocks: json.RawMessage(`[{"id":"b1","text":"t","positions":[[2,0,1,0,1],[7,0,1,0,1]]}]`)},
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
				{ID: "c1", ImgID: "kb1-canon1", DisplayImgID: "kb1-disp1", RegionPage: 1},
				{ID: "c4", ImgID: "kb1-canon4", RegionPage: 2},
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
			{ID: "c1", ImgID: "kb1-canon1", DisplayImgID: "kb1-disp1", RegionPage: 1},
			{ID: "c2", SourceBlocks: json.RawMessage(`[{"id":"b1","text":"t","positions":[[2,0,1,0,1],[7,0,1,0,1]]}]`)},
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
		// c.ChunkIDs[1] is the row the TOC copies.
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
// thread copied the last one, "unstamped" the run where it had not; the TOC
// thread copies from a snapshot taken before the vision step
// (task_handler.py:1011), so neither TOC point carries the stamp.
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
// of the sorted-last row, whenever the vision step stamped the chunks.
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
	// No run's TOC carries the stamp, the stamped one included.
	for run, want := range map[string]bool{"happy": false, "unstamped": false, "stamped": false} {
		if got := strings.Contains(forkBodies(t, run)[2], provenanceKey); got != want {
			t.Fatalf("%s: TOC body carries the stamp = %v, want %v", run, got, want)
		}
	}
	// The recording ran under the text sparse triple: every text row and the TOC
	// carry a non-empty sparse vector, and the smallest weight the encoder wrote
	// is the gateway's minimum (a single token counted once).
	for _, run := range []string{"happy", "unstamped", "stamped"} {
		var points []map[string]any
		for _, body := range forkBodies(t, run) {
			parsed, err := StrictJSON([]byte(body))
			if err != nil {
				t.Fatal(err)
			}
			for _, point := range parsed.(map[string]any)["points"].([]any) {
				points = append(points, point.(map[string]any))
			}
		}
		minimum, rows := math.Inf(1), 0
		var toc map[string]any
		for _, point := range points {
			sparse := point["vector"].(map[string]any)["sparse"].(map[string]any)
			values := sparse["values"].([]any)
			if len(values) == 0 {
				t.Fatalf("%s: point %v has an empty sparse vector", run, payloadOf(point)["id"])
			}
			for _, value := range values {
				weight, _ := strconv.ParseFloat(value.(json.Number).String(), 64)
				minimum = math.Min(minimum, weight)
			}
			if payloadOf(point)["toc_kwd"] == tocKwd {
				toc = point
			} else {
				rows++
			}
		}
		if toc == nil || rows != 6 {
			t.Fatalf("%s: TOC %v, %d text rows", run, toc != nil, rows)
		}
		if minimum != tocSparseMinWeight {
			t.Fatalf("%s: smallest recorded weight %v, gateway minimum %v", run, minimum, tocSparseMinWeight)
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
		"the sparse vector emptied": func(b string) string {
			return regexp.MustCompile(`"sparse":\{"indices":\[[^\]]*\],"values":\[[^\]]*\]\}`).ReplaceAllString(b, `"sparse":{"indices":[],"values":[]}`)
		},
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
}

// A vision body whose later point is refused records no region stamp: the TOC
// point's stamp is then not compared with a unit that was never stored.
func TestRefusedVisionBodyRecordsNoRegionStamp(t *testing.T) {
	_, _, region1, _ := unitHashes("doc1")
	attempt := visionAttempt("none")
	attempt.Chunks = []Chunk{
		{ID: "c1", ImgID: "kb1-canon1", DisplayImgID: "kb1-disp1", RegionPage: 1},
		{ID: "c2", SourceBlocks: json.RawMessage(`[{"id":"b1","text":"t","positions":[[2,0,1,0,1],[7,0,1,0,1]]}]`)},
	}
	attempt.Chat = &ChatModel{Name: "chat-model", Mode: "stub", InputLimit: 1 << 20}
	h := newVisionHarness(t, attempt)
	for _, id := range []string{"c1", "c2"} {
		if code := h.upsertText(t, textPoint(id, nil)); code != 200 {
			t.Fatalf("row %s = %d %v", id, code, h.gateway.Refusal())
		}
	}
	region := visionPoint(region1, func(p map[string]any) {
		payloadOf(p)[provenanceKey] = provenance("ocr")
		payloadOf(p)["position_int"] = []any{[]any{3, 10, 20, 70, 80}}
	})
	unknown := visionPoint(region1, func(p map[string]any) { payloadOf(p)["id"] = "vision::doc1::region::nowhere" })
	if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, region, unknown)); code/100 == 2 {
		t.Fatal("a vision body with an unknown unit was admitted")
	}
	toc := tocPointFor(t, textPoint("c1", nil), tocContent("c1"), func(p map[string]any) { payloadOf(p)[provenanceKey] = provenance("native") })
	if code := h.upsertText(t, toc); code != 200 {
		t.Fatalf("a stamp compared with a region unit of a refused body: %v", h.gateway.Refusal())
	}
}

// TestSettingsRefusedVisionBodyRecordsNoRegionStamp pins review_slice_tb R2-2:
// a vision upsert refused or failed by the settings check (403 or 502) is not
// forwarded, so its region stamps must not be kept as evidence.
func TestSettingsRefusedVisionBodyRecordsNoRegionStamp(t *testing.T) {
	for name, failure := range map[string]error{
		"refused (403)": Verdict(errors.New("settings differ")),
		"backend (502)": errors.New("db down"),
	} {
		t.Run(name, func(t *testing.T) {
			_, _, region1, _ := unitHashes("doc1")
			attempt := visionAttempt("none")
			attempt.Chunks = []Chunk{{ID: "c1", ImgID: "kb1-canon1", DisplayImgID: "kb1-disp1", RegionPage: 1}}
			attempt.Chat = &ChatModel{Name: "chat-model", Mode: "stub", InputLimit: 1 << 20}
			h := newVisionHarness(t, attempt)
			if code := h.upsertText(t, textPoint("c1", nil)); code != 200 {
				t.Fatalf("row = %d %v", code, h.gateway.Refusal())
			}
			region := visionPoint(region1, func(p map[string]any) {
				payloadOf(p)[provenanceKey] = provenance("ocr")
				payloadOf(p)["position_int"] = []any{[]any{3, 10, 20, 70, 80}}
			})
			h.settErr = failure
			if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, region)); code/100 == 2 {
				t.Fatal("a vision body was admitted although the settings check failed")
			}
			h.settErr = nil
			toc := tocPointFor(t, textPoint("c1", nil), tocContent("c1"), func(p map[string]any) { payloadOf(p)[provenanceKey] = provenance("native") })
			if code := h.upsertText(t, toc); code != 200 {
				t.Fatalf("a stamp compared with a region unit the settings check stopped: %v", h.gateway.Refusal())
			}
		})
	}
}

// TestCommitRefusesADifferentPointUnderTheAdmittedTOCID pins review_slice_tb
// R2-1: two bodies checked before either commits carry the same TOC id but
// different points; the second commit must be refused.
func TestCommitRefusesADifferentPointUnderTheAdmittedTOCID(t *testing.T) {
	attempt := visionAttempt("none")
	attempt.Chat = &ChatModel{Name: "chat-model", Mode: "stub", InputLimit: 1 << 20}
	h := newVisionHarness(t, attempt)
	first := &tocEvidence{admittedID: "toc-1", admitted: map[string]any{"id": "toc-1", "v": "a"}}
	second := &tocEvidence{admittedID: "toc-1", admitted: map[string]any{"id": "toc-1", "v": "b"}}
	same := &tocEvidence{admittedID: "toc-1", admitted: map[string]any{"id": "toc-1", "v": "a"}}
	if err := h.gateway.commitTOC(first); err != nil {
		t.Fatal(err)
	}
	if err := h.gateway.commitTOC(second); err == nil || !strings.Contains(err.Error(), "differs from the TOC point already admitted") {
		t.Fatalf("a different point under the admitted TOC id: err = %v", err)
	}
	if err := h.gateway.commitTOC(same); err != nil {
		t.Fatalf("an identical re-commit must be admitted: %v", err)
	}
}
