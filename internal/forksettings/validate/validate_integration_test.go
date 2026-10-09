//go:build integration

package validate

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"ragflow/internal/forkquery/worker"
)

// The real validator in the lab runtime: it must run in a container with the
// ingestor's read-only mounts (/sidecar, /lab-python, /lab-assets, /lab-hf), as
// the sidecar's isolation requires. Environment:
//
//	FORK_VALIDATE_PYTHON   the lab interpreter (/lab-python/bin/python)
//	FORK_VALIDATE_SIDECAR  the sidecar directory (/sidecar)
func realClient(t *testing.T) *Client {
	t.Helper()
	python, sidecar := os.Getenv("FORK_VALIDATE_PYTHON"), os.Getenv("FORK_VALIDATE_SIDECAR")
	if python == "" || sidecar == "" {
		t.Skip("FORK_VALIDATE_PYTHON and FORK_VALIDATE_SIDECAR name the lab runtime")
	}
	pool, err := NewPool(worker.Config{Executable: python, Args: []string{"-B", filepath.Join(sidecar, "canonical_validate.py")},
		Env: []string{"PATH=/usr/bin:/bin"}, Dir: sidecar, Workers: 1, StartupBudget: 120 * time.Second,
		MaxRSSBytes: 1 << 30, RSSInterval: 100 * time.Millisecond, StopGrace: 5 * time.Second,
		RestartBackoff: time.Second, MaxRestartBackoff: 10 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	pool.Start()
	t.Cleanup(pool.Stop)
	return New(pool)
}

func run(t *testing.T, c *Client, kind Kind, body string, datasetID string) *Answer {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 150*time.Second)
	defer cancel()
	a, err := c.Validate(ctx, Request{Kind: kind, ContentType: ptr("application/json"), Body: []byte(body), DatasetID: datasetID})
	if err != nil {
		t.Fatalf("%s %s: %v", kind, body, err)
	}
	return a
}

func compact(t *testing.T, raw json.RawMessage) string {
	t.Helper()
	var buf bytes.Buffer
	if err := json.Compact(&buf, raw); err != nil {
		t.Fatal(err)
	}
	return buf.String()
}

func TestIntegrationRealValidator(t *testing.T) {
	c := realClient(t)
	const id = "0123456789ab11ef8123456789abcdef"

	// F9: the raw bytes reach the strict model (512.0 is a float).
	a := run(t, c, DatasetCreate, `{"name":"x","parser_config":{"chunk_token_num":512.0}}`, "")
	if a.OK || a.Stage != StageRequest || a.Message !=
		"Field: <parser_config.chunk_token_num> - Message: <Input should be a valid integer> - Value: <512.0>" {
		t.Errorf("strict float: %+v", a)
	}
	// Partial update with the path id injected and stripped (F8), the float spelling kept.
	a = run(t, c, DatasetUpdate, `{"dataset_id":"other","parser_config":{"vision_score_threshold":1}}`, id)
	if !a.OK || compact(t, a.Dump) != `{"parser_config":{"vision_score_threshold":1.0}}` || compact(t, a.Ext) != `{}` {
		t.Errorf("partial update: %+v %s", a, a.Dump)
	}
	a = run(t, c, DatasetUpdate, `{"name":"n"}`, "bad")
	if a.OK || a.Message != "Field: <dataset_id> - Message: <Invalid UUID format> - Value: <bad>" {
		t.Errorf("path id: %+v", a)
	}
	// F-SET-3: the model validator runs on the partial request.
	a = run(t, c, DatasetUpdate, `{"parser_config":{"enable_vision_rag":true}}`, id)
	if a.OK || a.Stage != StageRequest || a.Message != "Field: <parser_config> - Message: <Value error, vision_retrieval_id "+
		"or tenant_vision_retrieval_id is required when enable_vision_rag is true> - Value: <{'enable_vision_rag': True}>" {
		t.Errorf("partial model validator: %+v", a)
	}
	// Top-level ext: admitted keys validated, others refused by name.
	a = run(t, c, DatasetCreate, `{"name":"x","ext":{"description":"d"}}`, "")
	if !a.OK || compact(t, a.Ext) != `{"description":"d"}` {
		t.Errorf("ext admitted: %+v", a)
	}
	a = run(t, c, DatasetCreate, `{"name":"x","ext":{"tenant_id":"t"}}`, "")
	if a.OK || a.Stage != StageExt || a.RefusedKey != "tenant_id" || a.Reason != "unknown_field" {
		t.Errorf("ext refused: %+v", a)
	}
	// Document PATCH: the normalised raw body and the model's attributes.
	a = run(t, c, DocumentUpdate, `{"progress":1,"parser_config":{"raptor":{"threshold":0.2}}}`, "")
	if !a.OK || compact(t, a.DocumentBody) != `{"progress":1,"parser_config":{"raptor":{"clustering_threshold":0.2}}}` ||
		a.Model.Progress.String() != "1.0" || a.Model.ParserConfig == nil {
		t.Errorf("document: %+v %s", a, a.DocumentBody)
	}
	a = run(t, c, DocumentUpdate, `{"name":null}`, "")
	if a.OK || a.Stage != StageName {
		t.Errorf("null name: %+v", a)
	}
	// An exception the fork's route does not catch.
	ctx, cancel := context.WithTimeout(context.Background(), 150*time.Second)
	defer cancel()
	a, err := c.Validate(ctx, Request{Kind: DatasetCreate, ContentType: ptr("application/json"), Body: []byte("\xff")})
	if err != nil || a.Error == nil || a.Error.Type != "builtins.UnicodeDecodeError" {
		t.Errorf("undecodable body: %+v %v", a, err)
	}
}
