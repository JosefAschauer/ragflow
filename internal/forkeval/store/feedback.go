package store

import (
	"math/big"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"

	"ragflow/internal/forkeval/py"
	"ragflow/internal/pyvalue"
)

// validVerdicts is eval_feedback_service.VALID_VERDICTS.
var validVerdicts = []string{"wrong", "missing", "correct"}

const answerExcerptMax = 800

// FeedbackError is a refusal the fork answers with code 102 and this message
// (a ValueError of the builders, or the route's int() check).
type FeedbackError struct{ Message string }

func (e *FeedbackError) Error() string { return e.Message }

// errIndexNotInteger is R9's (and, D4, R10's) refusal of a citation_index
// int() cannot read (a list, an object, an unparsable string, NaN, ±Infinity).
const errIndexNotInteger = "citation_index must be an integer"

// Message is one stored chat message as R9 reads it: the lab stores each
// answer's reference on its own assistant message (wp9_design.md §3.7, D5).
type Message struct {
	ID        string
	Role      string
	Content   string
	Reference *pyvalue.Dict
}

// Provenance is who recorded an entry and for which resource's tenant (D6,
// §3.5): provenance.user_id and provenance.tenant_id, after the fork's keys.
type Provenance struct {
	UserID   string
	TenantID string
}

// CitationFeedback is R9 (chat_api.citation_feedback's checks after the
// session lookup, then build_citation_feedback_entry): body is the request
// JSON (JSONLoads values), the message is found by id among messages, and
// its own reference's chunks are indexed (D5). The entry's "id" is a
// placeholder until Append. A refusal is *FeedbackError; any other error is
// an exception the fork would raise (code 100).
func CitationFeedback(body *pyvalue.Dict, dialogID, sessionID, messageID string, messages []Message, who Provenance,
	now time.Time) (*pyvalue.Dict, error) {
	var index *big.Int
	if raw, _ := body.Get("citation_index"); raw != nil {
		n, err := py.Int(raw)
		if err != nil {
			// TypeError, ValueError (the fork's except) and OverflowError (D4).
			return nil, &FeedbackError{Message: errIndexNotInteger}
		}
		index = n
	}
	field := func(key string) string {
		v, _ := body.Get(key)
		return py.StrOr(v)
	}
	verdict := pyvalue.Lower(pyvalue.Strip(field("verdict")))
	if !validVerdict(verdict) {
		return nil, &FeedbackError{Message: "verdict must be one of ('wrong', 'missing', 'correct')"}
	}
	if verdict != "missing" && index == nil {
		return nil, &FeedbackError{Message: "citation_index is required unless verdict is 'missing'"}
	}
	messageIndex := -1
	for i, m := range messages {
		if m.ID == messageID && m.Role == "assistant" {
			messageIndex = i
			break
		}
	}
	if messageIndex < 0 {
		return nil, &FeedbackError{Message: "assistant message not found"}
	}
	answer := messages[messageIndex].Content
	question := ""
	for i := messageIndex - 1; i >= 0; i-- {
		if messages[i].Role == "user" {
			question = messages[i].Content
			break
		}
	}
	citation := pyvalue.NewDict()
	if index != nil {
		var chunks []any
		if ref := messages[messageIndex].Reference; ref != nil {
			raw, _ := ref.Get("chunks")
			if pyvalue.Truthy(raw) {
				list, isList := raw.([]any)
				if !isList {
					return nil, &py.Exc{Type: "TypeError", Msg: "lab: the stored reference chunks are not a list"}
				}
				chunks = list
			}
		}
		if index.Sign() < 0 || !index.IsInt64() || index.Int64() >= int64(len(chunks)) {
			return nil, &FeedbackError{Message: "citation_index " + index.String() + " out of range (" +
				itoa(len(chunks)) + " chunks)"}
		}
		chunk := chunks[index.Int64()]
		get := func(key string) (any, error) { return py.Get(chunk, key) }
		pick := func(a, b string, fallback any) (any, error) {
			va, err := get(a)
			if err != nil {
				return nil, err
			}
			if pyvalue.Truthy(va) {
				return va, nil
			}
			vb, err := get(b)
			if err != nil {
				return nil, err
			}
			return py.Or(vb, fallback), nil
		}
		citation.Set("index", index)
		for _, f := range []struct{ name, a, b string }{{"doc_id", "doc_id", "document_id"},
			{"dataset_id", "kb_id", "dataset_id"}, {"doc_name", "docnm_kwd", "document_name"}} {
			v, err := pick(f.a, f.b, "")
			if err != nil {
				return nil, err
			}
			citation.Set(f.name, v)
		}
		page, err := chunkPage(chunk)
		if err != nil {
			return nil, err
		}
		citation.Set("page", page)
		imageID, err := pick("image_id", "img_id", "")
		if err != nil {
			return nil, err
		}
		citation.Set("image_id", imageID)
		positions, err := pick("positions", "position_int", []any{})
		if err != nil {
			return nil, err
		}
		citation.Set("positions", positions)
	}
	entry := pyvalue.NewDict()
	entry.Set("id", "")
	entry.Set("question", question)
	prov := pyvalue.NewDict()
	prov.Set("source", "citation_feedback")
	prov.Set("verdict", verdict)
	prov.Set("note", py.Slice(field("note"), 2000))
	prov.Set("dialog_id", dialogID)
	prov.Set("session_id", sessionID)
	prov.Set("message_id", messageID)
	prov.Set("answer_excerpt", markerExcerpt(answer, index))
	prov.Set("citation", citation)
	prov.Set("created_at", createdAt(now))
	prov.Set("user_id", who.UserID)
	prov.Set("tenant_id", who.TenantID)
	entry.Set("provenance", prov)
	figureTargets(entry, field("figure_label"), field("figure_subject"))
	docName, _ := citation.Get("doc_name")
	docID, _ := citation.Get("doc_id")
	if verdict == "correct" && (pyvalue.Truthy(docName) || pyvalue.Truthy(docID)) {
		gold := pyvalue.NewDict()
		gold.Set("doc", py.Or(docName, docID))
		if page, _ := citation.Get("page"); page != nil {
			gold.Set("page", page)
		}
		if imageID, _ := citation.Get("image_id"); pyvalue.Truthy(imageID) {
			gold.Set("region", imageID)
		}
		entry.Set("gold_citations", []any{gold})
	}
	return entry, nil
}

// DirectFeedback is R10 after its dataset check (chat_api
// direct_citation_feedback's str() of each field, then
// build_direct_feedback_entry). citation_index is coerced where the fork
// coerces it, and any value int() cannot read is refused with R9's message
// (RC-b, D4). datasetID is the route's str(req.get("dataset_id") or "").
func DirectFeedback(body *pyvalue.Dict, datasetID string, who Provenance, now time.Time) (*pyvalue.Dict, error) {
	field := func(key string) string {
		v, _ := body.Get(key)
		return py.StrOr(v)
	}
	verdict := pyvalue.Lower(pyvalue.Strip(field("verdict")))
	if !validVerdict(verdict) {
		return nil, &FeedbackError{Message: "verdict must be one of ('wrong', 'missing', 'correct')"}
	}
	question := pyvalue.Strip(field("question"))
	if question == "" {
		return nil, &FeedbackError{Message: "question is required"}
	}
	var index any
	if raw, _ := body.Get("citation_index"); raw != nil {
		n, err := py.Int(raw)
		if err != nil {
			return nil, &FeedbackError{Message: errIndexNotInteger}
		}
		index = n
	}
	docID, docName, imageID := field("doc_id"), field("doc_name"), field("image_id")
	page, _ := body.Get("page")
	citation := pyvalue.NewDict()
	citation.Set("index", index)
	citation.Set("doc_id", docID)
	citation.Set("dataset_id", datasetID)
	citation.Set("doc_name", docName)
	citation.Set("page", page)
	citation.Set("image_id", imageID)
	citation.Set("positions", []any{})
	entry := pyvalue.NewDict()
	entry.Set("id", "")
	entry.Set("question", question)
	prov := pyvalue.NewDict()
	prov.Set("source", "direct_feedback")
	prov.Set("verdict", verdict)
	prov.Set("note", py.Slice(field("note"), 2000))
	prov.Set("answer_excerpt", py.Slice(field("answer_excerpt"), answerExcerptMax))
	prov.Set("citation", citation)
	prov.Set("created_at", createdAt(now))
	prov.Set("user_id", who.UserID)
	prov.Set("tenant_id", who.TenantID)
	entry.Set("provenance", prov)
	figureTargets(entry, field("figure_label"), field("figure_subject"))
	if verdict == "correct" && (docName != "" || docID != "") {
		gold := pyvalue.NewDict()
		gold.Set("doc", py.Or(docName, docID))
		if page != nil {
			gold.Set("page", page)
		}
		if imageID != "" {
			gold.Set("region", imageID)
		}
		entry.Set("gold_citations", []any{gold})
	}
	return entry, nil
}

func validVerdict(v string) bool {
	for _, ok := range validVerdicts {
		if v == ok {
			return true
		}
	}
	return false
}

func figureTargets(entry *pyvalue.Dict, label, subject string) {
	label, subject = pyvalue.Strip(label), pyvalue.Strip(subject)
	if label != "" && subject != "" {
		target := pyvalue.NewDict()
		target.Set("label", py.Slice(label, 120))
		target.Set("subject", py.Slice(subject, 300))
		entry.Set("figure_targets", []any{target})
	}
}

func createdAt(now time.Time) string { return now.UTC().Format("2006-01-02T15:04:05Z") }

// chunkPage is eval_feedback_service._chunk_page.
func chunkPage(chunk any) (any, error) {
	for _, key := range []string{"page_num", "page_num_int", "page"} {
		value, err := py.Get(chunk, key)
		if err != nil {
			return nil, err
		}
		if list, isList := value.([]any); isList && len(list) > 0 {
			value = list[0]
		}
		if _, isBool := value.(bool); value == nil || isBool {
			continue
		}
		n, err := py.Int(value)
		if err != nil {
			if e, isExc := err.(*py.Exc); isExc && (e.Type == "TypeError" || e.Type == "ValueError") {
				continue
			}
			return nil, err
		}
		return n, nil
	}
	a, err := py.Get(chunk, "positions")
	if err != nil {
		return nil, err
	}
	b, err := py.Get(chunk, "position_int")
	if err != nil {
		return nil, err
	}
	positions := py.Or(py.Or(a, b), []any{})
	if !pyvalue.Truthy(positions) {
		return nil, nil
	}
	var first any
	switch x := positions.(type) {
	case []any:
		first = x[0]
	case string:
		first = nil // a character, never a list
	default:
		return nil, &py.Exc{Type: "TypeError", Msg: "lab: positions of type " + py.TypeName(positions) + " cannot be indexed as the fork reads them"}
	}
	inner, isList := first.([]any)
	if !isList || len(inner) == 0 {
		return nil, nil
	}
	n, err := py.Int(inner[0])
	if err != nil {
		if e, isExc := err.(*py.Exc); isExc && (e.Type == "TypeError" || e.Type == "ValueError") {
			return nil, nil
		}
		return nil, err
	}
	return n, nil
}

// markerExcerpt is eval_feedback_service._marker_excerpt.
func markerExcerpt(answer string, index *big.Int) string {
	if index != nil {
		marker := regexp.MustCompile(`\[(?:ID:)?` + index.String() + `\]`)
		var units []string
		for _, line := range splitLines(answer) {
			if marker.MatchString(line) {
				units = append(units, line)
			}
		}
		if len(units) > 0 {
			return py.Slice(strings.Join(units, "\n"), answerExcerptMax)
		}
	}
	return py.Slice(answer, answerExcerptMax)
}

// splitLines is str.splitlines(): \n, \r, \r\n, \v, \f, \x1c-\x1e, \x85,
//   and   end a line; no trailing empty line.
func splitLines(s string) []string {
	var out []string
	start := 0
	for i := 0; i < len(s); {
		r, n := rune(s[i]), 1
		if s[i] >= 0x80 {
			r, n = decodeRuneUTF8(s[i:])
		}
		end := -1
		switch r {
		case '\r':
			end = i + n
			if end < len(s) && s[end] == '\n' {
				end++
			}
		case '\n', '\v', '\f', 0x1c, 0x1d, 0x1e, 0x85, 0x2028, 0x2029:
			end = i + n
		}
		if end >= 0 {
			out = append(out, s[start:i])
			start, i = end, end
			continue
		}
		i += n
	}
	if start < len(s) {
		out = append(out, s[start:])
	}
	return out
}

func itoa(n int) string { return big.NewInt(int64(n)).String() }

func decodeRuneUTF8(s string) (rune, int) { return utf8.DecodeRuneInString(s) }
