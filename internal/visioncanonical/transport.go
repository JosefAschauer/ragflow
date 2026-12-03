// Package visioncanonical validates the fork canonical computation transport.
// It performs no datastore writes and does not authorize requests itself.
package visioncanonical

import (
	"encoding/json"
	"errors"
	"time"
)

const (
	Schema  = "fork-canonical.v2"
	Profile = "fork-python-v1"
)

// Errors deliberately contain no untrusted input, process output or paths.
var (
	ErrConfig  = errors.New("canonical transport: invalid trusted configuration")
	ErrRequest = errors.New("canonical transport: invalid request")
	ErrResult  = errors.New("canonical transport: invalid result")
	ErrLimit   = errors.New("canonical transport: resource limit exceeded")
	ErrProcess = errors.New("canonical transport: processor failed")
)

type Scope struct {
	TenantID   string `json:"tenant_id"`
	KBID       string `json:"kb_id"`
	DocID      string `json:"doc_id"`
	Generation string `json:"generation"`
}

type Source struct {
	Name     string `json:"name"`
	SHA256   string `json:"sha256"`
	BytesB64 string `json:"bytes_b64"`
}

// Request is the parse request. ImageModelConfig is the tenant's image model
// for figure description as Go resolved it (model_type vision, no credential;
// nil when the document describes no figure or the default is unresolvable), and
// ImageModelUnresolvable marks a default the fork's resolver raises on: the
// sidecar then skips the descriptions as the fork does. ChatModelConfig is the
// chat model of the LLM chunk extras (keywords, questions, metadata) as Go
// resolved the document's effective id (model_type chat, no credential; nil when
// the document runs none). Every key is always sent.
type Request struct {
	Schema                 string           `json:"schema"`
	RequestID              string           `json:"request_id"`
	Scope                  Scope            `json:"scope"`
	Profile                string           `json:"profile"`
	Source                 Source           `json:"source"`
	Task                   json.RawMessage  `json:"task"`
	ImageModelConfig       *ChatModelConfig `json:"image_model_config"`
	ImageModelUnresolvable bool             `json:"image_model_unresolvable"`
	ChatModelConfig        *ChatModelConfig `json:"chat_model_config"`
}

type Provenance struct {
	ForkCommit     string `json:"fork_commit"`
	ManifestSHA256 string `json:"manifest_sha256"`
}

type Object struct {
	Bucket   string `json:"bucket"`
	Key      string `json:"key"`
	BytesB64 string `json:"bytes_b64"`
	SHA256   string `json:"sha256"`
	Size     int64  `json:"size"`
}

type ObjectRef struct{ Bucket, Key string }

type Execution struct {
	Program string `json:"program"`
	Count   int64  `json:"count"`
}

// ExtrasFailures is a parse result's extras_failures: per chat extra, a chunk
// count.
type ExtrasFailures struct {
	Keywords  int `json:"keywords"`
	Questions int `json:"questions"`
	Metadata  int `json:"metadata"`
}

type Result struct {
	Schema       string            `json:"schema"`
	RequestID    string            `json:"request_id"`
	Scope        Scope             `json:"scope"`
	Profile      string            `json:"profile"`
	SourceSHA256 string            `json:"source_sha256"`
	Provenance   Provenance        `json:"provenance"`
	Chunks       []json.RawMessage `json:"chunks"`
	Objects      []Object          `json:"objects"`
	// DocumentMetadataWrites are the fork's document-metadata writes of the
	// range in call order (P-PARSERS T2 design 4.3): each {writer, meta} with
	// writer outline, extracted (with its schema) or built_in, at most once
	// each, in that order. The run replays them with the fork's rule per writer
	// (forkrun.ReplayMetadata); they are not interpreted here. Nil when the
	// fork wrote no metadata.
	DocumentMetadataWrites []json.RawMessage `json:"document_metadata_writes,omitempty"`
	// ExtrasFailures counts, per chat extra, the chunks whose model call ended
	// in the chat client's error text (P-PARSERS T2 U12, a lab addition): the
	// fork skips those chunks silently; the run names the count in the range's
	// canonical step message. Nil when the range ran no chat extra.
	ExtrasFailures *ExtrasFailures `json:"extras_failures,omitempty"`
	// Executed is the processor's inventory of external programs it ran
	// (operator decision 2026-10-03: allowed and recorded inside the isolated
	// container). Audit data only; nil when none ran.
	Executed []Execution `json:"executed,omitempty"`
	// Raw retains the complete validated wire response for exact handoff.
	Raw json.RawMessage `json:"-"`
}

// Expected must come from the trusted coordinator, independently of transport
// data. Snapshot objects and buckets must already be authorized for this scope.
// FreshDocument forbids snapshots and restricts object buckets to Scope.KBID.
type Expected struct {
	RequestID      string
	Scope          Scope
	SourceSHA256   string
	Provenance     Provenance
	FreshDocument  bool
	AllowedBuckets []string
	ReadSnapshot   []ObjectRef
}

// Limits has no defaults: every bound must be positive. Limits reject excess
// data; they never truncate a successful result.
type Limits struct {
	MaxRequestBytes     int
	MaxResultBytes      int
	MaxSourceBytes      int
	MaxObjectBytes      int
	MaxTotalObjectBytes int64
	MaxChunks           int
	MaxObjects          int
	MaxIdentifierBytes  int
	MaxJSONDepth        int
	MaxNumberBytes      int
	MaxStderrBytes      int
	Timeout             time.Duration
}

func (l Limits) valid() bool {
	return l.MaxRequestBytes > 0 && l.MaxResultBytes > 0 && l.MaxSourceBytes > 0 &&
		l.MaxObjectBytes > 0 && l.MaxTotalObjectBytes > 0 && l.MaxChunks > 0 &&
		l.MaxObjects > 0 && l.MaxIdentifierBytes > 0 && l.MaxJSONDepth > 0 &&
		l.MaxNumberBytes > 0 && l.MaxStderrBytes > 0 && l.Timeout > 0
}
