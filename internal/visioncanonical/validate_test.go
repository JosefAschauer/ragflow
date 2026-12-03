package visioncanonical

import (
	"bytes"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"strings"
	"testing"
	"time"
)

func testLimits() Limits {
	return Limits{MaxRequestBytes: 1 << 20, MaxResultBytes: 1 << 20, MaxSourceBytes: 1 << 16,
		MaxObjectBytes: 1 << 16, MaxTotalObjectBytes: 1 << 18, MaxChunks: 16, MaxObjects: 16,
		MaxIdentifierBytes: 256, MaxJSONDepth: 32, MaxNumberBytes: 128, MaxStderrBytes: 4096, Timeout: 3 * time.Second}
}

func hash(data []byte) string { sum := sha256.Sum256(data); return hex.EncodeToString(sum[:]) }

func testExpected() Expected {
	return Expected{RequestID: "request", Scope: Scope{"tenant", "kb", "doc", "generation"},
		SourceSHA256: hash([]byte("source")), Provenance: Provenance{strings.Repeat("a", 40), hash([]byte("manifest"))}, FreshDocument: true}
}

func testRequest() []byte {
	e := testExpected()
	r := Request{Schema: Schema, RequestID: e.RequestID, Scope: e.Scope, Profile: Profile,
		Source: Source{"source.pdf", e.SourceSHA256, base64.StdEncoding.EncodeToString([]byte("source"))},
		Task:   json.RawMessage(`{"doc_id":"doc","tenant_id":"tenant","kb_id":"kb","name":"source.pdf","parser_config":{"full_settings":true,"integer":900719925474099312345}}`)}
	b, _ := json.Marshal(r)
	return b
}

func testResult() []byte {
	e := testExpected()
	// Deliberate whitespace, bigint and decimal spelling must survive unchanged.
	chunk := json.RawMessage(`{ "id":"chunk", "doc_id":"doc", "kb_id":["kb"], "content_with_weight":"full\ncontent", "integer":900719925474099312345, "coordinate":1.2300, "img_id":"kb-page-1.jpg", "display_img_id":"kb-chunk.display.v1", "source_blocks_json":{"unknown_field":true} }`)
	r := Result{Schema: Schema, RequestID: e.RequestID, Scope: e.Scope, Profile: Profile, SourceSHA256: e.SourceSHA256,
		Provenance: e.Provenance, Chunks: []json.RawMessage{chunk}, Objects: []Object{testObject("kb", "page-1.jpg", "original image bytes"), testObject("kb", "chunk.display.v1", "display image bytes")}}
	b, _ := json.Marshal(r)
	// Marshal compacts RawMessage; inject the original span for exact comparison.
	compact, _ := json.Marshal(chunk)
	return bytes.Replace(b, compact, chunk, 1)
}

func testObject(bucket, key, body string) Object {
	return Object{Bucket: bucket, Key: key, BytesB64: base64.StdEncoding.EncodeToString([]byte(body)), SHA256: hash([]byte(body)), Size: int64(len(body))}
}

func mutateRequest(t *testing.T, f func(*Request)) []byte {
	t.Helper()
	var r Request
	if err := json.Unmarshal(testRequest(), &r); err != nil {
		t.Fatal(err)
	}
	f(&r)
	b, err := json.Marshal(r)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func mutateResult(t *testing.T, f func(*Result)) []byte {
	t.Helper()
	var r Result
	if err := json.Unmarshal(testResult(), &r); err != nil {
		t.Fatal(err)
	}
	f(&r)
	b, err := json.Marshal(r)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func TestRequestValidation(t *testing.T) {
	r, err := ValidateRequest(testRequest(), testExpected(), testLimits())
	if err != nil || r == nil || !bytes.Contains(r.Task, []byte("900719925474099312345")) {
		t.Fatalf("valid request: %v", err)
	}
	cases := map[string][]byte{
		"schema":           mutateRequest(t, func(r *Request) { r.Schema = "other" }),
		"profile":          mutateRequest(t, func(r *Request) { r.Profile = "other" }),
		"scope":            mutateRequest(t, func(r *Request) { r.Scope.TenantID = "foreign" }),
		"request ID":       mutateRequest(t, func(r *Request) { r.RequestID = "foreign" }),
		"hash":             mutateRequest(t, func(r *Request) { r.Source.SHA256 = hash([]byte("other")) }),
		"binary":           mutateRequest(t, func(r *Request) { r.Source.BytesB64 = "not base64" }),
		"filename":         mutateRequest(t, func(r *Request) { r.Source.Name = "../source.pdf" }),
		"task scope":       mutateRequest(t, func(r *Request) { r.Task = bytes.Replace(r.Task, []byte(`"tenant"`), []byte(`"foreign"`), 1) }),
		"task name":        mutateRequest(t, func(r *Request) { r.Task = bytes.Replace(r.Task, []byte(`"source.pdf"`), []byte(`"foreign.pdf"`), 1) }),
		"task missing":     mutateRequest(t, func(r *Request) { r.Task = json.RawMessage(`{}`) }),
		"unknown envelope": append([]byte(`{"extra":true,`), testRequest()[1:]...),
		"case envelope":    bytes.Replace(testRequest(), []byte(`"schema"`), []byte(`"Schema"`), 1),
		"duplicate":        bytes.Replace(testRequest(), []byte(`"full_settings":true`), []byte(`"full_settings":true,"full_settings":false`), 1),
		"trailing JSON":    append(testRequest(), []byte(`{}`)...),
	}
	for name, data := range cases {
		t.Run(name, func(t *testing.T) {
			r, err := ValidateRequest(data, testExpected(), testLimits())
			if err == nil || r != nil {
				t.Fatal("accepted invalid request")
			}
		})
	}
}

func TestResultPreservesCanonicalData(t *testing.T) {
	data := testResult()
	r, err := ValidateResult(data, testExpected(), testLimits())
	if err != nil {
		t.Fatal(err)
	}
	start := bytes.Index(data, []byte(`{ "id"`))
	end := bytes.Index(data[start:], []byte(` }`)) + start + 2
	if !bytes.Equal(r.Chunks[0], data[start:end]) {
		t.Fatal("chunk raw JSON changed")
	}
	if r.Objects[0] != testObject("kb", "page-1.jpg", "original image bytes") {
		t.Fatal("object changed")
	}
	// Text chunks need no geometry, image, source blocks, or optional fields.
	data = mutateResult(t, func(r *Result) {
		r.Chunks = []json.RawMessage{json.RawMessage(`{"id":"text","doc_id":"doc","kb_id":"kb","content_with_weight":"text"}`)}
		r.Objects = []Object{}
	})
	if _, err := ValidateResult(data, testExpected(), testLimits()); err != nil {
		t.Fatal(err)
	}
}

func TestResultContentValidation(t *testing.T) {
	for _, content := range []string{"", "null", "42", "true", "[]", "{}"} {
		t.Run("reject/"+content, func(t *testing.T) {
			field := ""
			if content != "" {
				field = `,"content_with_weight":` + content
			}
			data := mutateResult(t, func(r *Result) {
				r.Chunks = []json.RawMessage{json.RawMessage(`{"id":"chunk","doc_id":"doc","kb_id":"kb"` + field + `,"metadata":{"content_with_weight":"nested"}}`)}
			})
			if r, err := ValidateResult(data, testExpected(), testLimits()); r != nil || err != ErrResult {
				t.Fatalf("invalid content accepted: %v", err)
			}
		})
	}
	for _, content := range []string{`""`, `"雪😀 e\u0301\n\ud83d\ude00"`} {
		t.Run("preserve/"+content, func(t *testing.T) {
			data := bytes.Replace(testResult(), []byte(`"full\ncontent"`), []byte(content), 1)
			r, err := ValidateResult(data, testExpected(), testLimits())
			if err != nil {
				t.Fatal(err)
			}
			start := bytes.Index(data, []byte(`{ "id"`))
			end := bytes.Index(data[start:], []byte(` }`)) + start + 2
			if !bytes.Equal(r.Raw, data) || !bytes.Equal(r.Chunks[0], data[start:end]) {
				t.Fatal("canonical content or raw JSON changed")
			}
		})
	}
}

func TestResultRejections(t *testing.T) {
	cases := map[string][]byte{
		"schema":                      mutateResult(t, func(r *Result) { r.Schema = "other" }),
		"profile":                     mutateResult(t, func(r *Result) { r.Profile = "other" }),
		"request":                     mutateResult(t, func(r *Result) { r.RequestID = "foreign" }),
		"generation":                  mutateResult(t, func(r *Result) { r.Scope.Generation = "old" }),
		"source":                      mutateResult(t, func(r *Result) { r.SourceSHA256 = hash([]byte("other")) }),
		"fork":                        mutateResult(t, func(r *Result) { r.Provenance.ForkCommit = "wrong" }),
		"manifest":                    mutateResult(t, func(r *Result) { r.Provenance.ManifestSHA256 = hash([]byte("wrong")) }),
		"foreign chunk document":      bytes.Replace(testResult(), []byte(`"doc_id":"doc"`), []byte(`"doc_id":"foreign"`), -1),
		"foreign chunk tenant":        bytes.Replace(testResult(), []byte(`"content_with_weight"`), []byte(`"tenant_id":"foreign","content_with_weight"`), 1),
		"foreign chunk generation":    bytes.Replace(testResult(), []byte(`"content_with_weight"`), []byte(`"generation":"old","content_with_weight"`), 1),
		"foreign KB list":             bytes.Replace(testResult(), []byte(`["kb"]`), []byte(`["kb","foreign"]`), 1),
		"foreign bucket":              mutateResult(t, func(r *Result) { r.Objects[0].Bucket = "foreign" }),
		"foreign namespace reference": bytes.Replace(testResult(), []byte(`"kb-page-1.jpg"`), []byte(`"foreign-page-1.jpg"`), 1),
		"missing object":              mutateResult(t, func(r *Result) { r.Objects = r.Objects[1:] }),
		"missing display object":      mutateResult(t, func(r *Result) { r.Objects = r.Objects[:1] }),
		"bad hash":                    mutateResult(t, func(r *Result) { r.Objects[0].SHA256 = hash([]byte("wrong")) }),
		"bad hash format":             mutateResult(t, func(r *Result) { r.Objects[0].SHA256 = strings.Repeat("z", 64) }),
		"bad size":                    mutateResult(t, func(r *Result) { r.Objects[0].Size++ }),
		"bad binary":                  mutateResult(t, func(r *Result) { r.Objects[0].BytesB64 = "***" }),
		"base64 newline":              mutateResult(t, func(r *Result) { r.Objects[0].BytesB64 += "\n" }),
		"conflicting object":          mutateResult(t, func(r *Result) { r.Objects = append(r.Objects, testObject("kb", "page-1.jpg", "different bytes")) }),
		"duplicate chunk":             mutateResult(t, func(r *Result) { r.Chunks = append(r.Chunks, r.Chunks[0]) }),
		"chunk not object":            mutateResult(t, func(r *Result) { r.Chunks = []json.RawMessage{json.RawMessage(`[]`)} }),
		"duplicate nested key":        bytes.Replace(testResult(), []byte(`"unknown_field":true`), []byte(`"unknown_field":true,"unknown_field":false`), 1),
		"escaped duplicate key":       bytes.Replace(testResult(), []byte(`"unknown_field":true`), []byte(`"x":true,"\u0078":false`), 1),
		"duplicate envelope":          append([]byte(`{"schema":"`+Schema+`",`), testResult()[1:]...),
		"previous schema":             mutateResult(t, func(r *Result) { r.Schema = "fork-canonical.v1" }),
		// P-PARSERS T2 M6: document_metadata_writes' shape; the old key is gone.
		"old metadata key":           append([]byte(`{"document_metadata":{"outline":[]},`), testResult()[1:]...),
		"writes null":                withWrites(`null`),
		"writes not an array":        withWrites(`{"writer":"outline","meta":{}}`),
		"writes empty":               withWrites(`[]`),
		"four writes":                withWrites(`[` + outlineWrite + `,` + extractedWrite + `,` + builtInWrite + `,` + builtInWrite + `]`),
		"repeated writer":            withWrites(`[` + outlineWrite + `,` + outlineWrite + `]`),
		"built_in before outline":    withWrites(`[` + builtInWrite + `,` + outlineWrite + `]`),
		"unknown writer":             withWrites(`[{"writer":"tags","meta":{}}]`),
		"schema on outline":          withWrites(`[{"writer":"outline","meta":{},"schema":{}}]`),
		"no schema on extracted":     withWrites(`[{"writer":"extracted","meta":{"a":1}}]`),
		"unknown write key":          withWrites(`[{"writer":"outline","meta":{},"extra":1}]`),
		"meta not an object":         withWrites(`[{"writer":"outline","meta":[]}]`),
		"schema not an object":       withWrites(`[{"writer":"extracted","meta":{},"schema":"s"}]`),
		"write not an object":        withWrites(`["outline"]`),
		"duplicate key in a write":   withWrites(`[{"writer":"outline","meta":{"a":1,"a":2}}]`),
		"empty executed":             append([]byte(`{"executed":[],`), testResult()[1:]...),
		"null executed":              append([]byte(`{"executed":null,`), testResult()[1:]...),
		"executed zero count":        append([]byte(`{"executed":[{"program":"/usr/bin/tesseract","count":0}],`), testResult()[1:]...),
		"executed fractional count":  append([]byte(`{"executed":[{"program":"/usr/bin/tesseract","count":1.5}],`), testResult()[1:]...),
		"executed empty program":     append([]byte(`{"executed":[{"program":"","count":1}],`), testResult()[1:]...),
		"executed duplicate program": append([]byte(`{"executed":[{"program":"/bin/sh","count":1},{"program":"/bin/sh","count":2}],`), testResult()[1:]...),
		"executed extra field":       append([]byte(`{"executed":[{"program":"/bin/sh","count":1,"argv":[]}],`), testResult()[1:]...),
		"delimiter child":            bytes.Replace(testResult(), []byte(`"content_with_weight"`), []byte(`"mom_with_weight":"parent","content_with_weight"`), 1),
		"delimiter child unweighted": bytes.Replace(testResult(), []byte(`"content_with_weight"`), []byte(`"mom":"parent","content_with_weight"`), 1),
		"unknown envelope":           append([]byte(`{"extra":true,`), testResult()[1:]...),
		"case envelope":              bytes.Replace(testResult(), []byte(`"schema"`), []byte(`"Schema"`), 1),
		"object extra":               bytes.Replace(testResult(), []byte(`"size":20`), []byte(`"size":20,"extra":true`), 1),
		"missing size":               bytes.Replace(testResult(), []byte(`,"size":20`), nil, 1),
		"malformed":                  []byte(`{`),
		"trailing":                   append(testResult(), []byte(`{}`)...),
		"NaN":                        bytes.Replace(testResult(), []byte(`1.2300`), []byte(`NaN`), 1),
		"Infinity":                   bytes.Replace(testResult(), []byte(`1.2300`), []byte(`Infinity`), 1),
		"nonfinite exponent":         bytes.Replace(testResult(), []byte(`1.2300`), []byte(`1e999`), 1),
	}
	for name, data := range cases {
		t.Run(name, func(t *testing.T) {
			r, err := ValidateResult(data, testExpected(), testLimits())
			if err == nil || r != nil {
				t.Fatal("accepted invalid result")
			}
		})
	}
}

// The metadata writes of a parse result (P-PARSERS T2 4.3): fragments for the
// reader's cases.
const (
	outlineWrite   = `{"writer":"outline","meta":{"outline":[{"title":"Intro","depth":0,"page":1,"ord":0}]}}`
	extractedWrite = `{"writer":"extracted","meta":{"author":"Ann","n":1.50},"schema":{"type":"object","properties":{"author":{"type":"string"}}}}`
	builtInWrite   = `{"writer":"built_in","meta":{"file_name":"unit.pdf"}}`
)

func withWrites(writes string) []byte {
	return append([]byte(`{"document_metadata_writes":`+writes+`,`), testResult()[1:]...)
}

// TestDocumentMetadataWritesPreserved pins the writes' reader (P-PARSERS T2
// M6, M12): each valid shape (one writer, two, all three in order) is admitted
// with every write's raw JSON unchanged (number spelling included), and absence
// stays absence.
func TestDocumentMetadataWritesPreserved(t *testing.T) {
	for _, writes := range [][]string{{outlineWrite}, {extractedWrite}, {builtInWrite}, {outlineWrite, builtInWrite},
		{outlineWrite, extractedWrite, builtInWrite}} {
		r, err := ValidateResult(withWrites(`[`+strings.Join(writes, ",")+`]`), testExpected(), testLimits())
		if err != nil {
			t.Fatalf("%v: %v", writes, err)
		}
		if len(r.DocumentMetadataWrites) != len(writes) {
			t.Fatalf("%v: %d writes", writes, len(r.DocumentMetadataWrites))
		}
		for i, write := range writes {
			if string(r.DocumentMetadataWrites[i]) != write {
				t.Fatalf("write %d changed: %s", i, r.DocumentMetadataWrites[i])
			}
		}
	}
	r, err := ValidateResult(testResult(), testExpected(), testLimits())
	if err != nil || r.DocumentMetadataWrites != nil {
		t.Fatalf("absent writes must stay absent: %v %s", err, r.DocumentMetadataWrites)
	}
}

func TestExecutedInventoryKept(t *testing.T) {
	data := append([]byte(`{"executed":[{"program":"/usr/bin/tesseract","count":4},{"program":"os.fork","count":1}],`), testResult()[1:]...)
	r, err := ValidateResult(data, testExpected(), testLimits())
	if err != nil {
		t.Fatal(err)
	}
	if len(r.Executed) != 2 || r.Executed[0] != (Execution{"/usr/bin/tesseract", 4}) {
		t.Fatalf("inventory changed: %+v", r.Executed)
	}
}

func TestObjectDuplicatesAndSnapshot(t *testing.T) {
	data := mutateResult(t, func(r *Result) { r.Objects = append(r.Objects, r.Objects[0]) })
	r, err := ValidateResult(data, testExpected(), testLimits())
	if err != nil || len(r.Objects) != 3 {
		t.Fatalf("identical duplicate: %v", err)
	}
	e := testExpected()
	e.FreshDocument = false
	e.AllowedBuckets = []string{"kb", "authorized"}
	e.ReadSnapshot = []ObjectRef{{"kb", "page-1.jpg"}}
	data = mutateResult(t, func(r *Result) { r.Objects = r.Objects[1:] })
	if _, err := ValidateResult(data, e, testLimits()); err != nil {
		t.Fatal(err)
	}
	e.FreshDocument = true
	if r, err := ValidateResult(data, e, testLimits()); err != ErrConfig || r != nil {
		t.Fatal("fresh mode accepted snapshot")
	}
	e = testExpected()
	e.FreshDocument = false
	e.AllowedBuckets = []string{"kb", "authorized"}
	data = mutateResult(t, func(r *Result) {
		r.Objects = append(r.Objects, testObject("authorized", "exact/key-with-hyphens", "extra"))
	})
	if _, err := ValidateResult(data, e, testLimits()); err != nil {
		t.Fatal(err)
	}
}

func TestLimitsFailClosed(t *testing.T) {
	for name, change := range map[string]func(*Limits){
		"unset":        func(l *Limits) { l.MaxJSONDepth = 0 },
		"output":       func(l *Limits) { l.MaxResultBytes = 10 },
		"objects":      func(l *Limits) { l.MaxObjects = 1 },
		"object bytes": func(l *Limits) { l.MaxObjectBytes = 1 },
		"total bytes":  func(l *Limits) { l.MaxTotalObjectBytes = 1 },
		"depth":        func(l *Limits) { l.MaxJSONDepth = 1 },
		"number":       func(l *Limits) { l.MaxNumberBytes = 3 },
	} {
		t.Run(name, func(t *testing.T) {
			l := testLimits()
			change(&l)
			r, err := ValidateResult(testResult(), testExpected(), l)
			if err == nil || r != nil {
				t.Fatal("limit did not reject")
			}
		})
	}
	l := testLimits()
	l.MaxSourceBytes = 1
	if r, err := ValidateRequest(testRequest(), testExpected(), l); err != ErrLimit || r != nil {
		t.Fatal("source bound did not reject")
	}
}

func TestUnicodeAndConditionalSourceSize(t *testing.T) {
	for _, escape := range []string{`\ud800`, `\udc00`, `\ud800\u0041`} {
		data := bytes.Replace(testResult(), []byte(`"full\ncontent"`), []byte(`"`+escape+`"`), 1)
		if r, err := ValidateResult(data, testExpected(), testLimits()); r != nil || err == nil {
			t.Fatal("accepted malformed Unicode")
		}
	}
	data := bytes.Replace(testResult(), []byte(`"full\ncontent"`), []byte(`"\ud83d\ude00"`), 1)
	if _, err := ValidateResult(data, testExpected(), testLimits()); err != nil {
		t.Fatal(err)
	}
	for _, size := range []string{"5", "6.0", "null", `"6"`} {
		data := mutateRequest(t, func(r *Request) { r.Task = append([]byte(`{"size":`+size+`,`), r.Task[1:]...) })
		if r, err := ValidateRequest(data, testExpected(), testLimits()); r != nil || err == nil {
			t.Fatal("accepted conflicting task source size")
		}
	}
	data = mutateRequest(t, func(r *Request) { r.Task = append([]byte(`{"size":6,`), r.Task[1:]...) })
	if _, err := ValidateRequest(data, testExpected(), testLimits()); err != nil {
		t.Fatal(err)
	}
}

func TestHyphenatedImageIdentities(t *testing.T) {
	e := testExpected()
	e.Scope.KBID = "trial-kb"
	for _, key := range []string{"89ec5e71634ee480", "page-with-hyphens.jpg"} {
		t.Run(key, func(t *testing.T) {
			data := mutateResult(t, func(r *Result) {
				r.Scope = e.Scope
				r.Chunks = []json.RawMessage{json.RawMessage(`{ "id":"chunk", "doc_id":"doc", "kb_id":["trial-kb"], "content_with_weight":"", "img_id":"trial-kb-` + key + `", "display_img_id":"trial-kb-display-with-hyphens.v1" }`)}
				r.Objects = []Object{testObject("trial-kb", key, "image"), testObject("trial-kb", "display-with-hyphens.v1", "display")}
			})
			r, err := ValidateResult(data, e, testLimits())
			if err != nil || !bytes.Equal(r.Raw, data) || !bytes.Equal(r.Chunks[0], rawField(data, "chunks")[1:len(rawField(data, "chunks"))-1]) {
				t.Fatalf("hyphenated reference changed or rejected: %v", err)
			}
			for _, objectIndex := range []int{0, 1} {
				var missing Result
				if err := json.Unmarshal(data, &missing); err != nil {
					t.Fatal(err)
				}
				missing.Objects = append(missing.Objects[:objectIndex], missing.Objects[objectIndex+1:]...)
				missingData, _ := json.Marshal(missing)
				if result, err := ValidateResult(missingData, e, testLimits()); result != nil || err == nil {
					t.Fatal("accepted missing hyphenated image reference")
				}
			}
			eSnapshot := e
			eSnapshot.FreshDocument = false
			eSnapshot.AllowedBuckets = []string{"trial-kb"}
			eSnapshot.ReadSnapshot = []ObjectRef{{"trial-kb", key}, {"trial-kb", "display-with-hyphens.v1"}}
			var snapshot Result
			_ = json.Unmarshal(data, &snapshot)
			snapshot.Objects = []Object{}
			snapshotData, _ := json.Marshal(snapshot)
			if _, err := ValidateResult(snapshotData, eSnapshot, testLimits()); err != nil {
				t.Fatalf("authorized hyphenated snapshot rejected: %v", err)
			}
		})
	}
}

func TestAmbiguousImageIdentity(t *testing.T) {
	e := testExpected()
	e.FreshDocument = false
	e.AllowedBuckets = []string{"kb", "kb-page"}
	for _, snapshot := range []bool{false, true} {
		data := mutateResult(t, func(r *Result) {
			if !snapshot {
				r.Objects = append(r.Objects, testObject("kb-page", "1.jpg", "other image"))
			}
		})
		if snapshot {
			e.ReadSnapshot = []ObjectRef{{"kb-page", "1.jpg"}}
		}
		if r, err := ValidateResult(data, e, testLimits()); r != nil || err == nil {
			t.Fatal("accepted ambiguous concatenated image identity")
		}
	}
}

func TestOpenPayloadPropertyNames(t *testing.T) {
	// Metadata schemas and source blocks are data, not nested ownership or
	// image capabilities. Preserve both object and JSON-string source blocks.
	properties := `{"tenant_id":"foreign","kb_id":["other"],"doc_id":{"type":"string"},"generation":"metadata version","img_id":{"type":"string"},"display_img_id":"not-an-object-reference"}`
	requestData := mutateRequest(t, func(r *Request) {
		r.Task = bytes.Replace(r.Task, []byte(`"full_settings":true`), []byte(`"full_settings":true,"metadata_schema":{"properties":`+properties+`}`), 1)
	})
	request, err := ValidateRequest(requestData, testExpected(), testLimits())
	if err != nil || !bytes.Equal(request.Task, rawField(requestData, "task")) {
		t.Fatalf("open parser config rejected or changed: %v", err)
	}
	for _, sourceBlocks := range []string{properties, `"{\"doc_id\":\"foreign\",\"img_id\":\"not-a-ref\"}"`} {
		data := bytes.Replace(testResult(), []byte(`{"unknown_field":true}`), []byte(sourceBlocks), 1)
		data = bytes.Replace(data, []byte(`"coordinate":1.2300`), []byte(`"coordinate":1.2300,"metadata":{"properties":`+properties+`},"open_list":[`+properties+`]`), 1)
		r, err := ValidateResult(data, testExpected(), testLimits())
		if err != nil {
			t.Fatal(err)
		}
		var chunks []json.RawMessage
		_ = json.Unmarshal(rawField(data, "chunks"), &chunks)
		if !bytes.Equal(r.Raw, data) || !bytes.Equal(r.Chunks[0], chunks[0]) {
			t.Fatal("open chunk data was rewritten")
		}
	}
}

func TestBoundaryOwnershipFields(t *testing.T) {
	for _, field := range []string{"tenant_id", "kb_id", "doc_id", "generation"} {
		t.Run("request/"+field, func(t *testing.T) {
			data := mutateRequest(t, func(r *Request) {
				var task map[string]json.RawMessage
				_ = json.Unmarshal(r.Task, &task)
				task[field] = json.RawMessage(`"foreign"`)
				r.Task, _ = json.Marshal(task)
			})
			if r, err := ValidateRequest(data, testExpected(), testLimits()); r != nil || err == nil {
				t.Fatal("accepted foreign task ownership with correct envelope")
			}
		})
		t.Run("chunk/"+field, func(t *testing.T) {
			data := mutateResult(t, func(r *Result) {
				var chunk map[string]json.RawMessage
				_ = json.Unmarshal(r.Chunks[0], &chunk)
				chunk[field] = json.RawMessage(`"foreign"`)
				r.Chunks[0], _ = json.Marshal(chunk)
			})
			if r, err := ValidateResult(data, testExpected(), testLimits()); r != nil || err == nil {
				t.Fatal("accepted foreign chunk ownership with correct envelope")
			}
		})
	}
	for _, field := range []string{"id", "doc_id", "kb_id"} {
		t.Run("missing chunk/"+field, func(t *testing.T) {
			data := mutateResult(t, func(r *Result) {
				var chunk map[string]json.RawMessage
				_ = json.Unmarshal(r.Chunks[0], &chunk)
				delete(chunk, field)
				r.Chunks[0], _ = json.Marshal(chunk)
			})
			if r, err := ValidateResult(data, testExpected(), testLimits()); r != nil || err == nil {
				t.Fatal("accepted missing required chunk boundary field")
			}
		})
	}
}

// imageRequest is testRequest with a resolved image slot (T1 design 4.2).
func imageRequest(t *testing.T) []byte {
	t.Helper()
	runtime := "vlm-x"
	return mutateRequest(t, func(r *Request) {
		r.ImageModelConfig = &ChatModelConfig{Ref: "vlm-x@default@OpenRouter", LLMFactory: "OpenRouter", LLMName: "vlm-x",
			ModelType: ImageModelType, APIBase: "http://chat-stub:8080", MaxTokens: 8192, RuntimeModelName: &runtime, Mode: ChatModeStub}
	})
}

// TestRequestImageSlot pins G2 and G3: the parse request's image keys are
// required; a config is the chat slot's shape with model_type vision and never
// beside image_model_unresolvable true; the raw JSON is checked before the
// decode (a null flag, an unknown or missing config key, a null max_tokens).
func TestRequestImageSlot(t *testing.T) {
	e, l := testExpected(), testLimits()
	if !bytes.Contains(testRequest(), []byte(`"image_model_config":null,"image_model_unresolvable":false`)) {
		t.Fatalf("the request struct does not send both keys: %s", testRequest())
	}
	unresolvable := mutateRequest(t, func(r *Request) { r.ImageModelUnresolvable = true })
	for name, good := range map[string][]byte{"none": testRequest(), "resolved": imageRequest(t), "unresolvable": unresolvable,
		"optional keys": bytes.Replace(imageRequest(t), []byte(`"mode":"stub"`), []byte(`"mode":"stub","profile":null,"is_tools":true`), 1)} {
		if r, err := ValidateRequest(good, e, l); err != nil {
			t.Fatalf("%s: %v", name, err)
		} else if name == "resolved" && (r.ImageModelConfig == nil || r.ImageModelConfig.Ref != "vlm-x@default@OpenRouter") {
			t.Fatalf("resolved slot = %+v", r.ImageModelConfig)
		}
	}
	replace := func(data []byte, old, new string) []byte {
		if !bytes.Contains(data, []byte(old)) {
			t.Fatalf("no %q in %s", old, data)
		}
		return bytes.Replace(data, []byte(old), []byte(new), 1)
	}
	for name, bad := range map[string][]byte{
		// G2
		"config beside unresolvable": replace(imageRequest(t), `"image_model_unresolvable":false`, `"image_model_unresolvable":true`),
		"model_type image2text":      replace(imageRequest(t), `"model_type":"vision"`, `"model_type":"image2text"`),
		"model_type chat":            replace(imageRequest(t), `"model_type":"vision"`, `"model_type":"chat"`),
		"config key missing":         replace(testRequest(), `"image_model_config":null,`, ``),
		"flag key missing":           replace(testRequest(), `,"image_model_unresolvable":false`, ``),
		"unknown mode":               replace(imageRequest(t), `"mode":"stub"`, `"mode":"paid"`),
		"empty ref":                  replace(imageRequest(t), `"ref":"vlm-x@default@OpenRouter"`, `"ref":""`),
		"negative max_tokens":        replace(imageRequest(t), `"max_tokens":8192`, `"max_tokens":-1`),
		// G3
		"flag null":            replace(testRequest(), `"image_model_unresolvable":false`, `"image_model_unresolvable":null`),
		"flag string":          replace(testRequest(), `"image_model_unresolvable":false`, `"image_model_unresolvable":"false"`),
		"unknown config key":   replace(imageRequest(t), `"mode":"stub"`, `"mode":"stub","api_key":"k"`),
		"config id":            replace(imageRequest(t), `"mode":"stub"`, `"mode":"stub","id":"m1"`),
		"required key missing": replace(imageRequest(t), `,"max_tokens":8192`, ``),
		"max_tokens null":      replace(imageRequest(t), `"max_tokens":8192`, `"max_tokens":null`),
		"max_tokens fraction":  replace(imageRequest(t), `"max_tokens":8192`, `"max_tokens":8192.5`),
		"config not an object": replace(testRequest(), `"image_model_config":null`, `"image_model_config":[]`),
	} {
		if _, err := ValidateRequest(bad, e, l); err != ErrRequest {
			t.Errorf("%s: err = %v, want ErrRequest", name, err)
		}
	}
}

// TestRequestChatSlot pins P-PARSERS T2 S3: the parse request's
// chat_model_config key is required (null or a config); a config is the chat
// slot's shape with model_type chat, checked on the raw JSON before the decode
// (an unknown nested key, a missing key, a null max_tokens).
func TestRequestChatSlot(t *testing.T) {
	e, l := testExpected(), testLimits()
	if !bytes.Contains(testRequest(), []byte(`"chat_model_config":null`)) {
		t.Fatalf("the request struct does not send the key: %s", testRequest())
	}
	runtime := "chat-x"
	chat := mutateRequest(t, func(r *Request) {
		r.ChatModelConfig = &ChatModelConfig{Ref: "chat-x@default@OpenRouter", LLMFactory: "OpenRouter", LLMName: "chat-x",
			ModelType: ChatModelType, APIBase: "http://chat-stub:8080", MaxTokens: 8192, RuntimeModelName: &runtime, Mode: ChatModeStub}
	})
	if r, err := ValidateRequest(chat, e, l); err != nil || r.ChatModelConfig == nil || r.ChatModelConfig.Ref != "chat-x@default@OpenRouter" {
		t.Fatalf("chat slot: %+v, %v", r, err)
	}
	replace := func(data []byte, old, new string) []byte {
		if !bytes.Contains(data, []byte(old)) {
			t.Fatalf("no %q in %s", old, data)
		}
		return bytes.Replace(data, []byte(old), []byte(new), 1)
	}
	for name, bad := range map[string][]byte{
		"key missing":          replace(testRequest(), `,"chat_model_config":null`, ``),
		"unknown nested key":   replace(chat, `"mode":"stub"`, `"mode":"stub","api_key":"k"`),
		"config id":            replace(chat, `"mode":"stub"`, `"mode":"stub","id":"m1"`),
		"model_type vision":    replace(chat, `"model_type":"chat"`, `"model_type":"vision"`),
		"required key missing": replace(chat, `,"max_tokens":8192`, ``),
		"max_tokens null":      replace(chat, `"max_tokens":8192`, `"max_tokens":null`),
		"unknown mode":         replace(chat, `"mode":"stub"`, `"mode":"paid"`),
		"config not an object": replace(testRequest(), `"chat_model_config":null`, `"chat_model_config":[]`),
	} {
		if _, err := ValidateRequest(bad, e, l); err != ErrRequest {
			t.Errorf("%s: err = %v, want ErrRequest", name, err)
		}
	}
}

// TestResultAdmitsTheExtrasChunkKeys pins P-PARSERS T2 W9 (the result
// reader's half): a chunk carrying the extras' keys (important_kwd,
// important_tks, question_kwd, question_tks) is admitted and kept as written;
// the reader holds no payload key allow-list.
func TestResultAdmitsTheExtrasChunkKeys(t *testing.T) {
	extras := `"important_kwd":["kw-a","kw-b"],"important_tks":"kw a kw b","question_kwd":["Q-1?","Q-2?"],"question_tks":"q 1 q 2",`
	data := bytes.Replace(testResult(), []byte(`"content_with_weight"`), []byte(extras+`"content_with_weight"`), 1)
	r, err := ValidateResult(data, testExpected(), testLimits())
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Contains(r.Chunks[0], []byte(extras)) {
		t.Fatalf("chunk changed: %s", r.Chunks[0])
	}
}

// TestResultExtrasFailures pins the reader of U12's extras_failures
// (P-PARSERS T2, a lab addition): exactly the three counts, each an integer
// from 0 to the result's chunk count; absent stays absent.
func TestResultExtrasFailures(t *testing.T) {
	with := func(failures string) []byte {
		return append([]byte(`{"extras_failures":`+failures+`,`), testResult()[1:]...)
	}
	r, err := ValidateResult(with(`{"keywords":1,"questions":0,"metadata":1}`), testExpected(), testLimits())
	if err != nil || r.ExtrasFailures == nil || *r.ExtrasFailures != (ExtrasFailures{Keywords: 1, Metadata: 1}) {
		t.Fatalf("valid counts: %+v, %v", r, err)
	}
	for name, failures := range map[string]string{
		"missing key": `{"keywords":0,"questions":0}`, "extra key": `{"keywords":0,"questions":0,"metadata":0,"tags":0}`,
		"negative": `{"keywords":-1,"questions":0,"metadata":0}`, "over the chunks": `{"keywords":2,"questions":0,"metadata":0}`,
		"fraction": `{"keywords":1.0,"questions":0,"metadata":0}`, "bool": `{"keywords":true,"questions":0,"metadata":0}`,
		"null": `null`, "array": `[]`,
	} {
		if _, err := ValidateResult(with(failures), testExpected(), testLimits()); err == nil {
			t.Errorf("%s: admitted", name)
		}
	}
}
