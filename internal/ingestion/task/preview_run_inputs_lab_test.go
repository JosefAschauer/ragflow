package task

import (
	"context"
	"encoding/json"
	"strings"
	"sync"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/agent/runtime"
	"ragflow/internal/ingestion/component/globals"
)

// previewRunProbe records what the File and Parser components of a preview
// run receive.
type previewRunProbe struct {
	mu           sync.Mutex
	fileInputs   map[string]any
	fileChunkCap int
	fileOut      map[string]any
	parserParams map[string]any
	parserInputs map[string]any
}

type probeComponent struct {
	invoke func(ctx context.Context, db *gorm.DB, inputs map[string]any) (map[string]any, error)
}

func (p *probeComponent) Invoke(ctx context.Context, db *gorm.DB, inputs map[string]any) (map[string]any, error) {
	return p.invoke(ctx, db, inputs)
}

func copyInputs(in map[string]any) map[string]any {
	out := make(map[string]any, len(in))
	for k, v := range in {
		out[k] = v
	}
	return out
}

// TestRunPipelineWithDSL_PreviewInputsReachTheRun pins S6 at the unit tier:
// the real runPipelineWithDSL (no injected run function) on a preview context
// hands the run the preview inputs. The File component receives the uploaded
// bytes, name and file_type, and resolves them without a document row; the
// chunk cap is seeded into the run's globals; the Parser is compiled with the
// 2-page cap. The real File component runs; the Parser is a recorder.
func TestRunPipelineWithDSL_PreviewInputsReachTheRun(t *testing.T) {
	if runtime.DefaultFactory() == nil {
		runtime.InstallDefaultRegistryFactory()
	}
	realFactory := runtime.DefaultFactory()
	t.Cleanup(func() { runtime.SetDefaultFactory(realFactory) })

	probe := &previewRunProbe{}
	runtime.SetDefaultFactory(func(name string, params map[string]any) (runtime.Component, error) {
		switch name {
		case "File":
			inner, err := realFactory(name, params)
			if err != nil {
				return nil, err
			}
			return &probeComponent{invoke: func(ctx context.Context, db *gorm.DB, inputs map[string]any) (map[string]any, error) {
				out, err := inner.Invoke(ctx, db, inputs)
				probe.mu.Lock()
				probe.fileInputs = copyInputs(inputs)
				probe.fileChunkCap = globals.DebugChunkCap(ctx)
				probe.fileOut = out
				probe.mu.Unlock()
				return out, err
			}}, nil
		case "Parser":
			probe.mu.Lock()
			probe.parserParams = params
			probe.mu.Unlock()
			return &probeComponent{invoke: func(_ context.Context, _ *gorm.DB, inputs map[string]any) (map[string]any, error) {
				probe.mu.Lock()
				probe.parserInputs = copyInputs(inputs)
				probe.mu.Unlock()
				return map[string]any{"chunks": []map[string]any{{"text": "parsed"}}}, nil
			}}, nil
		}
		return realFactory(name, params)
	})

	const dsl = `{"dsl": {
		"components": {
			"File": {"obj": {"component_name": "File", "params": {}}, "downstream": ["Parser:A"]},
			"Parser:A": {"obj": {"component_name": "Parser", "params": {}}, "upstream": ["File"]}
		},
		"path": ["File", "Parser:A"],
		"graph": {"nodes": []}
	}}`
	body := []byte("%PDF-1.4 preview bytes")
	exec, err := NewPipelineExecutor(NewDebugTaskContext("t1", "canvas-1", "doc.pdf", body), "canvas-1", 0, testPipelineDeps())
	if err != nil {
		t.Fatalf("NewPipelineExecutor: %v", err)
	}
	if _, _, err := exec.runPipelineWithDSL(context.Background(), dsl); err != nil {
		t.Fatalf("runPipelineWithDSL on a preview context: %v", err)
	}

	probe.mu.Lock()
	defer probe.mu.Unlock()
	if b, _ := probe.fileInputs["binary"].([]byte); string(b) != string(body) {
		t.Errorf("File input binary = %#v, want the uploaded bytes", probe.fileInputs["binary"])
	}
	if probe.fileInputs["name"] != "doc.pdf" || probe.fileInputs["file_type"] != "pdf" {
		t.Errorf("File input name/file_type = %v/%v, want doc.pdf/pdf", probe.fileInputs["name"], probe.fileInputs["file_type"])
	}
	if b, _ := probe.fileOut["binary"].([]byte); string(b) != string(body) {
		t.Errorf("File output binary = %#v, want the uploaded bytes (resolved without a document row)", probe.fileOut["binary"])
	}
	if probe.fileChunkCap != DebugChunkCapDefault {
		t.Errorf("chunk cap in the run globals = %d, want %d", probe.fileChunkCap, DebugChunkCapDefault)
	}
	if probe.parserInputs == nil {
		t.Error("the Parser did not run")
	}
	raw, _ := json.Marshal(probe.parserParams)
	if !strings.Contains(string(raw), `"pages":[[1,2]]`) {
		t.Errorf("Parser params lack the preview page cap [[1,2]]: %s", raw)
	}
}
