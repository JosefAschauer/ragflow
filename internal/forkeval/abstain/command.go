package abstain

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"strconv"
	"strings"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkeval/py"
	"ragflow/internal/forkeval/store"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/pyvalue"
	"ragflow/internal/visioncanonical"
)

// Reads are the database reads of the two commands (Decisions 2, 6, 16; D30).
type Reads interface {
	// KB is the dataset row by id without a status filter (the fork's
	// get_by_id); nil when absent.
	KB(ctx context.Context, kbID string) (*entity.Knowledgebase, error)
	Profile(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, error)
	// DoneDocuments are the dataset's COMPLETED documents in the document
	// list's order (create_time descending), all pages.
	DoneDocuments(ctx context.Context, kbID string) ([]string, error)
	// Document is the document row by id; nil when absent.
	Document(ctx context.Context, docID string) (*entity.Document, error)
	// IngestionStatus is the document list's status of one document and its
	// newest task's pipeline_log_id.
	IngestionStatus(ctx context.Context, docID string) (string, *string, error)
	DocumentConfig(ctx context.Context, docID string) (*entity.ForkDocumentConfig, error)
	DatasetObjectInventory(ctx context.Context, kbID string) ([][2]string, error)
}

// Store is the dataset's abstain files (store.Store).
type Store interface {
	TryLockArtifact(datasetID string) (func(), error)
	ReadRecords(datasetID string) ([]*pyvalue.Dict, error)
	WriteArtifactRecords(datasetID string, records []*pyvalue.Dict) error
	WriteABResult(datasetID string, payload *pyvalue.Dict) error
	ArtifactPath(datasetID string) (string, error)
}

// Sidecar runs the abstain mode's two ops (forkrun.ProcessSidecar).
type Sidecar interface {
	AbstainExport(ctx context.Context, request visioncanonical.AbstainExportRequest, attempt forkrun.AbstainExportAttempt) (*forkrun.AbstainCall, error)
	AbstainAB(ctx context.Context, request visioncanonical.AbstainABRequest, attempt forkrun.AbstainABAttempt) (*forkrun.AbstainCall, error)
}

// Models resolves the A/B's model (forkrun.ChatModelResolver).
type Models interface {
	Image2TextConfig(ctx context.Context, tenantID, id string) (visioncanonical.ChatModelConfig, error)
}

// Commands are the operator commands --fork-abstain=export and =ab
// (wp9_u11_design.md §3.4): Go reads, locks, merges and writes; the sidecar
// computes one document's records or the run's decisions.
type Commands struct {
	Reads   Reads
	Store   Store
	Sidecar Sidecar
	Models  Models
	// ChatMode and ChatStubURL are fork_sidecar.chat_model and chat_stub_url;
	// ChatKey checks the cloud key secret.
	ChatMode, ChatStubURL string
	ChatKey               func() error
	// Endpoints are fork_sidecar.abstain.endpoints as host:port (pin A1).
	Endpoints []string
	// Settings are the export's engine settings (the text sparse triple).
	Settings worker.Settings
	// GetObject and ObjectExists are the object store's reads the A/B's
	// gateway answers crop reads with.
	GetObject    func(ctx context.Context, bucket, key string) ([]byte, error)
	ObjectExists func(ctx context.Context, bucket, key string) (bool, error)
	Now          func() time.Time
	Stdout       io.Writer
	Stderr       io.Writer
}

// failure is a lab refusal or failure: one stderr line
// "fork-abstain: <code>: <detail>" and exit 1 (D27). A silent failure has
// already logged the fork's own line.
type failure struct {
	code, detail string
	silent       bool
}

func fail(code string, detail string) *failure { return &failure{code: code, detail: detail} }

func failErr(code string, err error) *failure { return fail(code, err.Error()) }

// exit writes a failure's stderr line and returns the exit code.
func (c *Commands) exit(f *failure) int {
	if f == nil {
		return 0
	}
	if !f.silent {
		fmt.Fprintf(c.Stderr, "fork-abstain: %s: %s\n", f.code, f.detail)
	}
	return 1
}

// readKB is the script's KB read: a missing dataset is the fork's log line and
// exit 1, before any file is touched.
func (c *Commands) readKB(ctx context.Context, dataset string) (*entity.Knowledgebase, *failure) {
	kb, err := c.Reads.KB(ctx, dataset)
	if err != nil {
		return nil, failErr("db", err)
	}
	if kb == nil {
		common.Error(fmt.Sprintf("knowledge base %s not found", dataset), nil)
		return nil, &failure{silent: true}
	}
	return kb, nil
}

// lock takes the dataset's abstain lock without waiting (D14, D22).
func (c *Commands) lock(dataset string) (func(), *failure) {
	release, err := c.Store.TryLockArtifact(dataset)
	if errors.Is(err, store.ErrBusy) {
		return nil, fail("abstain_busy", "another export or A/B holds the lock of dataset "+dataset)
	}
	if err != nil {
		return nil, failErr("store", err)
	}
	return release, nil
}

// readRecords is the U6 read under the lock; a corrupt file is the fork's
// message (D26).
func (c *Commands) readRecords(dataset string) ([]*pyvalue.Dict, *failure) {
	records, err := c.Store.ReadRecords(dataset)
	var exc *py.Exc
	if errors.As(err, &exc) && exc.Type == "RuntimeError" {
		return nil, fail("abstain_corrupt", exc.Msg)
	}
	if err != nil {
		return nil, failErr("store", err)
	}
	return records, nil
}

// Export is export_abstain_candidates.py (§3.4 Export): docID nil or empty
// exports every DONE document of the dataset.
func (c *Commands) Export(ctx context.Context, dataset string, docID *string) int {
	return c.exit(c.export(ctx, dataset, docID))
}

func (c *Commands) export(ctx context.Context, dataset string, docID *string) *failure {
	kb, f := c.readKB(ctx, dataset)
	if f != nil {
		return f
	}
	profile, err := c.Reads.Profile(ctx, dataset)
	if err != nil {
		return failErr("db", err)
	}
	if profile == nil || profile.Profile != entity.ForkProfileV1 {
		return fail("abstain_profile", "dataset "+dataset+" has no fork profile")
	}
	release, f := c.lock(dataset)
	if f != nil {
		return f
	}
	released := false
	defer func() {
		if !released {
			release()
		}
	}()
	prior, f := c.readRecords(dataset)
	if f != nil {
		return f
	}
	// An empty --doc-id is absent (the fork's `if args.doc_id:`).
	var docIDs []string
	if docID != nil && *docID != "" {
		docIDs = []string{*docID}
	} else if docIDs, err = c.Reads.DoneDocuments(ctx, dataset); err != nil {
		return failErr("db", err)
	}
	fresh := []*pyvalue.Dict{}
	scanned := map[string]bool{}
	for _, id := range docIDs {
		records, scan, f := c.exportDocument(ctx, kb, profile, id)
		if f != nil {
			return f
		}
		if scan {
			fresh = append(fresh, records...)
			scanned[id] = true
		}
	}
	merged, err := MergeExport(prior, fresh, scanned)
	if err != nil {
		return failErr("merge", err)
	}
	if dropped := len(prior) - (len(merged) - len(fresh)); dropped > 0 {
		common.Info(fmt.Sprintf("dropped %d stale records of %d scanned documents", dropped, len(scanned)))
	}
	if err := c.Store.WriteArtifactRecords(dataset, merged); err != nil {
		return failErr("store", err)
	}
	release()
	released = true
	// gold_summary reads the file the write replaced, after the release.
	written, f := c.readRecords(dataset)
	if f != nil {
		return f
	}
	summary := store.GoldSummary(dataset, written)
	path, err := c.Store.ArtifactPath(dataset)
	if err != nil {
		return failErr("store", err)
	}
	common.Info(fmt.Sprintf("exported %d candidates from %d document(s) to %s — %s", len(fresh), len(docIDs), path,
		pyvalue.Repr(summary)))
	count := func(k string) string {
		v, _ := summary.Get(k)
		return pyvalue.Str(v)
	}
	fmt.Fprintf(c.Stdout, "Abstain candidates exported: %s total (%s unlabelled, %s merge, %s split, %s unsure). "+
		"Label the 'label' field in %s.\n", count("total"), count("unlabelled"), count("merge"), count("split"),
		count("unsure"), path)
	return nil
}

// exportDocument is the per-document loop body (export :56-81): the
// re-checks in the fork's order (found, in the dataset, DONE) and the
// generation (D20) skip with a warning; a scanned document's records come from
// one sidecar call, whose every failure aborts the export.
func (c *Commands) exportDocument(ctx context.Context, kb *entity.Knowledgebase, profile *entity.ForkDatasetProfile,
	docID string) ([]*pyvalue.Dict, bool, *failure) {
	doc, err := c.Reads.Document(ctx, docID)
	if err != nil {
		return nil, false, failErr("db", err)
	}
	if doc == nil {
		common.Warn(fmt.Sprintf("document %s not found — skipping", docID))
		return nil, false, nil
	}
	if doc.KbID != kb.ID {
		common.Warn(fmt.Sprintf("document %s does not belong to kb %s — skipping", docID, kb.ID))
		return nil, false, nil
	}
	status, logID, err := c.Reads.IngestionStatus(ctx, docID)
	if err != nil {
		return nil, false, failErr("db", err)
	}
	if status != common.COMPLETED {
		common.Warn(fmt.Sprintf("document %s is not DONE (status=%s) — skipping", docID, status))
		return nil, false, nil
	}
	if logID == nil || *logID == "" {
		common.Warn(fmt.Sprintf("document %s has no parse generation (pipeline_log_id) — skipping", docID))
		return nil, false, nil
	}
	docConfig, err := c.Reads.DocumentConfig(ctx, docID)
	if err != nil {
		return nil, false, failErr("db", err)
	}
	parserConfig, kbParserConfig := forkrun.PlanConfigs(profile, docConfig)
	parserJSON, err := json.Marshal(parserConfig)
	if err != nil {
		return nil, false, failErr("config", err)
	}
	kbParserJSON, err := json.Marshal(kbParserConfig)
	if err != nil {
		return nil, false, failErr("config", err)
	}
	name := ""
	if doc.Name != nil {
		name = *doc.Name
	}
	requestID := "abstain-export-" + kb.ID + "-" + docID + "-" + strconv.FormatInt(c.Now().UnixNano(), 10)
	request := visioncanonical.AbstainExportRequest{RequestID: requestID,
		Scope:    visioncanonical.AbstainExportScope{TenantID: kb.TenantID, KBID: kb.ID, DocID: docID},
		Settings: c.Settings, ParserConfig: parserJSON, KBParserConfig: kbParserJSON, Name: name, ParseGeneration: *logID}
	// The dry run's vision read names the dataset's vision collection of the
	// generation readKB read: the export holds no lock or fence that a
	// snapshot read would pair with (P-RC267 U3 G1).
	call, err := c.Sidecar.AbstainExport(ctx, request, forkrun.AbstainExportAttempt{TenantID: kb.TenantID, Collection: forkrun.TenantCollection(kb.TenantID),
		KBID: kb.ID, DocID: docID, TaskID: requestID, Generation: *logID, VisionGeneration: kb.VisionGeneration})
	if f := callFailure(docID, call, err); f != nil {
		return nil, false, f
	}
	return call.Result.Records, true, nil
}

// callFailure reads one call: a spawn or call error, a gateway refusal (a
// wiring bug: the attempt admits reads only, or only the admitted keys) and a
// missing result each fail the command, before any write.
func callFailure(scope string, call *forkrun.AbstainCall, err error) *failure {
	switch {
	case err != nil:
		return fail("sidecar", scope+": "+err.Error())
	case call == nil:
		return fail("sidecar", scope+": no call")
	case call.Refusal != nil:
		return fail("gateway_refused", scope+": "+call.Refusal.Error())
	case call.Err != nil:
		return fail("sidecar", scope+": "+call.Err.Error())
	case call.Result == nil:
		return fail("sidecar", scope+": no result")
	}
	return nil
}

// AB is run_abstain_ab.py (§3.4 A/B): model is --model as typed, language
// --language.
func (c *Commands) AB(ctx context.Context, dataset, model, language string) int {
	return c.exit(c.ab(ctx, dataset, model, language))
}

func (c *Commands) ab(ctx context.Context, dataset, model, language string) *failure {
	kb, f := c.readKB(ctx, dataset)
	if f != nil {
		return f
	}
	release, f := c.lock(dataset)
	if f != nil {
		return f
	}
	released := false
	defer func() {
		if !released {
			release()
		}
	}()
	records, f := c.readRecords(dataset)
	if f != nil {
		return f
	}
	labelled := store.LabelledRecords(records)
	if len(labelled) == 0 {
		fmt.Fprintf(c.Stdout, "No labelled abstain candidates for %s — run ragflow_server --fork-abstain=export and label them first.\n",
			dataset)
		return &failure{silent: true}
	}
	for _, record := range labelled {
		if _, ok := visioncanonical.AbstainRecordKey(record); !ok {
			key, _ := record.Get("candidate_key")
			return fail("abstain_record", pyvalue.Repr(key))
		}
	}
	slot, unresolvable, f := c.resolveModel(ctx, kb.TenantID, model)
	if f != nil {
		return f
	}
	keys, f := c.objectKeys(ctx, kb.ID, labelled)
	if f != nil {
		return f
	}
	requestID := "abstain-ab-" + kb.ID + "-" + strconv.FormatInt(c.Now().UnixNano(), 10)
	request := visioncanonical.AbstainABRequest{RequestID: requestID,
		Scope: visioncanonical.AbstainABScope{TenantID: kb.TenantID, KBID: kb.ID}, ModelID: model, Language: language,
		VLMModelConfig: slot, VLMUnresolvable: unresolvable, ObjectKeys: keys, Records: labelled}
	call, err := c.Sidecar.AbstainAB(ctx, request, forkrun.AbstainABAttempt{TenantID: kb.TenantID, Collection: forkrun.TenantCollection(kb.TenantID),
		KBID: kb.ID, TaskID: requestID, GetObject: c.GetObject, ObjectExists: c.ObjectExists})
	if f := callFailure(dataset, call, err); f != nil {
		return f
	}
	result := call.Result
	if result.AllLaneOff {
		common.Error(fmt.Sprintf("model %s did not resolve to a valid IMAGE2TEXT bundle — the lane did NOT run "+
			"(all candidates lane_off); the A/B below is not a real result.", pyvalue.Repr(model)), nil)
	}
	// The stdout is built before the write: a malformed ab_result fails with
	// S5 unchanged.
	out, err := abStdout(model, result.ABResult)
	if err != nil {
		return failErr("ab_result", err)
	}
	if err := c.Store.WriteABResult(dataset, ABPayload(dataset, model, c.Now(), result.Decisions, result.ABResult)); err != nil {
		return failErr("store", err)
	}
	release()
	released = true
	fmt.Fprintln(c.Stdout, out)
	return nil
}

// resolveModel is the A/B's slot rule (Decision 9, 12): a model that strips
// to empty sends no slot; a refused model sends vlm_unresolvable; any other
// resolution error fails the command; a resolved slot gets the chat mode's
// endpoint and must reach an endpoint of fork_sidecar.abstain.endpoints
// before anything is spawned (pin A1).
func (c *Commands) resolveModel(ctx context.Context, tenantID, model string) (*visioncanonical.ChatModelConfig, bool, *failure) {
	ref := pyvalue.Strip(model)
	if ref == "" {
		return nil, false, nil
	}
	slot, err := c.Models.Image2TextConfig(ctx, tenantID, ref)
	switch {
	case errors.Is(err, forkrun.ErrVLMModelRefused):
		return nil, true, nil
	case err != nil:
		return nil, false, failErr("model", err)
	case slot.Ref != ref || slot.ModelType != visioncanonical.VLMModelType:
		return nil, false, fail("model", fmt.Sprintf("model %q resolved to %q (%s)", ref, slot.Ref, slot.ModelType))
	}
	if slot, err = forkrun.ChatEndpoint(slot, c.ChatMode, c.ChatStubURL); err != nil {
		return nil, false, failErr("model", err)
	}
	// The reader's 512-character bound on profile and runtime_model_name
	// (validAbstainSlot), before the request is built; no identifier bound on
	// the base, which the abstain reader does not apply.
	if err := forkrun.SlotNames(slot); err != nil {
		return nil, false, failErr("model", err)
	}
	if c.ChatMode == visioncanonical.ChatModeCloud {
		if err := c.ChatKey(); err != nil {
			return nil, false, failErr("model", err)
		}
	}
	endpoint, ok := visioncanonical.AbstainModelEndpoint(slot)
	if !ok {
		return nil, false, fail("abstain_model_endpoint", "model "+ref+" has no derivable endpoint")
	}
	for _, allowed := range c.Endpoints {
		if allowed == endpoint {
			return &slot, false, nil
		}
	}
	return nil, false, fail("abstain_model_endpoint", endpoint+" is not in fork_sidecar.abstain.endpoints")
}

// objectKeys are the labelled records' crop keys the A/B admits (Decision 10,
// D21): each crop_img_ids entry split on its first hyphen
// (parse_storage_composite_id), in the dataset's bucket and in its object
// inventory, each once, in the records' order.
func (c *Commands) objectKeys(ctx context.Context, kbID string, records []*pyvalue.Dict) ([][2]string, *failure) {
	inventory, err := c.Reads.DatasetObjectInventory(ctx, kbID)
	if err != nil {
		return nil, failErr("db", err)
	}
	known := make(map[[2]string]bool, len(inventory))
	for _, key := range inventory {
		known[key] = true
	}
	keys := [][2]string{}
	seen := map[[2]string]bool{}
	for _, record := range records {
		crops, _ := record.Get("crop_img_ids")
		list, _ := crops.([]any)
		for _, item := range list {
			id, _ := item.(string)
			bucket, key, found := strings.Cut(id, "-")
			pair := [2]string{bucket, key}
			if !found || bucket != kbID || key == "" || !known[pair] || seen[pair] {
				continue
			}
			seen[pair] = true
			keys = append(keys, pair)
		}
	}
	return keys, nil
}

// abStdout is the script's stdout: json.dumps({"model", "n", "deltas",
// "p1_vlm": the four rates}, indent=2) with ensure_ascii (K16).
func abStdout(model string, ab *pyvalue.Dict) (string, error) {
	p1VLM, err := getItem(ab, "p1_vlm")
	if err != nil {
		return "", err
	}
	n, err := getItem(p1VLM, "n")
	if err != nil {
		return "", err
	}
	deltas, err := getItem(ab, "deltas")
	if err != nil {
		return "", err
	}
	rates := pyvalue.NewDict()
	for _, k := range []string{"false_merge_rate", "false_split_rate", "correct_merge_rate", "coverage"} {
		v, err := getItem(p1VLM, k)
		if err != nil {
			return "", err
		}
		rates.Set(k, v)
	}
	out := pyvalue.NewDict()
	out.Set("model", model)
	out.Set("n", n)
	out.Set("deltas", deltas)
	out.Set("p1_vlm", rates)
	return pyvalue.JSONDumpsIndent(out, true), nil
}
