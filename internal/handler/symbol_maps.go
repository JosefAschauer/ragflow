package handler

import (
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/server"
)

// symbolMapDirs is the fork's _symbol_map_dirs (coverage_api.py): the
// configured directories, then each RAGFLOW_SYMBOL_MAP_PATHS entry that is a
// directory.
func symbolMapDirs(configured []string) []string {
	dirs := append([]string(nil), configured...)
	for _, raw := range filepath.SplitList(os.Getenv("RAGFLOW_SYMBOL_MAP_PATHS")) {
		raw = strings.TrimSpace(raw)
		if raw == "" {
			continue
		}
		if info, err := os.Stat(raw); err == nil && info.IsDir() {
			dirs = append(dirs, raw)
		}
	}
	return dirs
}

// symbolMapNames is sorted(_available_symbol_maps()): the pathlib stems of
// the entries matching *.json (dot files included, ".json" names itself; a
// missing or unreadable directory contributes nothing), each name once.
func symbolMapNames(dirs []string) []string {
	seen := make(map[string]struct{})
	for _, dir := range dirs {
		entries, err := os.ReadDir(dir)
		if err != nil {
			continue
		}
		for _, entry := range entries {
			name := entry.Name()
			if !strings.HasSuffix(name, ".json") {
				continue
			}
			if stem := strings.TrimSuffix(name, ".json"); stem != "" {
				seen[stem] = struct{}{}
			} else {
				seen[name] = struct{}{}
			}
		}
	}
	names := make([]string, 0, len(seen))
	for name := range seen {
		names = append(names, name)
	}
	sort.Strings(names)
	return names
}

// ListSymbolMaps is the fork's GET /api/v1/symbol_maps (list_symbol_maps,
// coverage_api.py): the sorted names of the symbol maps the dataset settings
// can select.
func (h *DatasetsHandler) ListSymbolMaps(c *gin.Context) {
	var configured []string
	if cfg := server.GetConfig(); cfg != nil {
		configured = cfg.GetForkSidecarConfig().SymbolMapDirs
	}
	// get_json_result(data=sorted(names)): data is present even when empty.
	names := symbolMapNames(symbolMapDirs(configured))
	if names == nil {
		names = []string{}
	}
	common.ForkJSONResult(c, http.StatusOK, common.CodeSuccess, "success", names)
}
