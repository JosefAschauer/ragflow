package forkrun

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
)

// enrichmentVendoredFiles are the vendored fork files whose code produces an
// enrichment child's failure codes (unit 4 design §7.1): their digests come
// from the sidecar manifest.
var enrichmentVendoredFiles = []string{
	"rag/svr/task_executor_refactor/task_handler.py",
	"rag/svr/task_executor_refactor/artifact_enrichment.py",
	"rag/svr/task_executor.py",
	"api/db/services/llm_service.py",
	"rag/llm/cv_model.py",
	"rag/llm/chat_model.py",
	"rag/llm/embedding_model.py",
	"rag/llm/huggingface_retrieval_runtime.py",
	"rag/llm/vision_retrieval_model.py",
}

// enrichmentLabFiles are the lab's own enrichment boundary files under the
// sidecar directory, hashed from their bytes.
var enrichmentLabFiles = []string{"canonical.py", "canonical_bootstrap.py", "canonical_enrich.py", "canonical_index.py"}

// EnrichmentCodeIdentity is the enrichment code identity of the sidecar in
// dir (design §7.1): sha256 over the sha256 of each listed file, in list
// order, as hex. Never the ingestor binary: a rebuild that touches none of
// these files re-runs nothing.
func EnrichmentCodeIdentity(dir string, manifest []byte) (string, error) {
	var recorded struct {
		Files map[string]struct {
			SHA256 string `json:"sha256"`
		} `json:"files"`
	}
	if err := json.Unmarshal(manifest, &recorded); err != nil {
		return "", fmt.Errorf("fork profile: sidecar manifest: %w", err)
	}
	h := sha256.New()
	for _, name := range enrichmentVendoredFiles {
		entry, ok := recorded.Files[name]
		if !ok || entry.SHA256 == "" {
			return "", fmt.Errorf("fork profile: sidecar manifest has no %s", name)
		}
		fmt.Fprintf(h, "%s %s\n", name, entry.SHA256)
	}
	for _, name := range enrichmentLabFiles {
		data, err := os.ReadFile(filepath.Join(dir, name))
		if err != nil {
			return "", fmt.Errorf("fork profile: enrichment code identity: %w", err)
		}
		sum := sha256.Sum256(data)
		fmt.Fprintf(h, "%s %s\n", name, hex.EncodeToString(sum[:]))
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}
