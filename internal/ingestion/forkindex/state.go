package forkindex

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
)

// readStrictObject reads a bounded strict JSON object with string fields.
func readStrictObject(body io.Reader, allowed ...string) (map[string]string, error) {
	raw, err := io.ReadAll(io.LimitReader(body, 1<<20))
	if err != nil {
		return nil, err
	}
	parsed, err := StrictJSON(raw)
	if err != nil {
		return nil, err
	}
	fields, err := StrictObject(parsed, allowed...)
	if err != nil {
		return nil, err
	}
	out := make(map[string]string, len(fields))
	for key, value := range fields {
		s, ok := value.(string)
		if !ok {
			return nil, errors.New("expected string field " + key)
		}
		out[key] = s
	}
	return out, nil
}

// serveState backs the fork's SqlMigrationStateStore seams
// (_database_records/_insert/_update/_delete) for exactly this attempt's
// collection: GET lists rows, POST inserts, PUT updates, DELETE deletes.
func (g *Gateway) serveState(w http.ResponseWriter, r *http.Request) {
	name := strings.TrimPrefix(r.URL.Path, "/state/")
	if name != g.stateName {
		g.refuse(w, http.StatusForbidden, "foreign migration state")
		return
	}
	ctx := r.Context()
	if r.Method == http.MethodGet {
		rows, err := g.state.Get(ctx, name)
		if err != nil {
			g.refuse(w, http.StatusInternalServerError, "state read failed")
			return
		}
		records := make([]map[string]string, 0, len(rows))
		for _, row := range rows {
			records = append(records, map[string]string{"value": row.Value, "source": row.Source, "data_type": row.DataType})
		}
		writeJSON(w, map[string]any{"records": records})
		return
	}
	if g.attempt.VisualGraph != nil {
		// The visual-graph build only reads the migration state (its insert and
		// delete check it); it never migrates the tenant collection.
		g.refuse(w, http.StatusForbidden, "a visual-graph attempt writes no migration state")
		return
	}
	if g.Shared {
		g.refuseShared(w, r.Method+" migration state")
		return
	}
	if !g.beginMutation() {
		g.refuse(w, http.StatusConflict, "attempt cancelled or stopping")
		return
	}
	defer g.endMutation()
	var err error
	switch r.Method {
	case http.MethodPost, http.MethodPut:
		var row StateRow
		if row, err = g.readStateRecord(name, r.Body); err != nil {
			g.refuseErr(w, http.StatusForbidden, err)
			return
		}
		if r.Method == http.MethodPost {
			err = g.state.Insert(ctx, row)
		} else {
			err = g.state.Update(ctx, row)
		}
	case http.MethodDelete:
		err = g.state.Delete(ctx, name)
	default:
		g.refuse(w, http.StatusMethodNotAllowed, "state method not admitted")
		return
	}
	if err != nil {
		g.refuse(w, http.StatusInternalServerError, "state write failed")
		return
	}
	writeJSON(w, map[string]any{"ok": true})
}

// readStateRecord requires the fork's source and data type and a JSON object
// value naming this attempt's collection.
func (g *Gateway) readStateRecord(name string, body io.Reader) (StateRow, error) {
	record, err := readStrictObject(body, "value", "source", "data_type")
	if err != nil {
		return StateRow{}, errors.New("invalid state record")
	}
	if record["source"] != stateSource || record["data_type"] != stateDataType {
		return StateRow{}, errors.New("state record source or data type differs from the fork's")
	}
	value, err := StrictJSON([]byte(record["value"]))
	if err != nil {
		return StateRow{}, errors.New("state value must be strict JSON")
	}
	state, ok := value.(map[string]any)
	if !ok || state["collection"] != g.attempt.Collection {
		return StateRow{}, errors.New("state value must name this attempt's collection")
	}
	return StateRow{Name: name, Value: record["value"], Source: record["source"], DataType: record["data_type"]}, nil
}

// serveCheckpoint replaces this attempt's task chunk_ids checkpoint (PUT), as the
// fork's TaskService.update_chunk_ids does, and reads it back (GET). The first
// write saves the prior value for compensation. A replace, never a server-side
// append: the fork writes the merged string itself, and a server-side append
// would apply twice on redelivery.
func (g *Gateway) serveCheckpoint(w http.ResponseWriter, r *http.Request) {
	switch r.Method {
	case http.MethodGet:
		g.serveCheckpointRead(w, r)
		return
	case http.MethodPut:
	default:
		g.refuse(w, http.StatusMethodNotAllowed, "checkpoint method not admitted")
		return
	}
	req, err := readStrictObject(r.Body, "task_id", "chunk_ids")
	if err != nil || req["task_id"] != g.attempt.TaskID {
		g.refuse(w, http.StatusForbidden, "checkpoint not admitted")
		return
	}
	if !g.beginMutation() {
		g.refuse(w, http.StatusConflict, "attempt cancelled or stopping")
		return
	}
	defer g.endMutation()
	ctx := r.Context()
	g.mu.Lock()
	defer g.mu.Unlock()
	if !g.checkpointSet {
		prior, err := g.tasks.ChunkIDs(ctx, g.attempt.TaskID)
		if err != nil {
			g.refuse(w, http.StatusInternalServerError, "checkpoint read failed")
			return
		}
		g.checkpointWas, g.checkpointSet = prior, true
	}
	ids := req["chunk_ids"]
	if err := g.tasks.SetChunkIDs(ctx, g.attempt.TaskID, &ids); err != nil {
		g.refuse(w, http.StatusInternalServerError, "checkpoint write failed")
		return
	}
	writeJSON(w, map[string]any{"ok": true})
}

// serveCheckpointRead returns the chunk_ids this attempt's task has recorded,
// the read behind the fork's TaskService.get_by_id on the append path (a TOC
// chunk joins the ids the main insert wrote). It serves only the attempt's own
// task, takes no mutation fence and changes nothing. The value is the stored
// string, or null for SQL NULL.
func (g *Gateway) serveCheckpointRead(w http.ResponseWriter, r *http.Request) {
	query := r.URL.Query()
	if len(query) != 1 || len(query["task_id"]) != 1 || query["task_id"][0] != g.attempt.TaskID {
		g.refuse(w, http.StatusForbidden, "checkpoint read not admitted")
		return
	}
	ids, err := g.tasks.ChunkIDs(r.Context(), g.attempt.TaskID)
	if err != nil {
		g.refuse(w, http.StatusInternalServerError, "checkpoint read failed")
		return
	}
	writeJSON(w, map[string]any{"chunk_ids": ids})
}

// serveObjectDelete admits the fork's insertion-rollback image deletes for
// this attempt's own objects.
func (g *Gateway) serveObjectDelete(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		g.refuse(w, http.StatusMethodNotAllowed, "object delete method not admitted")
		return
	}
	req, err := readStrictObject(r.Body, "bucket", "key")
	if err != nil {
		g.refuse(w, http.StatusForbidden, "object delete not admitted")
		return
	}
	if _, ok := g.objects[[2]string{req["bucket"], req["key"]}]; !ok {
		g.refuse(w, http.StatusForbidden, "object outside this attempt")
		return
	}
	if !g.beginMutation() {
		g.refuse(w, http.StatusConflict, "attempt cancelled or stopping")
		return
	}
	defer g.endMutation()
	if err := g.remove(r.Context(), req["bucket"], req["key"]); err != nil {
		g.refuse(w, http.StatusInternalServerError, "object delete failed")
		return
	}
	writeJSON(w, map[string]any{"ok": true})
}

// serveDocumentStatus answers the fork's DocumentService.get_by_id at insert
// time with the document's live status, and records it as the availability
// the attempt's inserts must carry.
func (g *Gateway) serveDocumentStatus(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		g.refuse(w, http.StatusMethodNotAllowed, "document status method not admitted")
		return
	}
	status := "0"
	if g.docEnabled.Load() {
		status = "1"
	}
	if g.Status != nil {
		live, err := g.Status(r.Context())
		if err != nil || (live != "0" && live != "1") {
			g.refuse(w, http.StatusInternalServerError, "document status read failed")
			return
		}
		status = live
		g.docEnabled.Store(live == "1")
	}
	writeJSON(w, map[string]any{"status": status})
}

func writeJSON(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(v)
}

// Compensate undoes a failed or cancelled attempt: it deletes the points the
// attempt may have written in the text and vision collections, removes the
// objects it may have put through /objects/put, and restores the task
// checkpoint (including SQL NULL). Call it only after Stop has returned nil.
// Migration state is left as the fork left it; a collection that reached
// phase complete stays ready (and empty of this attempt's points). An
// enrichment attempt has no compensation (its run is idempotent and converges
// by re-running; its journal exists for the checks and the audit log), so
// Compensate refuses it instead of undoing admitted work.
func (g *Gateway) Compensate(ctx context.Context) error {
	if g.attempt.VisualGraph != nil {
		return errors.New("forkindex: a visual-graph attempt has no compensation (its coordinator wipes the rows)")
	}
	if g.attempt.Enrichment != nil {
		return errors.New("forkindex: an enrichment attempt has no compensation")
	}
	var errs []error
	for _, collection := range []string{g.attempt.Collection, g.attempt.VisionCollection} {
		if collection == "" {
			continue
		}
		if err := g.deleteJournalled(ctx, collection); err != nil {
			errs = append(errs, err)
		}
	}
	for _, object := range g.compensationObjects() {
		if g.remove == nil {
			errs = append(errs, errors.New("forkindex: no object remover"))
			break
		}
		if err := g.remove(ctx, object[0], object[1]); err != nil {
			errs = append(errs, fmt.Errorf("forkindex: compensating object delete %s/%s failed", object[0], object[1]))
		}
	}
	g.mu.Lock()
	restore, prior := g.checkpointSet, g.checkpointWas
	g.mu.Unlock()
	if restore {
		if err := g.tasks.SetChunkIDs(ctx, g.attempt.TaskID, prior); err != nil {
			errs = append(errs, errors.New("forkindex: checkpoint restore failed"))
		}
	}
	return errors.Join(errs...)
}

// compensationObjects is every object the attempt may have put. The rollback
// set (canonical objects Go stored before the index call) is not removed: a
// retried index attempt reads them again, and the purge owns them.
func (g *Gateway) compensationObjects() [][2]string {
	g.mu.Lock()
	defer g.mu.Unlock()
	seen := map[[2]string]struct{}{}
	var out [][2]string
	for _, set := range []map[[2]string]struct{}{g.putJournal} {
		for object := range set {
			if _, dup := seen[object]; !dup {
				seen[object] = struct{}{}
				out = append(out, object)
			}
		}
	}
	return out
}

// deleteJournalled deletes the journalled points of one collection.
func (g *Gateway) deleteJournalled(ctx context.Context, collection string) error {
	ids := g.journalled(collection)
	if len(ids) == 0 {
		return nil
	}
	points := make([]any, 0, len(ids))
	for _, id := range ids {
		if strings.Trim(id, "0123456789") == "" {
			points = append(points, json.Number(id))
		} else {
			points = append(points, id)
		}
	}
	body, _ := json.Marshal(map[string]any{"points": points})
	path := "/collections/" + collection + "/points/delete"
	status, _, _, err := g.forward(ctx, http.MethodPost, path, "wait=true", "application/json", body)
	if g.OnForward != nil {
		g.OnForward(http.MethodPost, path, "wait=true", body, status)
	}
	if err != nil || status/100 != 2 {
		return errors.New("forkindex: compensating point delete failed")
	}
	return nil
}
