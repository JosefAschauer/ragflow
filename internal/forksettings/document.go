package forksettings

import (
	"fmt"
	"math"
	"regexp"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/pyvalue"
)

// DocumentRow is the document row the fork's PATCH path reads (its
// parser_config travels separately). ParserID is the fork's id.
type DocumentRow struct {
	ParserID   string
	PipelineID string
	Run        entity.TaskStatus
	Type       string
	Name       string
	ChunkNum   int64
	TokenNum   int64
	Progress   float64
}

// DocsNamed is the PATCH's duplicate-name lookup (DocumentService.query(name,
// kb_id)): the names of the dataset's documents whose name matches
// case-insensitively. An error is a failed query; the fork's raises and
// aborts the PATCH before any write.
type DocsNamed func(name string) ([]string, error)

// validateDocumentUpdateFields ports validate_document_update_fields
// (document_api_service.py) with validate_immutable_fields,
// validate_document_name and validate_chunk_method (validation_utils.py): the
// PATCH's checks against the stored row, after UpdateDocumentReq. A nil
// Refusal lets the PATCH proceed.
func validateDocumentUpdateFields(req map[string]any, doc DocumentRow, docsNamed DocsNamed) (*Refusal, error) {
	if r, err := validateImmutableFields(req, doc); r != nil || err != nil {
		return r, err
	}
	if name, ok := req["name"]; ok && !pyEqual(name, doc.Name) {
		s, isStr := name.(string)
		if !isStr {
			// The route refuses a null name and UpdateDocumentReq a non-string
			// one first; the fork's answer here, without the lookup.
			return &Refusal{Code: common.CodeExceptionError, Message: fmt.Sprintf("AttributeError('%s' object has no attribute 'encode')", pyTypeName(name))}, nil
		}
		docsFromName, err := docsNamed(s)
		if err != nil {
			return nil, fmt.Errorf("duplicate document name lookup: %w", err)
		}
		if r := validateDocumentName(s, doc, docsFromName); r != nil {
			return r, nil
		}
	}
	if chunkMethod, ok := req["chunk_method"]; ok {
		return validateChunkMethod(doc, chunkMethod)
	}
	return nil, nil
}

func validateImmutableFields(req map[string]any, doc DocumentRow) (*Refusal, error) {
	if v := req["chunk_count"]; v != nil && !pyEqual(v, doc.ChunkNum) {
		return &Refusal{Code: common.CodeDataError, Message: "can't change `chunk_count`"}, nil
	}
	if v := req["token_count"]; v != nil && !pyEqual(v, doc.TokenNum) {
		return &Refusal{Code: common.CodeDataError, Message: "can't change `token_count`"}, nil
	}
	if v := req["progress"]; v != nil {
		f, ok := pyFloat(v)
		if !ok {
			return nil, fmt.Errorf("%w: progress", ErrType)
		}
		if !isClose(f, doc.Progress) {
			return &Refusal{Code: common.CodeDataError, Message: "can't change `progress`"}, nil
		}
	}
	return nil, nil
}

// isClose is math.isclose with its defaults (rel_tol 1e-09, abs_tol 0).
func isClose(a, b float64) bool {
	if a == b {
		return true
	}
	if math.IsInf(a, 0) || math.IsInf(b, 0) {
		return false
	}
	diff := math.Abs(b - a)
	return diff <= math.Abs(1e-9*b) || diff <= math.Abs(1e-9*a)
}

func validateDocumentName(name string, doc DocumentRow, docsFromName []string) *Refusal {
	if len(name) > FileNameLenLimit {
		return &Refusal{Code: common.CodeArgumentError, Message: fmt.Sprintf("File name must be %d bytes or less.", FileNameLenLimit)}
	}
	if pathSuffix(pyvalue.Lower(name)) != pathSuffix(pyvalue.Lower(doc.Name)) {
		return &Refusal{Code: common.CodeArgumentError, Message: "The extension of file can't be changed"}
	}
	for _, other := range docsFromName {
		if other == name {
			return &Refusal{Code: common.CodeDataError, Message: "Duplicated document name in the same dataset."}
		}
	}
	return nil
}

// pathSuffix is pathlib.PurePosixPath(p).suffix: the final component's
// extension (a leading dot or a trailing dot is none).
func pathSuffix(p string) string {
	parts := strings.Split(p, "/")
	name := ""
	for i := len(parts) - 1; i >= 0; i-- {
		if parts[i] != "" && parts[i] != "." {
			name = parts[i]
			break
		}
	}
	i := strings.LastIndex(name, ".")
	if 0 < i && i < len(name)-1 {
		return name[i:]
	}
	return ""
}

// Python's re.search with `$` also matches before a final newline.
var (
	presentationName = regexp.MustCompile(`\.(ppt|pptx|pages)\n?\z`)
	emailName        = regexp.MustCompile(`\.(msg|eml)\n?\z`)
)

func validateChunkMethod(doc DocumentRow, chunkMethod any) (*Refusal, error) {
	if chunkMethod != nil {
		var empty bool
		switch v := chunkMethod.(type) {
		case string:
			empty = v == ""
		case []any:
			empty = len(v) == 0
		case map[string]any:
			empty = len(v) == 0
		default:
			return nil, fmt.Errorf("%w: chunk_method", ErrType)
		}
		if empty {
			return &Refusal{Code: common.CodeDataError, Message: "`chunk_method` (empty string) is not valid"}, nil
		}
	}
	if (doc.Type == FileTypeVisual && !pyEqual(chunkMethod, "picture")) ||
		(doc.Type == FileTypeAural && !pyEqual(chunkMethod, "audio")) ||
		(presentationName.MatchString(doc.Name) && !pyEqual(chunkMethod, "presentation")) ||
		(emailName.MatchString(doc.Name) && !pyEqual(chunkMethod, "email")) {
		return &Refusal{Code: common.CodeDataError, Message: "the automatically detected parser type cannot be changed"}, nil
	}
	return nil, nil
}

func pyTypeName(v any) string {
	switch v.(type) {
	case nil:
		return "NoneType"
	case bool:
		return "bool"
	case string:
		return "str"
	case []any:
		return "list"
	case map[string]any:
		return "dict"
	}
	if n, ok := v.(interface{ String() string }); ok && strings.ContainsAny(n.String(), ".eE") {
		return "float"
	}
	return "int"
}

// enrichmentConfigKeys is DocumentService._ENRICHMENT_CONFIG_KEYS: the
// per-document enrichment overrides.
var enrichmentConfigKeys = []string{"artifact_enrichment_enabled", "artifact_enrichment_vlm_model", "artifact_heading_prefix_enabled"}

func isEnrichmentKey(key string) bool {
	for _, k := range enrichmentConfigKeys {
		if k == key {
			return true
		}
	}
	return false
}

// applyEnrichmentOverrideReset ports
// DocumentService.apply_enrichment_override_reset in place: the listed
// enrichment-override keys are removed from parserConfig (other keys are
// ignored). It returns the removed keys.
func applyEnrichmentOverrideReset(parserConfig map[string]any, resetKeys any) []string {
	list, _ := resetKeys.([]any)
	if parserConfig == nil || len(list) == 0 {
		return nil
	}
	var removed []string
	for _, raw := range list {
		key, ok := raw.(string)
		if !ok || !isEnrichmentKey(key) {
			continue
		}
		if _, present := parserConfig[key]; present {
			delete(parserConfig, key)
			removed = append(removed, key)
		}
	}
	return removed
}

// DocumentState is a re-read document row: what the enrichment trigger
// decides on.
type DocumentState struct {
	ID           string
	Run          any
	Priority     any
	ParserConfig any
}

// EnrichmentQueue is the decision to call _maybe_queue_artifact_enrichment
// ({id, priority}, row) on the re-read row; its own guards (enabled, version,
// in-flight task) are the queue's.
type EnrichmentQueue struct {
	DocumentID string
	Priority   any
	Row        DocumentState
}

// EnrichmentBackfill ports
// DocumentService.trigger_enrichment_backfill_on_config_change: when one of
// the enrichment-override keys changed between old and new, the document is
// re-read (reread; found false when it is gone) and queued for enrichment
// when it is DONE. nil: nothing to queue. Like the fork it never fails: a
// config that is not an object decides nothing.
func EnrichmentBackfill(oldConfig, newConfig any, reread func() (DocumentState, bool)) *EnrichmentQueue {
	if !EnrichmentKeysChanged(oldConfig, newConfig) {
		return nil
	}
	row, found := reread()
	if !found {
		return nil
	}
	if run, ok := pyStr(row.Run); !ok || run != string(entity.TaskStatusDone) {
		return nil
	}
	priority := row.Priority
	if !truthy(priority) {
		priority = int64(0)
	}
	return &EnrichmentQueue{DocumentID: row.ID, Priority: priority, Row: row}
}

// EnrichmentKeysChanged is the trigger's predicate: one of the
// enrichment-override keys differs between the two configs (Python equality).
// A config that is not an object changes nothing.
func EnrichmentKeysChanged(oldConfig, newConfig any) bool {
	oldPC, errOld := object(oldConfig)
	newPC, errNew := object(newConfig)
	if errOld != nil || errNew != nil {
		return false
	}
	for _, k := range enrichmentConfigKeys {
		if !pyEqual(oldPC[k], newPC[k]) {
			return true
		}
	}
	return false
}

// enrichmentKeysOf returns the enrichment-override keys a config holds.
func enrichmentKeysOf(parserConfig any) map[string]any {
	out := map[string]any{}
	config, _ := parserConfig.(map[string]any)
	for _, k := range enrichmentConfigKeys {
		if v, ok := config[k]; ok {
			out[k] = v
		}
	}
	return out
}

// StepKind names a side effect of the document PATCH path.
type StepKind int

const (
	// StepWriteConfig is DocumentService.update_parser_config(doc, Write).
	StepWriteConfig StepKind = iota + 1
	// StepEnrichmentTrigger is
	// trigger_enrichment_backfill_on_config_change(doc, Old, New).
	StepEnrichmentTrigger
	// StepReset is reset_document_for_reparse(doc, Reset).
	StepReset
)

// Reset is one reset_document_for_reparse call: nil fields keep the row's
// value.
type Reset struct {
	ParserID   *string
	PipelineID *string
}

// Step is one side effect of the PATCH path, in the plan's order (resets
// first, PlanDocumentPatch).
type Step struct {
	Kind  StepKind
	Write ConfigWrite
	Old   map[string]any
	New   map[string]any
	Reset Reset
}

// DocumentPlan is the document PATCH's config path decided before any side
// effect: a validation refusal, or the steps.
//
// F-SET-10 (a refused PATCH writes nothing) needs the caller's order: the
// fork's PATCH (document_api.py update_document) checks reparse_blocked
// after validation and before it writes meta_fields, the name and the
// config, so the route plans (PlanDocumentPatch), answers Refusal, runs
// Precheck and its own refusals, and then runs Execute, which makes every
// write: the resets, then BeforeWrites (meta_fields and the name), then the
// config writes (register RC-120).
type DocumentPlan struct {
	Refusal              *Refusal
	OCROverrideChanged   bool
	TemplateGroupChanged bool
	Steps                []Step
	// Config is the document's parser_config after every config write of
	// Steps (the stored config when there is none): the configuration a
	// re-parse after the PATCH reads, which the reset's admission judges
	// (rebase invariant L32). nil on a plan that refuses.
	Config map[string]any
}

// DocumentEffects are the side effects a DocumentPlan runs.
type DocumentEffects interface {
	// CheckReset answers the reset's refusal (an active prior parse, the
	// admission of the document as it will be re-parsed with config, the
	// plan's Config) without side effects.
	CheckReset(r Reset, config map[string]any) (*Refusal, error)
	// Reset resets the document for a reparse, or answers its refusal.
	Reset(Reset) (*Refusal, error)
	// WriteParserConfig stores ApplyConfigWrite(stored, w) on the row.
	WriteParserConfig(w ConfigWrite) error
	// TriggerEnrichmentBackfill runs EnrichmentBackfill(old, new, re-read)
	// and queues its decision; the fork's trigger never fails the PATCH.
	TriggerEnrichmentBackfill(old, new map[string]any)
	// BeforeWrites makes the caller's writes that a reset would undo
	// (meta_fields, the name): Execute calls it once, after every reset and
	// before the first other step.
	BeforeWrites() error
}

// Precheck answers the plan's refusal before any side effect: the
// validation refusal, else the first reset's refusal (the fork's
// reparse_blocked when a reparse is needed, F-SET-10). nil: the PATCH may
// write. The route runs it before its own refusals (DocumentPlan).
func (p *DocumentPlan) Precheck(effects DocumentEffects) (*Refusal, error) {
	if p.Refusal != nil {
		return p.Refusal, nil
	}
	for _, s := range p.Steps {
		if s.Kind == StepReset {
			return effects.CheckReset(s.Reset, p.Config)
		}
	}
	return nil, nil
}

// Execute runs the plan: Precheck, then the steps in the plan's order
// (resets first), with BeforeWrites once after the last reset and before the
// first other step (after the last step when every step is a reset); a reset
// that refuses stops the path with its refusal.
func (p *DocumentPlan) Execute(effects DocumentEffects) (*Refusal, error) {
	if r, err := p.Precheck(effects); r != nil || err != nil {
		return r, err
	}
	wrote := false
	beforeWrites := func() error {
		if wrote {
			return nil
		}
		wrote = true
		return effects.BeforeWrites()
	}
	for _, s := range p.Steps {
		if s.Kind != StepReset {
			if err := beforeWrites(); err != nil {
				return nil, err
			}
		}
		switch s.Kind {
		case StepWriteConfig:
			if err := effects.WriteParserConfig(s.Write); err != nil {
				return nil, err
			}
		case StepEnrichmentTrigger:
			effects.TriggerEnrichmentBackfill(s.Old, s.New)
		case StepReset:
			if r, err := effects.Reset(s.Reset); r != nil || err != nil {
				return r, err
			}
		}
	}
	if err := beforeWrites(); err != nil {
		return nil, err
	}
	return nil, nil
}

// PlanDocumentPatch ports the document PATCH route's config path
// (update_document, document_api.py): the legacy RAPTOR normaliser on the
// body, validate_document_update_fields, the parser_config block (merge with
// the validated ext, enrichment reset, ocr_override and template-group change
// detection, write, enrichment trigger) and the reparse block (pipeline_id,
// chunk method through update_chunk_method, or a config-triggered reset).
// The steps run every reset before the config writes (orderResetsFirst,
// register RC-120; the fork writes the config first). body is the request body as the validator answered
// it (UpdateDocumentReq accepted it); it is changed in place as the fork
// changes `req`. stored is the row's parser_config. A failed docsNamed lookup is returned as the error. A plan without a
// refusal carries Config, the row's parser_config after all its writes.
func PlanDocumentPatch(body map[string]any, doc DocumentRow, stored map[string]any, env Env,
	docsNamed DocsNamed) (*DocumentPlan, error) {
	plan, err := planDocumentPatch(body, doc, stored, env, docsNamed)
	if err != nil || plan.Refusal != nil {
		return plan, err
	}
	plan.dropEnrichmentTriggerOnReset()
	plan.orderResetsFirst()
	if plan.Config, err = plan.configAfterWrites(stored); err != nil {
		return nil, err
	}
	return plan, nil
}

// dropEnrichmentTriggerOnReset removes the enrichment backfill trigger from a
// plan that resets the document (inv-224, RC-67: the fork's `if not
// reparse_needed`): the reset wipes the chunks the backfill would enrich, and
// the next parse enriches instead. The fork's reparse_needed holds exactly when
// this plan carries a StepReset (pipeline_id, a method change, the same method
// on a pipeline document, a template-group or OCR-override change).
func (p *DocumentPlan) dropEnrichmentTriggerOnReset() {
	reset := false
	for _, s := range p.Steps {
		if s.Kind == StepReset {
			reset = true
			break
		}
	}
	if !reset {
		return
	}
	kept := p.Steps[:0]
	for _, s := range p.Steps {
		if s.Kind != StepEnrichmentTrigger {
			kept = append(kept, s)
		}
	}
	p.Steps = kept
}

// orderResetsFirst moves every reset ahead of the other steps, each group in
// its own order (register RC-120): a reset can fail after its destructive
// steps, and a retry plans its reset from the stored config and parser, so the
// config a retry's planner reads is written only after every reset step
// succeeded. A failed reset leaves the old config, and the same PATCH re-plans
// the same reset.
func (p *DocumentPlan) orderResetsFirst() {
	ordered := make([]Step, 0, len(p.Steps))
	for _, s := range p.Steps {
		if s.Kind == StepReset {
			ordered = append(ordered, s)
		}
	}
	for _, s := range p.Steps {
		if s.Kind != StepReset {
			ordered = append(ordered, s)
		}
	}
	p.Steps = ordered
}

// configAfterWrites folds the plan's config writes, in their order, over a
// copy of stored with ApplyConfigWrite (the write UpdateDocumentConfig makes):
// the parser_config a re-parse after the PATCH reads. stored is not changed.
func (p *DocumentPlan) configAfterWrites(stored map[string]any) (map[string]any, error) {
	config := copyObject(stored)
	if config == nil {
		config = map[string]any{}
	}
	for _, s := range p.Steps {
		if s.Kind != StepWriteConfig {
			continue
		}
		after, written, err := ApplyConfigWrite(config, s.Write)
		if err != nil {
			return nil, err
		}
		if written {
			config = after
		}
	}
	return config, nil
}

func planDocumentPatch(body map[string]any, doc DocumentRow, stored map[string]any, env Env,
	docsNamed DocsNamed) (*DocumentPlan, error) {
	NormalizeLegacyRaptorConfig(body)
	// UpdateDocumentReq.parser_config is a (truthy) model exactly when the
	// body's parser_config is an object; its ext is the body's ext object.
	submittedModel, hasModel := body["parser_config"].(map[string]any)
	var validatedExt map[string]any
	if hasModel {
		validatedExt = map[string]any{}
		if ext, ok := submittedModel["ext"].(map[string]any); ok {
			validatedExt = copyObject(ext)
		}
	}
	refusal, err := validateDocumentUpdateFields(body, doc, docsNamed)
	if err != nil {
		return nil, err
	}
	if refusal != nil {
		return &DocumentPlan{Refusal: refusal}, nil
	}
	plan := &DocumentPlan{}
	if hasModel || truthy(body["parser_config_reset_keys"]) {
		old := copyObject(stored)
		if old == nil {
			old = map[string]any{}
		}
		submitted, err := object(body["parser_config"])
		if err != nil {
			return nil, fmt.Errorf("%w: parser_config", err)
		}
		delta := &configDelta{submitted: copyObject(submitted), ext: copyObject(validatedExt),
			resetKeys: deepCopy(body["parser_config_reset_keys"])}
		merged := mergeDocumentParserConfig(old, submitted, validatedExt)
		// remove_keys: the reset keys and a stored legacy `ext` (F-SET-12, F-SET-6).
		removed := applyEnrichmentOverrideReset(merged, body["parser_config_reset_keys"])
		if _, ok := old["ext"]; ok {
			removed = append(removed, "ext")
		}
		body["parser_config"] = merged
		plan.OCROverrideChanged = documentOCROverrideChanged(old, merged)
		touched := normalizeTemplateGroupIDs(merged)
		plan.TemplateGroupChanged = touched && templateGroupIDsChanged(old, merged)
		// The write re-derives the merge from the row it locks (replan); the
		// reset and enrichment decisions stay on this read, as the fork's.
		plan.Steps = append(plan.Steps,
			Step{Kind: StepWriteConfig, Write: ConfigWrite{Config: merged, RemoveKeys: removed, replan: delta}},
			Step{Kind: StepEnrichmentTrigger, Old: old, New: merged})
	}
	configReset := plan.OCROverrideChanged || plan.TemplateGroupChanged
	if pipeline, ok := body["pipeline_id"]; ok {
		pipelineID := ""
		if truthy(pipeline) {
			s, isStr := pipeline.(string)
			if !isStr {
				return nil, fmt.Errorf("%w: pipeline_id", ErrType)
			}
			pipelineID = s
		}
		plan.Steps = append(plan.Steps, Step{Kind: StepReset, Reset: Reset{PipelineID: &pipelineID}})
		return plan, nil
	}
	if chunkMethod := body["chunk_method"]; truthy(chunkMethod) {
		method, ok := chunkMethod.(string)
		if !ok {
			return nil, fmt.Errorf("%w: chunk_method", ErrType)
		}
		steps, err := chunkMethodSteps(body, doc, method, env)
		if err != nil {
			return nil, err
		}
		plan.Steps = append(plan.Steps, steps...)
		if configReset && pyvalue.Lower(doc.ParserID) == pyvalue.Lower(method) {
			plan.Steps = append(plan.Steps, Step{Kind: StepReset})
		}
		return plan, nil
	}
	if configReset {
		plan.Steps = append(plan.Steps, Step{Kind: StepReset})
	}
	return plan, nil
}

// planChunkMethodUpdate ports update_chunk_method (document_api_service.py)
// on req (chunk_method required, parser_config optional), in place: a method
// change resets the document with the new parser and no pipeline; the same
// method on a pipeline document resets only the pipeline; without
// parser_config the method defaults are written under the stored keys
// (F-SET-1, ConfigWrite.DefaultsFor). The PATCH reaches it through
// PlanDocumentPatch.
func planChunkMethodUpdate(req map[string]any, doc DocumentRow, env Env) (*DocumentPlan, error) {
	method, ok := req["chunk_method"].(string)
	if !ok {
		return nil, fmt.Errorf("%w: chunk_method", ErrType)
	}
	steps, err := chunkMethodSteps(req, doc, method, env)
	if err != nil {
		return nil, err
	}
	return &DocumentPlan{Steps: steps}, nil
}

func chunkMethodSteps(req map[string]any, doc DocumentRow, method string, env Env) ([]Step, error) {
	var steps []Step
	if pyvalue.Lower(doc.ParserID) != pyvalue.Lower(method) {
		parserID, pipelineID := method, ""
		steps = append(steps, Step{Kind: StepReset, Reset: Reset{ParserID: &parserID, PipelineID: &pipelineID}})
	} else if doc.PipelineID != "" {
		pipelineID := ""
		steps = append(steps, Step{Kind: StepReset, Reset: Reset{PipelineID: &pipelineID}})
	}
	if !truthy(req["parser_config"]) {
		submitted, _ := req["parser_config"].(map[string]any)
		defaults, err := GetParserConfig(method, submitted, env)
		if err != nil {
			return nil, err
		}
		req["parser_config"] = defaults
		steps = append(steps, Step{Kind: StepWriteConfig, Write: ConfigWrite{Config: defaults, DefaultsFor: method}})
	}
	return steps, nil
}

// ApplyKB ports _run_sync's apply_kb block (document_api.py), the first
// step of a RUNNING parse request with apply_kb: the dataset's llm_id,
// enable_metadata and metadata are copied into the document's loaded config
// (in place) and the whole config is written. nil: apply_kb is not set.
// dataset reads the dataset's parser_config (found false: the dataset is
// gone, ErrDatasetNotFound; an error is a failed read, returned as it is); a
// dataset config that is not an object is ErrNotObject.
func ApplyKB(req, docConfig map[string]any, dataset func() (parserConfig any, found bool, err error)) (*ConfigWrite, error) {
	if !truthy(req["apply_kb"]) {
		return nil, nil
	}
	raw, found, err := dataset()
	if err != nil {
		return nil, fmt.Errorf("read the dataset for apply_kb: %w", err)
	}
	if !found {
		return nil, ErrDatasetNotFound
	}
	kbConfig, ok := raw.(map[string]any)
	if !ok {
		return nil, fmt.Errorf("%w: dataset parser_config", ErrNotObject)
	}
	if docConfig == nil {
		return nil, fmt.Errorf("%w: document parser_config", ErrType)
	}
	docConfig["llm_id"] = deepCopy(kbConfig["llm_id"])
	docConfig["enable_metadata"] = deepCopy(get(kbConfig, "enable_metadata", false))
	docConfig["metadata"] = deepCopy(get(kbConfig, "metadata", map[string]any{}))
	return &ConfigWrite{Config: docConfig}, nil
}

// metadataConfigWrite ports update_metadata_config's write
// (document_api.py): {metadata} merged into the document config, or the
// fork's refusal when the body has no metadata. The lab refuses this route on
// fork datasets until the metadata gate (plan v2.3 V22-2), so only the golden
// runs it.
func metadataConfigWrite(req map[string]any) (*ConfigWrite, *Refusal) {
	metadata, ok := req["metadata"]
	if !ok {
		return nil, &Refusal{Code: common.CodeArgumentError, Message: "metadata is required"}
	}
	return &ConfigWrite{Config: map[string]any{"metadata": metadata}}, nil
}
