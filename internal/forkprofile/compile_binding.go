package forkprofile

import (
	"context"
	"fmt"
	"slices"

	"ragflow/internal/entity"
	"ragflow/internal/forksettings"
	"ragflow/internal/pyvalue"

	"gorm.io/gorm"
)

// CompileBinding is a fork document's knowledge-compilation binding: the
// template ids its effective parser config binds, in prod's order, and the
// config's llm_id.
//
// The effective config is the document's fork_document_config row when it
// has one (even an empty config), else the dataset profile's. The config's
// compilation_template_group_id (top level, else the legacy ext form) names
// groups; each resolves, as prod's resolve_template_ids does, to its valid
// templates in create_time order, and a group that is missing, of another
// tenant, invalid or empty resolves to nothing, without an error: a stale
// group compiles nothing. The upstream-only keys compilation_template_id and
// compilation_template_group_ids are never read.
type CompileBinding struct {
	TemplateIDs []string
	LLMID       string
}

// Bound reports whether the document binds at least one template.
func (b CompileBinding) Bound() bool { return len(b.TemplateIDs) > 0 }

// forkRowBatch is the most document ids one fork-row query carries.
const forkRowBatch = 1000

// ReadCompileBinding reads the binding of the document docID of dataset kbID
// for tenantID: ReadCompileBindings for the one document. A dataset without a
// fork profile, and fork mode off, give the zero binding. A database error
// returns the zero binding and the error.
func ReadCompileBinding(ctx context.Context, db *gorm.DB, tenantID, kbID, docID string) (CompileBinding, error) {
	bindings, err := ReadCompileBindings(ctx, db, tenantID, kbID, []string{docID})
	if err != nil {
		return CompileBinding{}, err
	}
	return bindings[docID], nil
}

// ReadCompileBindings reads the bindings of the documents docIDs of dataset
// kbID for tenantID, by the rule of ReadCompileBinding, in one profile read,
// fork-row reads of at most 1000 ids, and one group resolution per distinct
// group list. Every requested document has an entry (the zero binding when it
// binds nothing). A dataset without a fork profile, and fork mode off, give an
// empty map. A database error returns no map and the error.
func ReadCompileBindings(ctx context.Context, db *gorm.DB, tenantID, kbID string, docIDs []string) (map[string]CompileBinding, error) {
	profile, err := Of(ctx, db, kbID)
	if err != nil {
		return nil, fmt.Errorf("read the fork profile of dataset %s: %w", kbID, err)
	}
	if profile == nil {
		return map[string]CompileBinding{}, nil
	}
	ids := slices.Compact(slices.Sorted(slices.Values(docIDs)))
	rows := make(map[string]map[string]any, len(ids))
	for batch := range slices.Chunk(ids, forkRowBatch) {
		// A projection, not the entity: the single-creator pin
		// (TestForkDocumentConfigHasOneCreator) refuses an entity-typed variable.
		var found []struct {
			DocID        string         `gorm:"column:doc_id"`
			ParserConfig entity.JSONMap `gorm:"column:parser_config"`
		}
		if err := db.WithContext(ctx).Table("fork_document_config").Select("doc_id, parser_config").
			Where("doc_id IN ?", batch).Find(&found).Error; err != nil {
			return nil, fmt.Errorf("read the fork configs of %d documents of dataset %s: %w", len(batch), kbID, err)
		}
		for _, row := range found {
			rows[row.DocID] = map[string]any(row.ParserConfig)
		}
	}
	resolved := map[string][]string{}
	out := make(map[string]CompileBinding, len(ids))
	for _, docID := range ids {
		// forkrun.PlanConfigs' rule, restated: forkrun imports this package.
		effective := map[string]any(profile.ParserConfig)
		if row, ok := rows[docID]; ok {
			effective = row
		}
		if effective == nil {
			effective = map[string]any{}
		}
		var groups []string
		for _, id := range forksettings.TemplateGroupIDs(effective) {
			groups = append(groups, id.(string))
		}
		key := fmt.Sprintf("%q", groups)
		templateIDs, ok := resolved[key]
		if !ok {
			if templateIDs, err = resolveTemplateIDs(ctx, db, tenantID, groups); err != nil {
				return nil, err
			}
			resolved[key] = templateIDs
		}
		binding := CompileBinding{TemplateIDs: slices.Clone(templateIDs)}
		if llm, ok := effective["llm_id"].(string); ok {
			binding.LLMID = pyvalue.Strip(llm)
		}
		out[docID] = binding
	}
	return out, nil
}

// resolveTemplateIDs ports _parser_config_compilation_template_ids: for each
// group in order, its valid templates by create_time (none when the group is
// not a valid group of tenantID), each id once, first position kept.
func resolveTemplateIDs(ctx context.Context, db *gorm.DB, tenantID string, groupIDs []string) ([]string, error) {
	var out []string
	seen := map[string]bool{}
	for _, group := range groupIDs {
		var found []string
		if err := groupQuery(db.WithContext(ctx), tenantID, group).Pluck("id", &found).Error; err != nil {
			return nil, fmt.Errorf("read compilation template group %s: %w", group, err)
		}
		if len(found) == 0 {
			continue
		}
		var templates []string
		if err := templatesQuery(db.WithContext(ctx), group).Pluck("id", &templates).Error; err != nil {
			return nil, fmt.Errorf("read the templates of compilation template group %s: %w", group, err)
		}
		for _, id := range templates {
			if !seen[id] {
				seen[id] = true
				out = append(out, id)
			}
		}
	}
	return out, nil
}

// groupQuery selects the group's id when it is a valid group of the tenant.
func groupQuery(db *gorm.DB, tenantID, groupID string) *gorm.DB {
	return db.Model(&entity.CompilationTemplateGroup{}).
		Where("id = ? AND tenant_id = ? AND status = ?", groupID, tenantID, string(entity.StatusValid))
}

// templatesQuery selects the valid templates of a group in creation order.
func templatesQuery(db *gorm.DB, groupID string) *gorm.DB {
	return db.Model(&entity.CompilationTemplate{}).
		Where("group_id = ? AND status = ?", groupID, string(entity.StatusValid)).
		Order("create_time ASC")
}
