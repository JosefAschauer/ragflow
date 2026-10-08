package forkrun

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
)

// factoryCatalogManifestKey is the vendored catalog's path in the sidecar
// manifest; factoryCatalogFile is where it lies under the sidecar directory.
const (
	factoryCatalogManifestKey = "conf/llm_factories.json"
	factoryCatalogFile        = "vendor/conf/llm_factories.json"
	// catalogDefaultMaxTokens is what the fork's _resolve_factory_max_tokens
	// returns for a model the catalog does not list (or lists without max_tokens).
	catalogDefaultMaxTokens = 8192
)

// FactoryCatalog is the factory catalog the fork reads for a model without its
// own max_tokens: the sidecar's vendored conf/llm_factories.json, the very file
// settings.FACTORY_LLM_INFOS is loaded from there.
type FactoryCatalog struct {
	// tokens maps factory name to model name to the listed max_tokens (the
	// fork's default for an entry that lists none).
	tokens map[string]map[string]int
	// names are the listed factory names, with or without models.
	names map[string]bool
}

// LoadFactoryCatalog reads <dir>/vendor/conf/llm_factories.json and checks it
// against the manifest's recorded size and sha256 of that file, so the catalog
// Go resolves max_tokens from is the one the vendored fork loads.
func LoadFactoryCatalog(dir string, manifest []byte) (*FactoryCatalog, error) {
	var recorded struct {
		Files map[string]struct {
			Bytes  int64  `json:"bytes"`
			SHA256 string `json:"sha256"`
		} `json:"files"`
	}
	if err := json.Unmarshal(manifest, &recorded); err != nil {
		return nil, fmt.Errorf("fork profile: sidecar manifest: %w", err)
	}
	want, ok := recorded.Files[factoryCatalogManifestKey]
	if !ok {
		return nil, fmt.Errorf("fork profile: sidecar manifest has no %s", factoryCatalogManifestKey)
	}
	data, err := os.ReadFile(filepath.Join(dir, factoryCatalogFile))
	if err != nil {
		return nil, fmt.Errorf("fork profile: read factory catalog: %w", err)
	}
	sum := sha256.Sum256(data)
	if int64(len(data)) != want.Bytes || hex.EncodeToString(sum[:]) != want.SHA256 {
		return nil, fmt.Errorf("fork profile: %s differs from the sidecar manifest", factoryCatalogFile)
	}
	return parseFactoryCatalog(data)
}

func parseFactoryCatalog(data []byte) (*FactoryCatalog, error) {
	var parsed struct {
		Factories []struct {
			Name string `json:"name"`
			LLM  []struct {
				Name      string           `json:"llm_name"`
				MaxTokens *json.RawMessage `json:"max_tokens"`
			} `json:"llm"`
		} `json:"factory_llm_infos"`
	}
	if err := json.NewDecoder(bytes.NewReader(data)).Decode(&parsed); err != nil || len(parsed.Factories) == 0 {
		return nil, errors.New("fork profile: factory catalog is not a factory_llm_infos list")
	}
	catalog := &FactoryCatalog{tokens: map[string]map[string]int{}, names: map[string]bool{}}
	for _, factory := range parsed.Factories {
		catalog.names[factory.Name] = true
		for _, model := range factory.LLM {
			tokens := int64(catalogDefaultMaxTokens)
			if model.MaxTokens != nil {
				raw := string(*model.MaxTokens)
				var err error
				if tokens, err = strconv.ParseInt(raw, 10, 64); err != nil || tokens < 0 || tokens > 1<<31 {
					return nil, fmt.Errorf("fork profile: factory catalog %s/%s has max_tokens %s", factory.Name, model.Name, raw)
				}
			}
			if catalog.tokens[factory.Name] == nil {
				catalog.tokens[factory.Name] = map[string]int{}
			}
			// The fork returns the first listed match, with its default when the
			// entry lists no max_tokens.
			if _, seen := catalog.tokens[factory.Name][model.Name]; !seen {
				catalog.tokens[factory.Name][model.Name] = int(tokens)
			}
		}
	}
	return catalog, nil
}

// HasFactory reports a factory the catalog lists (the provider names of
// TenantLLMService.split_model_name_and_factory).
func (c *FactoryCatalog) HasFactory(name string) bool { return c.names[name] }

// MaxTokens is the fork's _resolve_factory_max_tokens: the catalog's max_tokens
// for the model of the factory named exactly as the reference spells it
// (case-sensitive, not the stored provider name), else 8192. A listed value of 0
// is returned as is; callers refuse it.
func (c *FactoryCatalog) MaxTokens(factory, model string) int {
	if tokens, ok := c.tokens[factory][model]; ok {
		return tokens
	}
	return catalogDefaultMaxTokens
}
