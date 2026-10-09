package labdata

import (
	"errors"
	"fmt"
	"regexp"
	"strings"
)

// The statements the export sends to production MySQL, each declared once.
// SelectGuard admits a statement only when it matches one of these shapes
// exactly, and ProdMySQL.Select takes a template plus its values, so no other
// text can reach the connection. A placeholder admits only its value class:
//
//	{id}    one quoted 32-hex id: 'abc…'
//	{ids}   a parenthesized list of quoted 32-hex ids: ('abc…','def…')
//	{hex}   one bare 32-hex id, inside a literal of the template
//	{int}   an unsigned decimal integer of at most 19 digits
//	{names} a comma-separated list of quoted names, each of nameClass
//
// No class admits a quote, a backslash, a parenthesis, an operator or a
// non-ASCII character, so every value is one literal (or a number) that ends
// where the template says, and an admitted statement holds no free-form text.
var (
	// selectSessionCheck reads the session state the export relies on:
	// read-only, and utf8mb4 on the wire as negotiated in the handshake.
	selectSessionCheck = newSelectTemplate("SELECT @@session.transaction_read_only AS ro, @@session.character_set_client AS cs_client, " +
		"@@session.character_set_connection AS cs_connection, @@session.character_set_results AS cs_results")
	selectDatasetsByName  = newSelectTemplate("SELECT * FROM knowledgebase WHERE tenant_id = {id} AND name IN ({names}) ORDER BY name")
	selectParsedDocuments = newSelectTemplate("SELECT * FROM document WHERE kb_id = {id} AND run = '3' ORDER BY id")
	selectDocumentStates  = newSelectTemplate("SELECT id, run, progress, chunk_num, update_time FROM document WHERE id IN {ids}")
	selectDatasetStates   = newSelectTemplate("SELECT * FROM knowledgebase WHERE id IN {ids}")
	selectActiveTasks     = newSelectTemplate("SELECT COUNT(*) AS n FROM task WHERE doc_id IN {ids} " +
		"AND progress >= 0 AND progress < 1 AND update_time > {int}")
	// selectTaskStates reads the dataset-level tasks the selected
	// knowledgebase rows name in their *_task_id columns (a visual-graph build
	// runs under doc_id graph_raptor_x, so selectActiveTasks never sees it).
	selectTaskStates     = newSelectTemplate("SELECT id, progress, update_time FROM task WHERE id IN {ids}")
	selectFile2Documents = newSelectTemplate("SELECT * FROM file2document WHERE document_id IN {ids} ORDER BY id")
	selectFiles          = newSelectTemplate("SELECT * FROM file WHERE id IN {ids} ORDER BY id")
	selectTenant         = newSelectTemplate("SELECT * FROM tenant WHERE id = {id}")
	selectUser           = newSelectTemplate("SELECT id, nickname, create_time, create_date, update_time, update_date FROM user WHERE id = {id}")
	selectUserTenant     = newSelectTemplate("SELECT * FROM user_tenant WHERE user_id = {id} AND tenant_id = {id} AND role = 'owner'")
	selectProvider       = newSelectTemplate("SELECT * FROM tenant_model_provider WHERE tenant_id = {id} AND provider_name = 'HuggingFace'")
	selectInstance       = newSelectTemplate("SELECT id, instance_name, provider_id, status, extra, create_time, create_date, update_time, update_date " +
		"FROM tenant_model_instance WHERE provider_id = {id} AND instance_name = 'default'")
	selectTenantModels = newSelectTemplate("SELECT * FROM tenant_model WHERE instance_id = {id} AND (id IN {ids} OR model_name IN ({names})) ORDER BY id")
	// The text collection's lexical-migration setting: the literal is
	// "qdrant.text_lexical_migration." + textCollection(tenant).
	selectLexicalMigration = newSelectTemplate("SELECT * FROM system_settings WHERE name = 'qdrant.text_lexical_migration.ragflow_{hex}'")
)

// selectTemplates is every statement shape SelectGuard admits, in
// declaration order; newSelectTemplate appends to it.
var selectTemplates []*selectTemplate

// selectTemplate is one statement shape: its literal segments with one
// placeholder between each pair, and the anchored pattern derived from them.
type selectTemplate struct {
	text    string
	literal []string
	slots   []string
	pattern *regexp.Regexp
}

// nameClass is a dataset or model name: ASCII letters, digits, space, '_',
// '.', '/' and '-' (Psychology, TCM, music, jinaai/jina-embeddings-v4,
// vidore/colqwen2.5-v0.2). A name outside it fails the export closed.
const nameClass = `[A-Za-z0-9 _./-]{1,128}`

var (
	hexID          = regexp.MustCompile(`\A[0-9a-f]{32}\z`)
	nameValue      = regexp.MustCompile(`\A` + nameClass + `\z`)
	slotPattern    = regexp.MustCompile(`\{[a-z]+\}`)
	slotExpression = map[string]string{
		"{id}":    `'[0-9a-f]{32}'`,
		"{ids}":   `\('[0-9a-f]{32}'(?:,'[0-9a-f]{32}')*\)`,
		"{hex}":   `[0-9a-f]{32}`,
		"{int}":   `[0-9]{1,19}`,
		"{names}": `'` + nameClass + `'(?:,'` + nameClass + `')*`,
	}
)

// newSelectTemplate parses a template, compiles its shape and registers it.
// It is called only from the package-level declarations above.
func newSelectTemplate(text string) *selectTemplate {
	t := &selectTemplate{text: text}
	var expr strings.Builder
	expr.WriteString(`\A`)
	end := 0
	for _, loc := range slotPattern.FindAllStringIndex(text, -1) {
		slot := text[loc[0]:loc[1]]
		class, ok := slotExpression[slot]
		if !ok {
			panic(fmt.Sprintf("labdata: template %q: unknown placeholder %s", text, slot))
		}
		t.literal = append(t.literal, text[end:loc[0]])
		t.slots = append(t.slots, slot)
		expr.WriteString(regexp.QuoteMeta(text[end:loc[0]]))
		expr.WriteString(class)
		end = loc[1]
	}
	t.literal = append(t.literal, text[end:])
	expr.WriteString(regexp.QuoteMeta(text[end:]))
	expr.WriteString(`\z`)
	t.pattern = regexp.MustCompile(expr.String())
	selectTemplates = append(selectTemplates, t)
	return t
}

// render fills the placeholders in order: {id} and {hex} take a string,
// {ids} and {names} a non-empty []string, {int} an int64. A value outside its
// class is refused here, before any statement exists.
func (t *selectTemplate) render(args ...any) (string, error) {
	if len(args) != len(t.slots) {
		return "", fmt.Errorf("template %.60q takes %d values, got %d", t.text, len(t.slots), len(args))
	}
	var out strings.Builder
	for i, slot := range t.slots {
		out.WriteString(t.literal[i])
		value, err := renderSlot(slot, args[i])
		if err != nil {
			return "", fmt.Errorf("template %.60q value %d: %w", t.text, i+1, err)
		}
		out.WriteString(value)
	}
	out.WriteString(t.literal[len(t.slots)])
	return out.String(), nil
}

func renderSlot(slot string, arg any) (string, error) {
	switch slot {
	case "{id}", "{hex}":
		id, ok := arg.(string)
		if !ok || !hexID.MatchString(id) {
			return "", fmt.Errorf("%v is not a 32-hex id", arg)
		}
		if slot == "{hex}" {
			return id, nil
		}
		return "'" + id + "'", nil
	case "{ids}", "{names}":
		values, ok := arg.([]string)
		if !ok || len(values) == 0 {
			return "", fmt.Errorf("%v is not a non-empty list", arg)
		}
		valid := hexID
		if slot == "{names}" {
			valid = nameValue
		}
		quoted := make([]string, len(values))
		for i, v := range values {
			if !valid.MatchString(v) {
				return "", fmt.Errorf("%q is outside the %s class", v, slot)
			}
			quoted[i] = "'" + v + "'"
		}
		if slot == "{ids}" {
			return "(" + strings.Join(quoted, ",") + ")", nil
		}
		return strings.Join(quoted, ","), nil
	case "{int}":
		n, ok := arg.(int64)
		if !ok || n < 0 {
			return "", fmt.Errorf("%v is not an unsigned int64", arg)
		}
		return fmt.Sprint(n), nil
	}
	return "", errors.New("unknown placeholder " + slot)
}

// matchTemplate returns the one template whose shape the statement matches.
func matchTemplate(stmt string) (*selectTemplate, error) {
	var found *selectTemplate
	for _, t := range selectTemplates {
		if t.pattern.MatchString(stmt) {
			if found != nil {
				return nil, fmt.Errorf("statement matches two templates: %.60q and %.60q", found.text, t.text)
			}
			found = t
		}
	}
	if found == nil {
		return nil, fmt.Errorf("statement matches no export template: %.80q", stmt)
	}
	return found, nil
}
