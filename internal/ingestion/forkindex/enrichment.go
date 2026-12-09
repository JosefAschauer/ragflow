package forkindex

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"strings"

	"ragflow/internal/engine/qdrant"
)

// The fork's artifact enrichment (task_handler._run_artifact_enrichment and
// the refactored task executor's artifact_enrichment.py) runs unmodified in the
// sidecar's fork-enrich mode against this gateway. An Enrichment attempt admits
// exactly the writes that run makes, scoped to one document: group points in
// the text and vision collections (W1, W2), member stamps and their clearing
// (W5, W6), deletes of the document's stale groups (W3, W4), the group display
// panel (W7), the version stamp (W8) and the VLM decisions (W9). Canonical
// chunks, rollback objects and the TOC are not part of such an attempt, so
// every canonical check falls through to the enrichment branch.
//
// Two id sets per point, never one: the fork's external id (xxh64 hex, payload
// "id") and the HTTP point id (uuid5 of it, qdrant_conn._to_qdrant_point_id).
// Checks on an HTTP points list compare storage ids; checks on a payload list
// compare external ids.

// EnrichmentAttempt is the scope of one artifact-enrichment attempt, computed
// by Go under the document's run lease before the sidecar call.
type EnrichmentAttempt struct {
	// Generation is the parse generation the enrichment row belongs to (the
	// ingestion task's pipeline_log_id); the document routes compare the live
	// document against it.
	Generation string `json:"generation"`
	// ExpectedVersion is the row's expected artifact_enrichment_version; the
	// stamp route writes exactly this value. Empty only on a dry run.
	ExpectedVersion string `json:"expected_version,omitempty"`
	// TextChunkIDs are the external ids of every text point of the document
	// that is neither a group nor compiled: the members a group may name and
	// the only points a stamp may touch.
	TextChunkIDs []string `json:"text_chunk_ids"`
	// VisionPointIDs are the external ids of the document's vision points: the
	// regions a vision group may name.
	VisionPointIDs []string `json:"vision_point_ids,omitempty"`
	// VLM is the lane's model, nil when the lane is off; only then are the
	// decisions routes admitted. It never opens the LLM cache route.
	VLM *ChatModel `json:"vlm,omitempty"`
	// DryRun admits the read allow-list only: every write is refused before
	// any check runs.
	DryRun bool `json:"dry_run,omitempty"`
}

// EnrichmentDocument is the live state of the document behind an enrichment
// attempt, read through Gateway.Document for /enrichment/document and the stamp.
type EnrichmentDocument struct {
	// Completed is whether the document's ingestion task is COMPLETED.
	Completed bool
	// Generation is that ingestion task's pipeline_log_id.
	Generation string
	// Done is whether document.progress == 1.
	Done bool
	// Version is the stored artifact_enrichment_version ("" for NULL).
	Version string
}

// Decision is one settled decision of the fork's _DecisionStore: merge, split
// or abstain; IDs the merged member ids, nil (JSON null) otherwise. Model is the
// attempt's VLM name, set by the gateway on a write.
type Decision struct {
	Decision string
	IDs      []string
	Model    string
}

// DecisionStore keeps a document's settled VLM decisions (SQL, purged with the
// document). Get reports whether the field is stored.
type DecisionStore interface {
	Get(ctx context.Context, kbID, docID, field string) (Decision, bool, error)
	Put(ctx context.Context, kbID, docID, field string, decision Decision) error
}

// Names and shapes of the fork's enrichment writes (artifact_enrichment.py,
// vision_rag.py, task_handler.py).
const (
	visionScopeGroup  = "group"
	groupIDField      = "artifact_group_id"
	groupOrdField     = "artifact_group_ord"
	groupKindField    = "artifact_group_kind"
	groupRegionsField = "artifact_group_region_ids"
	maxDecisionBytes  = 1 << 20
)

var (
	// hexID16 is the fork's xxh64 hexdigest: chunk, group and decision ids.
	hexID16 = regexp.MustCompile(`^[0-9a-f]{16}$`)
	// displayKey is the group display panel object key (GROUP_DISPLAY_VERSION v3).
	displayKey = regexp.MustCompile(`^[0-9a-f]{16}\.display\.v3$`)
	// versionText is the stamp value's shape (expected_artifact_enrichment_version).
	versionText      = regexp.MustCompile(`^[0-9A-Za-z.]{1,32}$`)
	settledDecisions = map[string]struct{}{"merge": {}, "split": {}, "abstain": {}}
)

// dryRunReads is the read allow-list of a dry-run attempt: the loader and
// discovery need these and nothing else (design Q2).
var dryRunReads = []struct {
	method  string
	pattern *regexp.Regexp
}{
	{http.MethodGet, regexp.MustCompile(`^/qdrant/?$`)},
	{http.MethodGet, regexp.MustCompile(`^/qdrant/collections/[^/]+$`)},
	{http.MethodGet, regexp.MustCompile(`^/qdrant/collections/[^/]+/exists$`)},
	{http.MethodPost, regexp.MustCompile(`^/qdrant/collections/[^/]+/points$`)},
	{http.MethodPost, regexp.MustCompile(`^/qdrant/collections/[^/]+/points/(count|scroll)$`)},
	{http.MethodGet, regexp.MustCompile(`^/state/.+$`)},
	{http.MethodGet, regexp.MustCompile(`^/objects/get$`)},
	{http.MethodGet, regexp.MustCompile(`^/objects/exists$`)},
}

func dryRunRead(method, path string) bool {
	for _, read := range dryRunReads {
		if read.method == method && read.pattern.MatchString(path) {
			return true
		}
	}
	return false
}

// initEnrichment validates the enrichment part of the attempt and derives the
// id sets the checks compare against.
func (g *Gateway) initEnrichment() error {
	a, e := g.attempt, g.attempt.Enrichment
	if len(a.Chunks) != 0 || len(a.Objects) != 0 || a.Chat != nil {
		return errors.New("forkindex: an enrichment attempt carries no canonical chunks, rollback objects or chat model")
	}
	if e.Generation == "" {
		return errors.New("forkindex: enrichment attempt without a parse generation")
	}
	if e.ExpectedVersion == "" && !e.DryRun {
		return errors.New("forkindex: enrichment attempt without an expected version")
	}
	if e.ExpectedVersion != "" && !versionText.MatchString(e.ExpectedVersion) {
		return errors.New("forkindex: invalid expected enrichment version")
	}
	if e.VLM != nil {
		if _, ok := llmCacheNamespace(e.VLM.Mode); !ok || e.VLM.Name == "" || e.VLM.InputLimit <= 0 {
			return errors.New("forkindex: invalid VLM model")
		}
	}
	g.textChunks = make(map[string]struct{}, len(e.TextChunkIDs))
	g.textStorage = make(map[string]struct{}, len(e.TextChunkIDs))
	for _, id := range e.TextChunkIDs {
		storage, err := qdrant.StorageID(id)
		if err != nil || id == "" {
			return fmt.Errorf("forkindex: text chunk id %q: invalid", id)
		}
		g.textChunks[id] = struct{}{}
		g.textStorage[pointKey(storage)] = struct{}{}
	}
	g.visionPoints = make(map[string]struct{}, len(e.VisionPointIDs))
	for _, id := range e.VisionPointIDs {
		if id == "" {
			return errors.New("forkindex: empty vision point id")
		}
		g.visionPoints[id] = struct{}{}
	}
	name, err := qdrant.VisionName(a.TenantID, a.KBID, int64(a.VisionGeneration))
	if err != nil {
		return fmt.Errorf("forkindex: vision collection of this attempt: %w", err)
	}
	g.visionReadName = name
	return nil
}

// Stamp returns the version the stamp route wrote (the column was updated or
// already held it), or "" when no stamp was accepted.
func (g *Gateway) Stamp() string {
	g.mu.Lock()
	defer g.mu.Unlock()
	return g.stamp
}

// checkGroupPoint judges one group point (W1 in the text collection, W2 in the
// vision collection): the fork's required keys and values, membership inside
// the document, the uuid5 binding of the point id, and the vector map of its
// collection. Other payload keys are forwarded.
func (g *Gateway) checkGroupPoint(point map[string]any, vision bool) error {
	payload, ok := point["payload"].(map[string]any)
	if !ok {
		return errors.New("group point: no payload")
	}
	gid, ok := payload["id"].(string)
	if ok {
		if _, chunk := g.textChunks[gid]; chunk {
			// W10: the fork's heading-prefix re-embed re-upserts an existing chunk.
			return errors.New("heading-prefix rollback: re-upsert of an existing chunk of the document is not admitted")
		}
	}
	if !ok || !hexID16.MatchString(gid) {
		return errors.New("group point: payload id is not a 16-hex group id")
	}
	if pointKey(point["id"]) != pointKey(visionStorageID(gid)) {
		return errors.New("group point: point id is not uuid5 of the payload id")
	}
	if payload["kb_id"] != g.attempt.KBID || payload["doc_id"] != g.attempt.DocID {
		return errors.New("group point: outside this attempt's dataset or document")
	}
	if payload[visionScopeField] != visionScopeGroup {
		return errors.New("group point: " + visionScopeField + " is not group")
	}
	if kind, ok := payload[groupKindField].(string); !ok || kind == "" {
		return errors.New("group point: " + groupKindField + " missing")
	}
	if payload[groupIDField] != gid {
		return errors.New("group point: " + groupIDField + " is not the payload id")
	}
	if available, ok := payload["available_int"].(json.Number); !ok || available.String() != "1" {
		return errors.New("group point: available_int is not the number 1")
	}
	imgID, ok := payload["img_id"]
	if !ok {
		return errors.New("group point: img_id missing")
	}
	if imgID != "" {
		return errors.New("group point: img_id is not empty")
	}
	members, err := stringList(payload[visionSourceField])
	if err != nil || len(members) == 0 {
		return errors.New("group point: " + visionSourceField + " missing or not a nonempty string list")
	}
	for _, member := range members {
		if _, ok := g.textChunks[member]; !ok {
			return errors.New("group point: member outside the document's text chunks")
		}
	}
	display, ok := payload["display_img_id"].(string)
	if !ok {
		return errors.New("group point: display_img_id missing")
	}
	if display != "" {
		if err := g.checkDisplayImage(gid, display); err != nil {
			return err
		}
	}
	if !vision {
		_, err := textVectorShape(point)
		return err
	}
	regions, err := stringList(payload[groupRegionsField])
	if err != nil || len(regions) == 0 {
		return errors.New("vision group point: " + groupRegionsField + " missing or not a nonempty string list")
	}
	for _, region := range regions {
		if _, ok := g.visionPoints[region]; !ok {
			return errors.New("vision group point: region outside the document's vision points")
		}
	}
	vector, err := StrictObject(point["vector"], visionDenseVector, visionLateVector, visionGlobalVector, sparseVector)
	if err != nil || vector[visionDenseVector] == nil || vector[visionLateVector] == nil || vector[sparseVector] == nil {
		return errors.New("vision group point vectors must be the fork's vision_dense, vision_late and sparse (vision_global optional)")
	}
	return nil
}

// checkDisplayImage requires a group's display_img_id to be <kb_id>-<gid>.display.v3
// of this very group (_stitch_group_display puts the panel under the gid's key)
// and the panel to have been stored by this attempt through /objects/put.
func (g *Gateway) checkDisplayImage(gid, display string) error {
	key := gid + ".display.v3"
	if display != g.attempt.KBID+"-"+key {
		return errors.New("group point: display_img_id is not <kb_id>-<gid>.display.v3 of this group")
	}
	g.mu.Lock()
	_, stored := g.putStored[[2]string{g.attempt.KBID, key}]
	g.mu.Unlock()
	if !stored {
		return errors.New("group point: display panel was not put by this attempt")
	}
	return nil
}

// putKey admits an /objects/put key: a group display panel on an enrichment
// attempt, an image unit of the range otherwise.
func (g *Gateway) putKey(key string) bool {
	if g.attempt.Enrichment != nil {
		return displayKey.MatchString(key)
	}
	return g.imageUnit(key)
}

// checkStampPoints admits a payload write's points: storage ids of the
// document's text chunks only.
func (g *Gateway) checkStampPoints(value any) error {
	ids, ok := value.([]any)
	if !ok || len(ids) == 0 {
		return errors.New("payload write must list point ids")
	}
	for _, id := range ids {
		if _, ok := g.textStorage[pointKey(id)]; !ok {
			return errors.New("payload write of a point outside the document's text chunks")
		}
	}
	return nil
}

// journaledGroup reports whether this attempt wrote the group point of gid in
// either collection (a vision group stamps its members on the text index).
func (g *Gateway) journaledGroup(gid string) bool {
	key := pointKey(visionStorageID(gid))
	g.mu.Lock()
	defer g.mu.Unlock()
	for _, collection := range []string{g.attempt.Collection, g.attempt.VisionCollection} {
		if collection == "" {
			continue
		}
		if _, ok := g.written[journalKey{collection, key}]; ok {
			return true
		}
	}
	return false
}

// checkPayloadSet admits the fork's member stamp (set_payload_fields, W5):
// {points, payload} with the payload exactly {artifact_group_id, artifact_group_ord},
// the group one this attempt wrote, the ordinal a non-negative integer.
func (g *Gateway) checkPayloadSet(_ context.Context, body any, _ []string) error {
	set, err := StrictObject(body, "points", "payload")
	if err != nil || len(set) != 2 {
		return errors.New("payload set must be {points, payload}")
	}
	if err := g.checkStampPoints(set["points"]); err != nil {
		return err
	}
	fields, err := StrictObject(set["payload"], groupIDField, groupOrdField)
	if err != nil || len(fields) != 2 {
		return errors.New("member stamp must set exactly " + groupIDField + " and " + groupOrdField)
	}
	gid, ok := fields[groupIDField].(string)
	if !ok || !g.journaledGroup(gid) {
		return errors.New("member stamp names a group this attempt did not write")
	}
	ord, ok := fields[groupOrdField].(json.Number)
	if !ok {
		return errors.New("member stamp ordinal is not a number")
	}
	if n, err := ord.Int64(); err != nil || n < 0 {
		return errors.New("member stamp ordinal is not a non-negative integer")
	}
	return nil
}

// checkPayloadDelete admits the fork's stamp clear (delete_payload_fields, W6):
// {points, keys} with exactly the two stamp keys.
func (g *Gateway) checkPayloadDelete(_ context.Context, body any, _ []string) error {
	del, err := StrictObject(body, "points", "keys")
	if err != nil || len(del) != 2 {
		return errors.New("payload delete must be {points, keys}")
	}
	if err := g.checkStampPoints(del["points"]); err != nil {
		return err
	}
	keys, err := stringList(del["keys"])
	if err != nil || len(keys) != 2 || keys[0] == keys[1] {
		return errors.New("stamp clear must delete exactly " + groupIDField + " and " + groupOrdField)
	}
	for _, key := range keys {
		if key != groupIDField && key != groupOrdField {
			return errors.New("stamp clear must delete exactly " + groupIDField + " and " + groupOrdField)
		}
	}
	return nil
}

// checkGroupDelete judges a delete of ids this attempt did not write (W3 text
// twin, W4 stale-group GC): each must be absent from the collection or be a
// group point of this document, read back from Qdrant.
func (g *Gateway) checkGroupDelete(ctx context.Context, collection string, ids []any) error {
	payloads, err := g.retrievePayloads(ctx, collection, ids)
	if err != nil {
		return &backendError{"delete check could not read the points: " + err.Error()}
	}
	for _, payload := range payloads {
		if payload["kb_id"] != g.attempt.KBID || payload["doc_id"] != g.attempt.DocID || payload[visionScopeField] != visionScopeGroup {
			return errors.New("delete of a point that is not a group of this document")
		}
	}
	return nil
}

// retrievePayloads reads the payloads of the named points; absent points are
// not returned.
func (g *Gateway) retrievePayloads(ctx context.Context, collection string, ids []any) ([]map[string]any, error) {
	body, err := json.Marshal(map[string]any{"ids": ids, "with_payload": true, "with_vectors": false})
	if err != nil {
		return nil, err
	}
	status, _, response, err := g.forward(ctx, http.MethodPost, "/collections/"+collection+"/points", "", "application/json", body)
	if err != nil {
		return nil, err
	}
	if status/100 != 2 {
		return nil, fmt.Errorf("qdrant answered %d", status)
	}
	var parsed struct {
		Result []struct {
			Payload map[string]any `json:"payload"`
		} `json:"result"`
	}
	decoder := json.NewDecoder(bytes.NewReader(response))
	decoder.UseNumber()
	if err := decoder.Decode(&parsed); err != nil {
		return nil, err
	}
	payloads := make([]map[string]any, 0, len(parsed.Result))
	for _, record := range parsed.Result {
		if record.Payload == nil {
			record.Payload = map[string]any{}
		}
		payloads = append(payloads, record.Payload)
	}
	return payloads, nil
}

// serveObjectExists answers the fork's STORAGE_IMPL.obj_exist for an object in
// ObjectKeys of an enrichment or abstain attempt.
func (g *Gateway) serveObjectExists(w http.ResponseWriter, r *http.Request) {
	if g.attempt.Enrichment == nil && !g.attempt.Abstain {
		g.refuse(w, http.StatusForbidden, "object exists is admitted on an enrichment or abstain attempt only")
		return
	}
	if r.Method != http.MethodGet {
		g.refuse(w, http.StatusMethodNotAllowed, "object exists method not admitted")
		return
	}
	bucket, key, err := objectQuery(r)
	if err != nil {
		g.refuseErr(w, http.StatusForbidden, err)
		return
	}
	if _, ok := g.objectKeys[[2]string{bucket, key}]; !ok {
		g.refuse(w, http.StatusForbidden, "object outside this attempt's readable set")
		return
	}
	if g.ObjectExists == nil {
		g.refuse(w, http.StatusForbidden, "object reads are not available")
		return
	}
	exists, err := g.ObjectExists(r.Context(), bucket, key)
	if err != nil {
		g.recordBackend(ResourceObjects, "object exists read failed: "+err.Error())
		g.refuse(w, http.StatusBadGateway, "object exists read failed")
		return
	}
	if g.attempt.Enrichment != nil {
		g.noteResourceOK(ResourceObjects)
	}
	writeJSON(w, map[string]any{"exists": exists})
}

// serveEnrichment dispatches the /enrichment/ routes of an enrichment attempt.
func (g *Gateway) serveEnrichment(w http.ResponseWriter, r *http.Request) {
	if g.attempt.Enrichment == nil {
		g.refuse(w, http.StatusForbidden, "enrichment route on an index attempt")
		return
	}
	path := strings.TrimPrefix(r.URL.Path, "/enrichment/")
	switch {
	case path == "document":
		g.serveEnrichmentDocument(w, r)
	case path == "lease":
		g.serveEnrichmentLease(w, r)
	case path == "version":
		g.serveEnrichmentVersion(w, r)
	case path == "resource":
		g.serveEnrichmentResource(w, r)
	case strings.HasPrefix(path, "decisions/"):
		g.serveDecision(w, r, strings.TrimPrefix(path, "decisions/"))
	default:
		g.refuse(w, http.StatusNotFound, "unknown endpoint")
	}
}

// documentCurrent reports whether the live document is still the one the
// attempt was built for: its ingestion task COMPLETED on the attempt's
// generation and the document at progress 1 (design Q4).
func (g *Gateway) documentCurrent(doc EnrichmentDocument) bool {
	return doc.Completed && doc.Done && doc.Generation == g.attempt.Enrichment.Generation
}

// serveEnrichmentDocument answers the fork's DocumentService.get_by_id during
// the enrichment run: run "3" (DONE) while the document is current, else "1";
// process_begin_at the attempt's generation; the stored version, which the
// fork's rows-changed-0 stamp path compares (task_handler.py:905-913).
func (g *Gateway) serveEnrichmentDocument(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		g.refuse(w, http.StatusMethodNotAllowed, "enrichment document method not admitted")
		return
	}
	if g.Document == nil {
		g.refuse(w, http.StatusForbidden, "document reads are not available")
		return
	}
	doc, err := g.Document(r.Context())
	if err != nil {
		g.recordBackend(ResourceStore, "document read failed: "+err.Error())
		g.refuse(w, http.StatusBadGateway, "document read failed")
		return
	}
	g.noteResourceOK(ResourceStore)
	run := "1"
	if g.documentCurrent(doc) {
		run = "3"
	}
	writeJSON(w, map[string]any{"run": run, "process_begin_at": g.attempt.Enrichment.Generation, "artifact_enrichment_version": doc.Version})
}

// serveEnrichmentLease answers the fork's lock renew: 200 while the document's
// run lease is held, 409 once it is lost (not a refusal of the request).
func (g *Gateway) serveEnrichmentLease(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		g.refuse(w, http.StatusMethodNotAllowed, "enrichment lease method not admitted")
		return
	}
	if g.LeaseAlive == nil {
		g.refuse(w, http.StatusForbidden, "lease state is not available")
		return
	}
	held := g.LeaseAlive()
	if !held {
		w.WriteHeader(http.StatusConflict)
	}
	writeJSON(w, map[string]any{"held": held})
}

// serveEnrichmentVersion is the fork's update_by_id(artifact_enrichment_version)
// (W8): the value must be the row's expected version, the document must still
// be current (the fork's re-check right before the stamp), and the coordinator
// writes the column. It answers the rows changed: 0 when the column already
// held the value, which the fork accepts as a stamped document. A stale
// document answers 409 {"stale":true}; a cancelled attempt answers the plain
// 409 refusal text, which the sidecar keeps retryable.
func (g *Gateway) serveEnrichmentVersion(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPut {
		g.refuse(w, http.StatusMethodNotAllowed, "enrichment version method not admitted")
		return
	}
	if g.WriteVersion == nil || g.Document == nil {
		g.refuse(w, http.StatusForbidden, "version writes are not available")
		return
	}
	req, err := readStrictObject(r.Body, "version")
	if err != nil || len(req) != 1 {
		g.refuse(w, http.StatusForbidden, "version body must be {version}")
		return
	}
	version := req["version"]
	if !versionText.MatchString(version) {
		g.refuse(w, http.StatusForbidden, "version is not an enrichment version")
		return
	}
	if version != g.attempt.Enrichment.ExpectedVersion {
		g.refuse(w, http.StatusForbidden, "version differs from the row's expected version "+g.attempt.Enrichment.ExpectedVersion)
		return
	}
	if !g.beginMutation() {
		g.refuse(w, http.StatusConflict, "attempt cancelled or stopping")
		return
	}
	defer g.endMutation()
	doc, err := g.Document(r.Context())
	if err != nil {
		g.recordBackend(ResourceStore, "document read failed: "+err.Error())
		g.refuse(w, http.StatusBadGateway, "document read failed")
		return
	}
	if !g.documentCurrent(doc) {
		// A reparse, stop or failure since the claim: the fork abandons without a
		// stamp. Not a verdict on the request, so not a refusal. The JSON body
		// {"stale":true} tells it apart from the retryable cancel 409 above.
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusConflict)
		_ = json.NewEncoder(w).Encode(map[string]any{"stale": true})
		return
	}
	changed, err := g.WriteVersion(r.Context(), version)
	if err != nil {
		g.recordBackend(ResourceStore, "version write failed: "+err.Error())
		g.refuse(w, http.StatusBadGateway, "version write failed")
		return
	}
	g.mu.Lock()
	g.stamp = version
	g.mu.Unlock()
	writeJSON(w, map[string]any{"updated": changed})
}

// serveDecision is the fork's _DecisionStore (W9) over the attempt's store:
// GET answers {found, decision, ids}; PUT stores {decision, ids} with decision
// merge, split or abstain and ids a string list or null. The lane must be on.
func (g *Gateway) serveDecision(w http.ResponseWriter, r *http.Request, field string) {
	e := g.attempt.Enrichment
	if !hexID16.MatchString(field) {
		g.refuse(w, http.StatusForbidden, "decision field is not a 16-hex id")
		return
	}
	if e.VLM == nil {
		g.refuse(w, http.StatusForbidden, "this attempt has no VLM lane")
		return
	}
	if g.Decisions == nil {
		g.refuse(w, http.StatusForbidden, "decisions are not available")
		return
	}
	ctx := r.Context()
	switch r.Method {
	case http.MethodGet:
		decision, found, err := g.Decisions.Get(ctx, g.attempt.KBID, g.attempt.DocID, field)
		if err != nil {
			g.recordBackend(ResourceStore, "decision read failed: "+err.Error())
			g.refuse(w, http.StatusBadGateway, "decision read failed")
			return
		}
		if !found {
			writeJSON(w, map[string]any{"found": false})
			return
		}
		writeJSON(w, map[string]any{"found": true, "decision": decision.Decision, "ids": decision.IDs})
	case http.MethodPut:
		decision, err := readDecision(r.Body)
		if err != nil {
			g.refuseErr(w, http.StatusForbidden, err)
			return
		}
		decision.Model = e.VLM.Name
		if !g.beginMutation() {
			g.refuse(w, http.StatusConflict, "attempt cancelled or stopping")
			return
		}
		defer g.endMutation()
		if err := g.Decisions.Put(ctx, g.attempt.KBID, g.attempt.DocID, field, decision); err != nil {
			g.recordBackend(ResourceStore, "decision write failed: "+err.Error())
			g.refuse(w, http.StatusBadGateway, "decision write failed")
			return
		}
		writeJSON(w, map[string]any{"stored": true})
	default:
		g.refuse(w, http.StatusMethodNotAllowed, "decision method not admitted")
	}
}

// readDecision parses a bounded strict {decision, ids} body.
func readDecision(body io.Reader) (Decision, error) {
	raw, err := io.ReadAll(io.LimitReader(body, maxDecisionBytes+1))
	if err != nil || len(raw) > maxDecisionBytes {
		return Decision{}, errors.New("decision body too large")
	}
	parsed, err := StrictJSON(raw)
	if err != nil {
		return Decision{}, errors.New("decision body is not strict JSON")
	}
	fields, err := StrictObject(parsed, "decision", "ids")
	if err != nil || len(fields) != 2 {
		return Decision{}, errors.New("decision body must be {decision, ids}")
	}
	value, ok := fields["decision"].(string)
	if _, settled := settledDecisions[value]; !ok || !settled {
		return Decision{}, errors.New("decision must be merge, split or abstain")
	}
	decision := Decision{Decision: value}
	if fields["ids"] != nil {
		ids, err := stringList(fields["ids"])
		if err != nil {
			return Decision{}, errors.New("decision ids must be a string list or null")
		}
		decision.IDs = ids
	}
	return decision, nil
}
