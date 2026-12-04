package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"strconv"
	"strings"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"
)

// AdmitBudget bounds one re-parse request's whole admission: every dataset's
// worker call, model lookup and source stat share one deadline, set before the
// first of them (rebase invariant L32). Tests replace it.
var AdmitBudget = 60 * time.Second

// ErrAdmissionNotConfigured refuses a fork-profile re-parse in a process that
// has no admission worker pool (fork_sidecar.admit absent or workers 0, and the
// syncer, which has none by design). It wraps ErrNotAdmitted: the request is
// refused by name and nothing changes.
var ErrAdmissionNotConfigured error = admissionNotConfigured{}

type admissionNotConfigured struct{}

func (admissionNotConfigured) Error() string {
	return "fork profile: re-parse admission is not configured in this process (fork_sidecar.admit); " +
		"a re-parse of a fork-profile document is refused"
}

func (admissionNotConfigured) Unwrap() error { return ErrNotAdmitted }

// Admitter judges one dataset's documents with the fork's own predicates
// (fork-admit.v1: admission() and toc_requested(), the functions plan mode
// calls).
type Admitter interface {
	Admit(ctx context.Context, req visioncanonical.AdmitRequest) (*visioncanonical.AdmitResult, error)
}

// PoolAdmitter is the production Admitter: the admission worker pool.
// Timeout bounds one frame's call, queue wait included
// (fork_sidecar.admit.timeout); the request's AdmitBudget deadline still
// applies when it is earlier. Zero leaves only that deadline.
type PoolAdmitter struct {
	Pool    visioncanonical.AdmitCaller
	Timeout time.Duration
}

func (a PoolAdmitter) Admit(ctx context.Context, req visioncanonical.AdmitRequest) (*visioncanonical.AdmitResult, error) {
	if a.Pool == nil {
		return nil, errors.New("fork profile: no admission worker pool")
	}
	if a.Timeout > 0 {
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(ctx, a.Timeout)
		defer cancel()
	}
	return visioncanonical.CallAdmit(ctx, a.Pool, req)
}

// AdmissionStore is what an admission reads of the fork's records: the
// dataset's profile and the document's fork_document_config (SQLStore).
type AdmissionStore interface {
	Profile(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, error)
	DocumentConfig(ctx context.Context, docID string) (*entity.ForkDocumentConfig, error)
	TenantDefaults(ctx context.Context, tenantID string) (*entity.UserTenant, error)
}

// Admissions is what a re-parse request needs to admit fork-profile
// documents: the worker, the fork's records, the source objects (Objects
// must report sizes, storage.ObjectSizer) at the address the run reads, the
// models, and the lab's chat and image modes and stub endpoint (as Runner's).
type Admissions struct {
	Admitter      Admitter
	Store         AdmissionStore
	Objects       storage.Storage
	SourceAddress func(ctx context.Context, doc *entity.Document) (bucket, name string, err error)
	Models        Models
	ChatMode      string
	ImageMode     string
	ChatStubURL   string
}

// Admitters returns the configured Admissions. The default, used by every
// process that does not set it (the syncer, an API without fork_sidecar.admit),
// refuses with ErrAdmissionNotConfigured. Tests replace it.
var Admitters = func() (*Admissions, error) { return nil, ErrAdmissionNotConfigured }

// Admission is the token of a request's admitted documents, built only by
// AdmitDocuments (and Merge). A clear reads it to skip its own admission.
type Admission struct {
	admitted map[string]bool
}

// Admits reports whether the token admitted docID; a nil token admits nothing.
func (a *Admission) Admits(docID string) bool {
	return a != nil && a.admitted[docID]
}

// Merge returns a token admitting the documents of a and of b.
func (a *Admission) Merge(b *Admission) *Admission {
	merged := &Admission{admitted: map[string]bool{}}
	for _, token := range []*Admission{a, b} {
		if token == nil {
			continue
		}
		for docID := range token.admitted {
			merged.admitted[docID] = true
		}
	}
	return merged
}

// RefusalError names every refused document of a request with its reasons. It
// wraps ErrNotAdmitted.
type RefusalError struct {
	reasons []string
}

func (e *RefusalError) Error() string { return strings.Join(e.reasons, "; ") }

func (e *RefusalError) Unwrap() error { return ErrNotAdmitted }

// JoinRefusals combines the refusals of several datasets of one request into
// one RefusalError, in order; nil when there is none.
func JoinRefusals(refusals []*RefusalError) error {
	var reasons []string
	for _, refusal := range refusals {
		if refusal != nil {
			reasons = append(reasons, refusal.reasons...)
		}
	}
	if len(reasons) == 0 {
		return nil
	}
	return &RefusalError{reasons: reasons}
}

// refuseCustomPipeline refuses a document that selects a custom (canvas)
// pipeline: a fork-profile dataset parses with the fork's own code only (rebase
// invariant L19). The pipeline id is trimmed as the task context resolves it.
func refuseCustomPipeline(doc *entity.Document) error {
	if doc != nil && doc.PipelineID != nil && strings.TrimSpace(*doc.PipelineID) != "" {
		return fmt.Errorf("%w: custom pipelines are refused in fork-profile datasets", ErrNotAdmitted)
	}
	return nil
}

// AdmitDocuments decides, before anything is purged, whether docs (all of
// dataset kb) may be re-parsed: per document the custom-pipeline refusal, then
// one worker call with the plan's own records (no source), then for every
// judged and admitted document the model checks the run makes (admitModels)
// and a stat of the source object the run will read. Every refusal is
// collected into one RefusalError that names each document; any other failure
// (pool, deadline, records, storage) is returned as itself. Either way nothing
// has changed.
func AdmitDocuments(ctx context.Context, kb *entity.Knowledgebase, tenant *entity.Tenant, docs []*entity.Document) (*Admission, error) {
	return AdmitDocumentsWith(ctx, kb, tenant, docs, nil)
}

// AdmitDocumentsWith is AdmitDocuments judging each document's config with
// overlay's keys set over it: the keys the request will write into the
// document's fork row before its clear (the ingest request's
// enable_vision_rag), so the admission judges the configuration the run will
// read (rebase invariant L32).
func AdmitDocumentsWith(ctx context.Context, kb *entity.Knowledgebase, tenant *entity.Tenant, docs []*entity.Document,
	overlay map[string]any) (*Admission, error) {
	return admitDocuments(ctx, kb, tenant, docs, func(stored map[string]any) (map[string]any, error) {
		if len(overlay) == 0 {
			return stored, nil
		}
		overlaid := make(map[string]any, len(stored)+len(overlay))
		maps.Copy(overlaid, stored)
		maps.Copy(overlaid, overlay)
		return overlaid, nil
	})
}

// AdmitDocumentAs is AdmitDocuments for one document judged with
// parserConfig in place of its stored fork row: the whole configuration the
// request leaves on the row before the re-parse (the document PATCH's config
// after its writes, Gate F F-g), so a key the request removes is judged
// absent. The configuration is judged in the value model the run reads it
// in: a JSON round trip into entity.JSONMap, as the row's write and read make
// it (a written 2.0 reads as 2). A nil parserConfig is an error.
func AdmitDocumentAs(ctx context.Context, kb *entity.Knowledgebase, tenant *entity.Tenant, doc *entity.Document,
	parserConfig map[string]any) (*Admission, error) {
	if parserConfig == nil {
		return nil, errors.New("fork profile: admission of the would-be document got no configuration")
	}
	stored, err := RunConfig(parserConfig)
	if err != nil {
		return nil, fmt.Errorf("fork profile: would-be configuration of %s: %w", doc.ID, err)
	}
	return admitDocuments(ctx, kb, tenant, []*entity.Document{doc}, func(map[string]any) (map[string]any, error) {
		return stored, nil
	})
}

// RunConfig is parserConfig in the value model a run reads a stored fork
// row in: a JSON round trip into entity.JSONMap (a json.Number 2.0 becomes
// the float 2). Two configurations are the same to a run exactly when their
// RunConfig values are deeply equal.
func RunConfig(parserConfig map[string]any) (map[string]any, error) {
	raw, err := json.Marshal(parserConfig)
	if err != nil {
		return nil, err
	}
	var stored entity.JSONMap
	if err := json.Unmarshal(raw, &stored); err != nil {
		return nil, err
	}
	return map[string]any(stored), nil
}

// admitDocuments is the admission with configOf choosing each document's
// parser_config from its stored one (PlanConfigs).
func admitDocuments(ctx context.Context, kb *entity.Knowledgebase, tenant *entity.Tenant, docs []*entity.Document,
	configOf func(stored map[string]any) (map[string]any, error)) (*Admission, error) {
	if kb == nil || tenant == nil {
		return nil, errors.New("fork profile: admission needs the dataset and its tenant")
	}
	admissions, err := Admitters()
	if err != nil {
		return nil, err
	}
	if admissions == nil || admissions.Admitter == nil || admissions.Store == nil || admissions.Models == nil {
		return nil, ErrAdmissionNotConfigured
	}
	profile, err := admissions.Store.Profile(ctx, kb.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: %w", err)
	}
	if profile == nil || profile.Profile != entity.ForkProfileV1 {
		return nil, fmt.Errorf("fork profile: dataset %s has no fork profile", kb.ID)
	}
	defaults, err := admissions.Store.TenantDefaults(ctx, tenant.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile: tenant default models: %w", err)
	}

	var reasons []string
	refuse := func(doc *entity.Document, reason string) {
		reasons = append(reasons, "document "+doc.ID+": "+reason)
	}
	judged := make([]*entity.Document, 0, len(docs))
	records := make([]visioncanonical.AdmitDocument, 0, len(docs))
	for _, doc := range docs {
		if doc == nil || doc.KbID != kb.ID {
			return nil, fmt.Errorf("fork profile: admission of dataset %s got a document of another dataset", kb.ID)
		}
		if err := refuseCustomPipeline(doc); err != nil {
			refuse(doc, err.Error())
			continue
		}
		docConfig, err := admissions.Store.DocumentConfig(ctx, doc.ID)
		if err != nil {
			return nil, fmt.Errorf("fork profile: document config of %s: %w", doc.ID, err)
		}
		parserConfig, kbParserConfig := PlanConfigs(profile, docConfig)
		if parserConfig, err = configOf(parserConfig); err != nil {
			return nil, err
		}
		judged = append(judged, doc)
		records = append(records, admitDocument(Input{Doc: doc, KB: kb, Tenant: tenant, Defaults: defaults}, parserConfig, kbParserConfig))
	}

	admitted := make(map[string]bool, len(judged))
	for start := 0; start < len(records); start += visioncanonical.MaxAdmitDocuments {
		end := min(start+visioncanonical.MaxAdmitDocuments, len(records))
		result, err := admissions.Admitter.Admit(ctx, visioncanonical.AdmitRequest{RequestID: admitRequestID(kb.ID, start),
			Documents: records[start:end]})
		if err != nil {
			return nil, fmt.Errorf("fork profile: admission: %w", err)
		}
		if result == nil || len(result.Verdicts) != end-start {
			return nil, errors.New("fork profile: admission answered another number of documents")
		}
		for i, verdict := range result.Verdicts {
			doc := judged[start+i]
			if verdict.DocID != doc.ID {
				return nil, errors.New("fork profile: admission answered another document")
			}
			switch {
			case verdict.Invalid != nil:
				refuse(doc, "fork profile: request not admissible: "+*verdict.Invalid)
			case len(verdict.Refused) > 0:
				refuse(doc, fmt.Sprintf("%v: %s", ErrNotAdmitted, strings.Join(verdict.Refused, ", ")))
			default:
				reason, err := admissions.admitResources(ctx, kb, tenant, defaults, doc, verdict)
				if err != nil {
					return nil, err
				}
				if reason != "" {
					refuse(doc, reason)
					continue
				}
				admitted[doc.ID] = true
			}
		}
	}
	if len(reasons) > 0 {
		return nil, &RefusalError{reasons: reasons}
	}
	return &Admission{admitted: admitted}, nil
}

// admitDocument is one document's admit-frame entry: the records plan mode
// receives for the same document (planRecords over the judged PlanConfigs),
// without the source.
func admitDocument(in Input, parserConfig, kbParserConfig map[string]any) visioncanonical.AdmitDocument {
	doc, kbConfig, chunking := planRecords(in, parserConfig, kbParserConfig)
	return visioncanonical.AdmitDocument{Scope: visioncanonical.AdmitScope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: in.Doc.ID},
		Doc: doc, KBParserConfig: kbConfig, ChunkingConfig: chunking}
}

// admitRequestID is a fresh admit frame id in the worker's identifier grammar.
func admitRequestID(kbID string, start int) string {
	return fmt.Sprintf("admit-%s-%d-%s", kbID, start, strconv.FormatInt(time.Now().UnixNano(), 36))
}

// admitResources makes the checks of an admitted verdict that need Go's
// records: the models the run resolves and the source object the run reads.
// It returns the refusal reason ("" when admitted) or a failure that is not
// the document's (a deadline, a storage error).
func (a *Admissions) admitResources(ctx context.Context, kb *entity.Knowledgebase, tenant *entity.Tenant, defaults *entity.UserTenant,
	doc *entity.Document, verdict visioncanonical.AdmitVerdict) (string, error) {
	modes := endpointModes{chat: a.ChatMode, image: a.ImageMode, stubURL: a.ChatStubURL}
	if _, err := admitModels(ctx, a.Models, modes, tenant.ID, kb, tenantImageDefault(defaults),
		modelNeeds{vision: verdict.Vision, settings: verdict.VisionSettings, toc: verdict.TOC, figures: verdict.FigureDescription,
			extras: verdict.LLMExtras, chatLLMID: verdict.ChatLLMID}); err != nil {
		if errors.Is(err, context.DeadlineExceeded) || errors.Is(err, context.Canceled) {
			return "", err
		}
		return err.Error(), nil
	}
	return a.checkSource(ctx, doc)
}

// checkSource stats the document's source object at the address the run reads:
// it exists, its size is the document row's, and it is within the sidecar's
// source bound. A backend that cannot report a size refuses (fails closed).
func (a *Admissions) checkSource(ctx context.Context, doc *entity.Document) (string, error) {
	sizer, ok := a.Objects.(storage.ObjectSizer)
	if !ok || a.SourceAddress == nil {
		return "fork profile: storage backend cannot report object size", nil
	}
	bucket, name, err := a.SourceAddress(ctx, doc)
	if err != nil {
		return "", fmt.Errorf("fork profile: source address of document %s: %w", doc.ID, err)
	}
	size, exists, err := sizer.ObjectSize(ctx, bucket, name)
	if err != nil {
		return "", fmt.Errorf("fork profile: stat source of document %s: %w", doc.ID, err)
	}
	switch {
	case !exists:
		return "fork profile: the source object is missing", nil
	case size != doc.Size:
		return fmt.Sprintf("fork profile: the source object is %d bytes, the document row says %d", size, doc.Size), nil
	case size <= 0 || size > maxSource:
		return fmt.Sprintf("fork profile: the source object's %d bytes are outside 1-%d", size, maxSource), nil
	}
	return "", nil
}
