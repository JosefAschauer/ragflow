//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package document

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"ragflow/internal/service"
	"reflect"
	"regexp"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/forkprofile"
	"ragflow/internal/ingestion/forkrun"

	"gorm.io/gorm"
)

// DocumentService document service
type DocumentService struct {
	documentDAO         *dao.DocumentDAO
	kbDAO               *dao.KnowledgebaseDAO
	ingestionTaskDAO    *dao.IngestionTaskDAO
	ingestionTaskLogDAO *dao.IngestionTaskLogDAO
	ingestionTaskSvc    *service.IngestionTaskService
	docEngine           engine.DocEngine
	metadataSvc         *service.MetadataService
	taskDAO             *dao.TaskDAO
	file2DocumentDAO    *dao.File2DocumentDAO
	fileDAO             *dao.FileDAO
	api4ConvDAO         *dao.API4ConversationDAO
	purgeTaskState      func(context.Context, string) error
	metadataLock        metadataLockFunc // nil: Kvrocks lock
	// afterForkApplyPreflight runs inside the fork apply's transaction
	// between its fork-row preflight and its grant re-check and row writes
	// (tests only).
	afterForkApplyPreflight func(tx *gorm.DB)
}

// NewDocumentService create document service
func NewDocumentService() *DocumentService {
	publisher := service.NewMessageQueueTaskPublisher()
	ingestionTaskSvc := service.NewIngestionTaskService()
	ingestionTaskSvc.SetTaskPublisher(publisher)
	return &DocumentService{
		documentDAO:         dao.NewDocumentDAO(),
		ingestionTaskDAO:    dao.NewIngestionTaskDAO(),
		ingestionTaskLogDAO: dao.NewIngestionTaskLogDAO(),
		ingestionTaskSvc:    ingestionTaskSvc,
		kbDAO:               dao.NewKnowledgebaseDAO(),
		docEngine:           engine.Get(),
		metadataSvc:         service.NewMetadataService(),
		taskDAO:             dao.NewTaskDAO(),
		file2DocumentDAO:    dao.NewFile2DocumentDAO(),
		fileDAO:             dao.NewFileDAO(),
		api4ConvDAO:         dao.NewAPI4ConversationDAO(),
	}
}

// compileStoreOf derives the engine compile-side passes (the variant read, the
// compiled and generated deletes) address from the service's engine: on the
// lab's qdrant router, the view whose dataset verbs reach the dataset's own
// ChunkStore collection; any other engine as is. Tests replace it.
var compileStoreOf = func(e engine.DocEngine) engine.DocEngine { return engine.CompileStore(e) }

// compileStore is the engine of the compile-side passes; nil exactly when
// docEngine is nil.
func (s *DocumentService) compileStore() engine.DocEngine { return compileStoreOf(s.docEngine) }

// sameEngine reports whether two engine handles are one store. Handles that
// cannot be compared count as the same: engine.CompileStore returns a new handle
// only for the router, which is a pointer, so an uncomparable handle was
// returned unchanged. reflect.Value.Comparable checks the dynamic types, where
// a == on an interface holding an uncomparable value panics.
func sameEngine(a, b engine.DocEngine) bool {
	if !reflect.ValueOf(a).Comparable() || !reflect.ValueOf(b).Comparable() {
		return true
	}
	return a == b
}

// documentRowStores returns the stores the document service's row passes of one
// dataset run on, the dataset's router first: the router alone when it is its
// own compile store (any engine but the lab's router), the compile store alone
// for a dataset without a fork profile (the router addresses the same
// collection), and both for a fork-profile dataset, whose source rows sit in
// the fork store and whose compiled rows sit in the compile store. The profile
// is read only when the two handles differ. A nil engine has no stores.
func (s *DocumentService) documentRowStores(ctx context.Context, datasetID string) ([]engine.DocEngine, error) {
	if s.docEngine == nil {
		return nil, nil
	}
	compile := s.compileStore()
	if sameEngine(compile, s.docEngine) {
		return []engine.DocEngine{s.docEngine}, nil
	}
	profile, err := forkprofile.Of(ctx, dao.DB, datasetID)
	if err != nil {
		return nil, fmt.Errorf("read the fork profile of dataset %s: %w", datasetID, err)
	}
	if profile == nil {
		return []engine.DocEngine{compile}, nil
	}
	return []engine.DocEngine{s.docEngine, compile}, nil
}

// UpdateDocumentRequest update document request
type UpdateDocumentRequest struct {
	Name        *string  `json:"name"`
	TokenNum    *int64   `json:"token_num"`
	ChunkNum    *int64   `json:"chunk_num"`
	Progress    *float64 `json:"progress"`
	ProgressMsg *string  `json:"progress_msg"`
}

// DocumentResponse document response
type DocumentResponse struct {
	ID                      string                      `json:"id"`
	Name                    *string                     `json:"name,omitempty"`
	KbID                    string                      `json:"kb_id"`
	ParserID                string                      `json:"parser_id"`
	PipelineID              *string                     `json:"pipeline_id,omitempty"`
	PipelineVersionID       *string                     `json:"pipeline_version_id,omitempty"`
	PipelineVersionOutdated bool                        `json:"pipeline_version_outdated"`
	Type                    string                      `json:"type"`
	SourceType              string                      `json:"source_type"`
	CreatedBy               string                      `json:"created_by"`
	Location                *string                     `json:"location,omitempty"`
	Size                    int64                       `json:"size"`
	TokenNum                int64                       `json:"token_num"`
	ChunkNum                int64                       `json:"chunk_num"`
	Progress                float64                     `json:"progress"`
	ProgressMsg             *string                     `json:"progress_msg,omitempty"`
	LatestIngestionEvent    *service.IngestionEventItem `json:"latest_ingestion_event,omitempty"`
	ProcessBeginAt          *time.Time                  `json:"process_begin_at,omitempty"`
	ProcessDuration         float64                     `json:"process_duration"`
	Suffix                  string                      `json:"suffix"`
	// RestoredVersion is the dataset version the content was replayed from, null
	// for content a parse produced. Read with ChunkNum it says whether the
	// restore brought chunks back.
	RestoredVersion *int64  `json:"restored_version,omitempty"`
	IngestionStatus string  `json:"ingestion_status"`
	Status          *string `json:"status,omitempty"`
	CreatedAt       string  `json:"created_at"`
	UpdatedAt       string  `json:"updated_at"`
}

type ThumbnailResponse struct {
	ID        string  `json:"id"`
	Thumbnail *string `json:"thumbnail,omitempty"`
	KbID      string  `json:"kb_id"`
}

const imgBase64Prefix = "data:image/png;base64,"

type ArtifactResponse struct {
	Data            []byte
	ContentType     string
	SafeFilename    string
	ForceAttachment bool
}

type UpdateDatasetDocumentRequest struct {
	Name     *string `json:"name"`
	ParserID *string `json:"parser_id"`
	// ChunkMethod is the public alias for parser_id (Python UpdateDocumentReq).
	ChunkMethod  *string        `json:"chunk_method"`
	ChunkCount   *int64         `json:"chunk_count"`
	TokenCount   *int64         `json:"token_count"`
	PipelineID   *string        `json:"pipeline_id"`
	Enabled      *int           `json:"enabled"`
	Progress     *float64       `json:"progress"`
	ParserConfig map[string]any `json:"parser_config"`
	// ParserConfigDefaults is what the settings panel started from for the
	// parser_config it submits. The state's diff is computed on write, so this is
	// only read then - it is never stored; a caller with no form sends none and
	// the template stands in.
	ParserConfigDefaults map[string]any `json:"parser_config_defaults,omitempty"`
	MetaFields           map[string]any `json:"meta_fields"`
	// PipelineVersionID pins the document to a specific dataflow canvas version
	// (design section 5/C2). Empty/omitted means the latest version is used.
	PipelineVersionID *string `json:"pipeline_version_id,omitempty"`
	// ParseType indicates pipeline selection mode: 1 = BuiltIn (parser_id),
	// 2 = Pipeline (pipeline_id). nil means unspecified.
	ParseType *int `json:"parse_type,omitempty"`
	// inputs holds each field's JSON text when the request was decoded from
	// JSON (UnmarshalJSON): the validation messages render it.
	inputs map[string]json.RawMessage
	// typeErrors names the UpdateDocumentReq fields whose JSON value has the
	// wrong type (UnmarshalJSON); fieldErrors reports them.
	typeErrors map[string]bool
}

type UpdateDatasetDocumentResponse struct {
	ID                   string                      `json:"id"`
	Thumbnail            *string                     `json:"thumbnail,omitempty"`
	DatasetID            string                      `json:"dataset_id"`
	ParserID             string                      `json:"parser_id"`
	PipelineID           *string                     `json:"pipeline_id,omitempty"`
	PipelineVersionID    *string                     `json:"pipeline_version_id,omitempty"`
	ParserConfig         map[string]interface{}      `json:"parser_config"`
	SourceType           string                      `json:"source_type"`
	Type                 string                      `json:"type"`
	CreatedBy            string                      `json:"created_by"`
	Name                 *string                     `json:"name,omitempty"`
	Location             *string                     `json:"location,omitempty"`
	Size                 int64                       `json:"size"`
	TokenCount           int64                       `json:"token_count"`
	ChunkCount           int64                       `json:"chunk_count"`
	Progress             float64                     `json:"progress"`
	ProgressMsg          *string                     `json:"progress_msg,omitempty"`
	LatestIngestionEvent *service.IngestionEventItem `json:"latest_ingestion_event,omitempty"`
	ProcessBeginAt       *time.Time                  `json:"process_begin_at,omitempty"`
	ProcessDuration      float64                     `json:"process_duration"`
	ContentHash          *string                     `json:"content_hash,omitempty"`
	MetaFields           map[string]interface{}      `json:"meta_fields,omitempty"`
	Suffix               string                      `json:"suffix"`
	IngestionStatus      string                      `json:"ingestion_status"`
	Status               *string                     `json:"status,omitempty"`
	CreateTime           *int64                      `json:"create_time,omitempty"`
	CreateDate           *time.Time                  `json:"create_date,omitempty"`
	UpdateTime           *int64                      `json:"update_time,omitempty"`
	UpdateDate           *time.Time                  `json:"update_date,omitempty"`
}

var (
	ErrDocumentNotFound        = errors.New("document not found")
	ErrArtifactInvalidFilename = errors.New("invalid filename")
	ErrArtifactInvalidFileType = errors.New("invalid file type")
	ErrArtifactNotFound        = errors.New("artifact not found")

	// ErrPreviewDocumentNotFound covers both "document row missing" and
	// "caller may not read this document" so the preview endpoint cannot be
	// used to probe foreign document IDs. Mirrors the Python preview route.
	ErrPreviewDocumentNotFound = errors.New("document not found")
	// ErrPreviewFileEmpty marks a document whose backing object has zero
	// bytes; the handler maps it to Python's "This file is empty."
	// preview response, so the sentinel text itself is never sent to
	// clients.
	ErrPreviewFileEmpty = errors.New("preview file empty")
	// ErrPreviewNotReady marks a type whose preview artifact has not been
	// generated yet, typically because ingestion is still running or failed.
	ErrPreviewNotReady = errors.New("preview not ready")
)

var artifactForceAttachmentExtensions = map[string]struct{}{
	".htm":   {},
	".html":  {},
	".shtml": {},
	".xht":   {},
	".xhtml": {},
	".xml":   {},
	".mhtml": {},
	".svg":   {},
}
var artifactForceAttachmentContentTypes = map[string]struct{}{
	"text/html":             {},
	"image/svg+xml":         {},
	"application/xhtml+xml": {},
	"text/xml":              {},
	"application/xml":       {},
	"multipart/related":     {},
}

var artifactUnsafeFilenameChars = regexp.MustCompile(`[^\pL\pN_.-]`)

type DocumentPreview struct {
	Data        []byte
	ContentType string
	FileName    string
}

type DownloadDocumentResp struct {
	Data        []byte
	FileName    string
	ContentType string
}

type IngestDocumentRequest struct {
	DocIDs  []string    `json:"doc_ids" binding:"required"`
	Run     interface{} `json:"run" binding:"required"`
	Delete  bool        `json:"delete"`
	ApplyKB bool        `json:"apply_kb"`
	// EnableVisionRAG is the fork's per-document vision toggle, kept raw so a
	// value that is not a boolean answers the fork's own refusal.
	EnableVisionRAG json.RawMessage `json:"enable_vision_rag,omitempty" swaggertype:"boolean"`
}

// StartParseOptions controls StartParseDocuments behavior.
type StartParseOptions struct {
	// ApplyKB scopes the dataset's parser_config (llm_id and the modular
	// metadata object: enabled, metadata, built_in_metadata) onto the document's
	// existing Extractor nodes before parsing. The dataset llm_id only fills
	// Extractor/Compiler nodes whose llm_id is empty; explicit per-node values
	// are preserved and no top-level llm_id is written. When the dataset sets
	// modular metadata it replaces each Extractor node's metadata; when it
	// sets none, each node's metadata is reset to the disabled default
	// ({enabled:false, metadata:[], built_in_metadata:[]}) with no top-level
	// metadata key left behind.
	ApplyKB bool
	// EnableVisionRAG, when set, is written into a fork-profile document's
	// config before parsing (the ingest request's enable_vision_rag).
	EnableVisionRAG *bool
	// RerunWithDelete clears prior chunks/tasks/counters before reparsing.
	RerunWithDelete bool
	// Admission is the request's re-parse token (PrepareForkReparse): the clear
	// of a fork-profile document it admits skips its own admission. Nil admits
	// nothing; the clear then admits the document itself (rebase invariant L32).
	Admission *forkrun.Admission
	// BeforePurge runs inside the clear (RerunWithDelete only), under the fork
	// lease, after the RUNNING/STOPPING refusal, the guard and the admission,
	// before the Wiki dirty revision bump and the first purge or task
	// supersede. An error returns with nothing purged. Nil for every caller
	// but the connector sync.
	BeforePurge func(ctx context.Context) error
	// Publish runs after the clear (when RerunWithDelete) and before the
	// enqueue, under the document's parse lock. An error returns before the
	// enqueue. Nil for every caller but the connector sync.
	Publish func(ctx context.Context) error
	// AfterEnqueue runs after a successful enqueue, still under the document's
	// parse lock, so no other parse start's clear runs between the enqueue and
	// it. Its error is returned with the task enqueued. Nil for every caller
	// but the connector sync, whose hash commit it is (rebase invariant L32).
	AfterEnqueue func(ctx context.Context) error
}

// GetMetadataSummaryRequest request for metadata summary
type GetMetadataSummaryRequest struct {
	KBID   string   `json:"kb_id" binding:"required"`
	DocIDs []string `json:"doc_ids"`
}

// GetMetadataSummaryResponse response for metadata summary
type GetMetadataSummaryResponse struct {
	Summary map[string]interface{} `json:"summary"`
}

// valueInfo holds count and order of first appearance
type valueInfo struct {
	count      int
	firstOrder int
}

// knowledgebaseFolderName is the file-manager folder under each tenant's root
// that holds per-dataset subfolders, mirroring Python KNOWLEDGEBASE_FOLDER_NAME.
const knowledgebaseFolderName = ".knowledgebase"

// MetadataUpdate is one update item: set key to value.
type MetadataUpdate struct {
	Key       string      `json:"key"`
	Value     interface{} `json:"value"`
	Match     interface{} `json:"match,omitempty"`
	ValueType string      `json:"valueType,omitempty"`
}

// MetadataDelete removes a whole key, or a specific value from a list field.
type MetadataDelete struct {
	Key   string      `json:"key"`
	Value interface{} `json:"value,omitempty"`
}

// MetadataSelector selects which documents to target.
type MetadataSelector struct {
	DocumentIDs       []string               `json:"document_ids"`
	MetadataCondition map[string]interface{} `json:"metadata_condition"`
}

// BatchUpdateMetadatasResponse summarises the operation.
type BatchUpdateMetadatasResponse struct {
	Updated     int `json:"updated"`
	MatchedDocs int `json:"matched_docs"`
}

// Blob deletion lives in storage.RemoveBlob: the dataset service reclaims the
// objects of a removed document with the same retry rule, and sharing it keeps the
// two services from importing each other for it.
