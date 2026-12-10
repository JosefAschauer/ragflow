package structure

import (
	"strings"

	"ragflow/internal/ingestion/component/knowledge_compiler/common"
)

// labIsChainKind reports whether kind models a strict linear chain of
// entities (one predecessor, one successor, no cycles): list and timeline.
func labIsChainKind(kind Type) bool {
	return kind == TypeList || kind == Type("timeline")
}

// labPostprocessKind runs the kind-specific cleanup after chain validation:
// timeline drops the entity rows no surviving relation references.
func labPostprocessKind(kind Type, rows []common.Product) []common.Product {
	if kind == Type("timeline") {
		return dropIsolatedTimelineEntities(rows)
	}
	return rows
}

// dropIsolatedTimelineEntities mirrors cleanup_timeline_isolated_entities:
// for the timeline kind, entity rows not referenced by any relation endpoint
// are dropped. The in-memory port runs it after all merges/rewrites (the
// ES version schedules it after every flush for the same reason: a
// later relation can still reference the entity).
func dropIsolatedTimelineEntities(rows []common.Product) []common.Product {
	connected := map[string]bool{}
	for _, row := range rows {
		if e, ok := chainExtractEdge(row); ok {
			connected[strings.ToLower(e.From)] = true
			connected[strings.ToLower(e.To)] = true
		}
	}
	out := make([]common.Product, 0, len(rows))
	for _, row := range rows {
		if kind, _ := row.Meta["kind"].(string); kind == "entity" {
			if !connected[strings.ToLower(entityNameValue(row))] {
				continue
			}
		}
		out = append(out, row)
	}
	return out
}
