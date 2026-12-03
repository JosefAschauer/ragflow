package visioncanonical

import (
	"bytes"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"slices"
	"strconv"
	"strings"
)

func identifier(s string, l Limits) bool {
	return s != "" && len(s) <= l.MaxIdentifierBytes && strings.TrimSpace(s) == s &&
		!strings.ContainsAny(s, "\x00\r\n")
}

// maxSourceNameBytes is the sidecar's source-name bound in UTF-8 bytes.
const maxSourceNameBytes = 255

// sourceName is the sidecar's check_source_name (vision_sidecar/canonical.py):
// 1-255 UTF-8 bytes, no `\`, NUL or control character; `/` separates folder
// segments, none of which is empty, `.` or `..`. The shared cases are
// vision_sidecar/testdata/source_name_cases.json.
func sourceName(s string) bool {
	if s == "" || len(s) > maxSourceNameBytes || strings.Contains(s, `\`) {
		return false
	}
	for _, c := range s {
		if c < 32 {
			return false
		}
	}
	for _, part := range strings.Split(s, "/") {
		if part == "" || part == "." || part == ".." {
			return false
		}
	}
	return true
}

func digest(s string) bool {
	if len(s) != 64 || strings.ToLower(s) != s {
		return false
	}
	_, err := hex.DecodeString(s)
	return err == nil
}

func validExpected(e Expected, l Limits) bool {
	if !l.valid() || !identifier(e.RequestID, l) || !identifier(e.Scope.TenantID, l) ||
		!identifier(e.Scope.KBID, l) || !identifier(e.Scope.DocID, l) ||
		!identifier(e.Scope.Generation, l) || !digest(e.SourceSHA256) ||
		!digest(e.Provenance.ManifestSHA256) || !identifier(e.Provenance.ForkCommit, l) {
		return false
	}
	if e.FreshDocument {
		return len(e.ReadSnapshot) == 0 && len(e.AllowedBuckets) == 0
	}
	if len(e.AllowedBuckets) == 0 {
		return false
	}
	for _, bucket := range e.AllowedBuckets {
		if !identifier(bucket, l) {
			return false
		}
	}
	for _, ref := range e.ReadSnapshot {
		if !identifier(ref.Bucket, l) || !identifier(ref.Key, l) || !allowedBucket(ref.Bucket, e) {
			return false
		}
	}
	return true
}

func allowedBucket(bucket string, e Expected) bool {
	if e.FreshDocument {
		return bucket == e.Scope.KBID
	}
	for _, b := range e.AllowedBuckets {
		if bucket == b {
			return true
		}
	}
	return false
}

func binary(s, hash string, limit int) ([]byte, error) {
	if !digest(hash) {
		return nil, ErrResult
	}
	// The wire form is canonical padded standard base64, with no ignored newline.
	if int64(len(s)) > (int64(limit)+2)/3*4 {
		return nil, ErrLimit
	}
	if strings.ContainsAny(s, "\r\n") {
		return nil, ErrResult
	}
	b, err := base64.StdEncoding.Strict().DecodeString(s)
	if err != nil || base64.StdEncoding.EncodeToString(b) != s {
		return nil, ErrResult
	}
	if len(b) > limit {
		return nil, ErrLimit
	}
	sum := sha256.Sum256(b)
	if hex.EncodeToString(sum[:]) != hash {
		return nil, ErrResult
	}
	return b, nil
}

// ValidateRequest returns nothing on failure. The task remains an open fork
// dictionary; only its top-level ownership fields are read.
func ValidateRequest(data []byte, expected Expected, limits Limits) (*Request, error) {
	if !validExpected(expected, limits) {
		return nil, ErrConfig
	}
	if len(data) > limits.MaxRequestBytes {
		return nil, ErrLimit
	}
	if err := inspectJSON(data, limits); err != nil {
		if err == ErrLimit {
			return nil, err
		}
		return nil, ErrRequest
	}
	if !requestEnvelope(data) ||
		!exactObject(rawField(data, "scope"), "tenant_id", "kb_id", "doc_id", "generation") ||
		!exactObject(rawField(data, "source"), "name", "sha256", "bytes_b64") {
		return nil, ErrRequest
	}
	var r Request
	if json.Unmarshal(data, &r) != nil || r.Schema != Schema || r.Profile != Profile ||
		r.RequestID != expected.RequestID || r.Scope != expected.Scope || r.Source.SHA256 != expected.SourceSHA256 {
		return nil, ErrRequest
	}
	if !sourceName(r.Source.Name) {
		return nil, ErrRequest
	}
	if r.ImageModelConfig != nil && (r.ImageModelUnresolvable || !validSlotField(rawField(data, "image_model_config"), limits, ImageModelType)) {
		return nil, ErrRequest
	}
	if r.ChatModelConfig != nil && !validSlotField(rawField(data, "chat_model_config"), limits, ChatModelType) {
		return nil, ErrRequest
	}
	sourceBytes, err := binary(r.Source.BytesB64, r.Source.SHA256, limits.MaxSourceBytes)
	if err != nil {
		if err == ErrLimit {
			return nil, err
		}
		return nil, ErrRequest
	}
	task, ok := decodeOpen(r.Task)
	if !ok || task["doc_id"] != r.Scope.DocID || task["tenant_id"] != r.Scope.TenantID ||
		task["kb_id"] != r.Scope.KBID || task["name"] != r.Source.Name || !checkScope(task, r.Scope) {
		return nil, ErrRequest
	}
	if size, present := task["size"]; present {
		n, ok := size.(json.Number)
		if !ok {
			return nil, ErrRequest
		}
		length, err := strconv.ParseInt(string(n), 10, 64)
		if err != nil || length != int64(len(sourceBytes)) {
			return nil, ErrRequest
		}
	}
	return &r, nil
}

// requestFields are the parse request's keys: all required, only
// image_model_config and chat_model_config may be null.
var requestFields = []string{"schema", "request_id", "scope", "profile", "source", "task", "image_model_config",
	"image_model_unresolvable", "chat_model_config"}

// requestEnvelope checks the request's keys on the raw JSON, as the sidecar's
// read_request does: exactly requestFields, none null but the image config, and
// image_model_unresolvable the literal true or false (a struct decode would
// turn null into false).
func requestEnvelope(data []byte) bool {
	var m map[string]json.RawMessage
	if json.Unmarshal(data, &m) != nil || !hasExactly(m, requestFields...) {
		return false
	}
	for _, field := range requestFields[:6] {
		if isNull(m[field]) {
			return false
		}
	}
	flag := string(bytes.TrimSpace(m["image_model_unresolvable"]))
	return flag == "true" || flag == "false"
}

var (
	slotModelRequired = []string{"ref", "llm_factory", "llm_name", "model_type", "api_base", "max_tokens", "mode"}
	slotModelOptional = []string{"profile", "runtime_model_name", "is_tools"}
)

// validSlotField is the sidecar's shape check of a non-null parse-request model
// slot (read_image_slot for image_model_config with model_type vision,
// read_chat_slot for chat_model_config with model_type chat), on the raw JSON
// first (a struct decode drops unknown keys and reads a null max_tokens as 0):
// every required key, no key outside the required and optional sets,
// max_tokens a JSON integer; then the decoded config passes the chat slot's
// field check with the slot's model type.
func validSlotField(raw json.RawMessage, l Limits, modelType string) bool {
	var m map[string]json.RawMessage
	if json.Unmarshal(raw, &m) != nil || m == nil {
		return false
	}
	for _, key := range slotModelRequired {
		if _, ok := m[key]; !ok {
			return false
		}
	}
	for key := range m {
		if !slices.Contains(slotModelRequired, key) && !slices.Contains(slotModelOptional, key) {
			return false
		}
	}
	if _, err := strconv.ParseInt(string(bytes.TrimSpace(m["max_tokens"])), 10, 64); err != nil {
		return false
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var config ChatModelConfig
	if decoder.Decode(&config) != nil || config.ModelType != modelType {
		return false
	}
	config.ModelType = ChatModelType
	return validChatField(&config, l)
}

// metadataWriters are the fork's metadata writers in the order a range calls
// them.
var metadataWriters = []string{"outline", "extracted", "built_in"}

// validMetadataWrites is the shape of document_metadata_writes (design 4.3): an
// array of 1 to 3 objects, known writers in order without repeats, each
// exactly {writer, meta} with meta an object, plus schema, an object, exactly
// for extracted.
func validMetadataWrites(raw json.RawMessage) bool {
	var writes []json.RawMessage
	if json.Unmarshal(raw, &writes) != nil || len(writes) < 1 || len(writes) > len(metadataWriters) {
		return false
	}
	next := 0
	for _, write := range writes {
		var m map[string]json.RawMessage
		if json.Unmarshal(write, &m) != nil {
			return false
		}
		var writer string
		if json.Unmarshal(m["writer"], &writer) != nil {
			return false
		}
		position := slices.Index(metadataWriters, writer)
		if position < next {
			return false
		}
		next = position + 1
		keys := []string{"writer", "meta"}
		if writer == "extracted" {
			keys = append(keys, "schema")
		}
		if !hasExactly(m, keys...) {
			return false
		}
		for _, key := range keys[1:] {
			if _, ok := decodeOpen(m[key]); !ok {
				return false
			}
		}
	}
	return true
}

// ValidateResult validates the entire batch before returning it. Chunks retain
// their exact raw JSON spans; conditional geometry and source blocks are neither
// required nor rewritten. Identical object duplicates are preserved in order.
func ValidateResult(data []byte, expected Expected, limits Limits) (*Result, error) {
	if !validExpected(expected, limits) {
		return nil, ErrConfig
	}
	if len(data) > limits.MaxResultBytes {
		return nil, ErrLimit
	}
	if err := inspectJSON(data, limits); err != nil {
		return nil, err
	}
	resultFields := []string{"schema", "request_id", "scope", "profile", "source_sha256", "provenance", "chunks", "objects"}
	if failures := rawField(data, "extras_failures"); failures != nil {
		resultFields = append(resultFields, "extras_failures")
		if !exactObject(failures, "keywords", "questions", "metadata") {
			return nil, ErrResult
		}
	}
	if writes := rawField(data, "document_metadata_writes"); writes != nil {
		resultFields = append(resultFields, "document_metadata_writes")
		if !validMetadataWrites(writes) {
			return nil, ErrResult
		}
	}
	executed := rawField(data, "executed")
	if executed != nil {
		resultFields = append(resultFields, "executed")
		if !validExecuted(executed) {
			return nil, ErrResult
		}
	}
	if !exactObject(data, resultFields...) ||
		!exactObject(rawField(data, "scope"), "tenant_id", "kb_id", "doc_id", "generation") ||
		!exactObject(rawField(data, "provenance"), "fork_commit", "manifest_sha256") {
		return nil, ErrResult
	}
	var r Result
	if json.Unmarshal(data, &r) != nil || r.Schema != Schema || r.Profile != Profile ||
		r.RequestID != expected.RequestID || r.Scope != expected.Scope ||
		r.SourceSHA256 != expected.SourceSHA256 || r.Provenance != expected.Provenance ||
		r.Chunks == nil || r.Objects == nil {
		return nil, ErrResult
	}
	if len(r.Chunks) > limits.MaxChunks || len(r.Objects) > limits.MaxObjects {
		return nil, ErrLimit
	}
	if f := r.ExtrasFailures; f != nil {
		// One model call per chunk and extra: each count is a chunk count.
		for _, count := range []int{f.Keywords, f.Questions, f.Metadata} {
			if count < 0 || count > len(r.Chunks) {
				return nil, ErrResult
			}
		}
	}
	var rawObjects []json.RawMessage
	_ = json.Unmarshal(rawField(data, "objects"), &rawObjects)
	objects := make(map[ObjectRef]Object)
	var total int64
	for i, o := range r.Objects {
		if !exactObject(rawObjects[i], "bucket", "key", "bytes_b64", "sha256", "size") ||
			!identifier(o.Bucket, limits) || !identifier(o.Key, limits) || !allowedBucket(o.Bucket, expected) ||
			o.Size < 0 || o.Size > int64(limits.MaxObjectBytes) {
			return nil, ErrResult
		}
		b, err := binary(o.BytesB64, o.SHA256, limits.MaxObjectBytes)
		if err != nil {
			return nil, err
		}
		if int64(len(b)) != o.Size {
			return nil, ErrResult
		}
		if o.Size > limits.MaxTotalObjectBytes-total {
			return nil, ErrLimit
		}
		total += o.Size
		ref := ObjectRef{o.Bucket, o.Key}
		if prev, ok := objects[ref]; ok && prev != o {
			return nil, ErrResult
		}
		objects[ref] = o
	}
	refs := make(map[ObjectRef]bool)
	for ref := range objects {
		refs[ref] = true
	}
	for _, ref := range expected.ReadSnapshot {
		refs[ref] = true
	}
	// Resolve the original concatenated image name from complete authorized
	// identities. Neither bucket nor key has a delimiter restriction.
	imageRefs := make(map[string]ObjectRef, len(refs))
	for ref := range refs {
		name := ref.Bucket + "-" + ref.Key
		if previous, exists := imageRefs[name]; exists && previous != ref {
			return nil, ErrResult
		}
		imageRefs[name] = ref
	}
	ids := make(map[string]bool)
	for _, raw := range r.Chunks {
		chunk, ok := decodeOpen(raw)
		if !ok {
			return nil, ErrResult
		}
		id, ok := chunk["id"].(string)
		_, contentOK := chunk["content_with_weight"].(string)
		if !ok || !contentOK || !identifier(id, limits) || ids[id] || chunk["doc_id"] != expected.Scope.DocID ||
			!matchesKB(chunk["kb_id"], expected.Scope.KBID) || !checkScope(chunk, expected.Scope) ||
			!checkImages(chunk, imageRefs) || delimiterChild(chunk) {
			return nil, ErrResult
		}
		ids[id] = true
	}
	// RawMessage aliases fresh decoder-owned memory, never the caller's buffer.
	r.Raw = append(json.RawMessage(nil), data...)
	return &r, nil
}

// maxProgramBytes bounds one recorded program path; the processor enforces the same bound.
const maxProgramBytes = 4096

// validExecuted accepts a nonempty array of {program, count} records with
// distinct nonempty programs and positive counts.
func validExecuted(raw json.RawMessage) bool {
	var records []json.RawMessage
	if json.Unmarshal(raw, &records) != nil || len(records) == 0 {
		return false
	}
	seen := make(map[string]bool, len(records))
	for _, record := range records {
		var e Execution
		if !exactObject(record, "program", "count") || json.Unmarshal(record, &e) != nil ||
			e.Program == "" || len(e.Program) > maxProgramBytes || strings.ContainsRune(e.Program, 0) ||
			e.Count <= 0 || seen[e.Program] {
			return false
		}
		seen[e.Program] = true
	}
	return true
}

// delimiterChild reports a row from upstream delimiter parent/child chunking (a
// non-empty effective children_delimiter). The fork builds its hidden parent
// rows after parsing; that construction is not ported, so such rows fail closed
// rather than being written without their parents.
func delimiterChild(chunk map[string]any) bool {
	_, mom := chunk["mom"]
	_, weighted := chunk["mom_with_weight"]
	return mom || weighted
}

func matchesKB(v any, kb string) bool {
	if s, ok := v.(string); ok {
		return s == kb
	}
	if list, ok := v.([]any); ok {
		return len(list) == 1 && list[0] == kb
	}
	return false
}

// checkScope reads only task/chunk boundary fields. Arbitrary nested property
// names in parser_config, metadata or source blocks are not ownership claims.
func checkScope(value map[string]any, scope Scope) bool {
	for key, child := range value {
		switch key {
		case "tenant_id":
			if child != scope.TenantID {
				return false
			}
		case "doc_id":
			if child != scope.DocID {
				return false
			}
		case "kb_id":
			if !matchesKB(child, scope.KBID) {
				return false
			}
		case "generation":
			if child != scope.Generation {
				return false
			}
		}
	}
	return true
}

// checkImages recognizes only the canonical chunk's top-level img_id and
// display_img_id. Open nested data is preserved, not interpreted as object refs.
func checkImages(value map[string]any, refs map[string]ObjectRef) bool {
	for _, key := range []string{"img_id", "display_img_id"} {
		child := value[key]
		if child == nil {
			continue
		}
		id, ok := child.(string)
		if !ok {
			return false
		}
		if id != "" {
			if _, exists := refs[id]; !exists {
				return false
			}
		}
	}
	return true
}
