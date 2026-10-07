package forkindex

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"math/big"
	"reflect"
	"strings"

	"github.com/cespare/xxhash/v2"

	"ragflow/internal/engine/qdrant"
)

// The fork's TOC chunk (task_handler.py _build_toc, inserted by
// post_processor.insert_toc_chunk) is a copy of docs[-1], the last row of the
// range's chunks after a stable sort by (page_num_int, top_int), with five
// fields overridden. The gateway cannot know the TOC's text (the chat model
// wrote it), so it admits the point by what it can verify: the id recomputes
// from the content, the five overrides have the fork's values, everything else
// equals the source row's admitted point, and the content only names this
// attempt's chunks. At most one distinct TOC id is admitted per attempt.

const (
	tocKwd     = "toc"
	tocPageNum = "100000000"
	// maxTOCSourceCopies bounds the distinct admitted points kept for the source
	// id (rows with equal ids and different payloads are possible in principle).
	maxTOCSourceCopies = 16
)

// The sort key values _build_toc cannot order, named in a refusal.
const (
	tocKeyEmptyList   = "empty_list"
	tocKeyUnsupported = "unsupported"
)

// tocOverrides are the payload fields the fork sets on the copy
// (task_handler.py:1329-1337).
var tocOverrides = []string{"id", "toc_kwd", "content_with_weight", "available_int", "page_num_int"}

// provenanceKey is the vision step's stamp on a text chunk (task_executor.py:1241).
const provenanceKey = "source_region_provenance"

// TOCChunkID is the fork's TOC chunk id: xxh64 (seed 0) of the UTF-8 bytes of
// content + doc_id, "surrogatepass": content holds a lone surrogate as its
// 3-byte WTF-8 form (what the gateway's JSON strings carry), so the bytes are
// the string's bytes. 16 lowercase hex digits.
func TOCChunkID(content, docID string) string {
	h := xxhash.New()
	_, _ = io.WriteString(h, content)
	_, _ = io.WriteString(h, docID)
	return fmt.Sprintf("%016x", h.Sum64())
}

// tocSortValue is one component of _build_toc's sort key for a row:
// `d.get(name, 0)`, its first element when it is a list. It returns the exact
// value, or the reason the fork cannot order it (an empty list raises
// IndexError; a value that is not a number cannot be compared with the others).
func tocSortValue(raw json.RawMessage) (*big.Rat, string) {
	if raw == nil {
		return new(big.Rat), ""
	}
	value, ok := pyJSONLoads(string(raw))
	if !ok {
		return nil, tocKeyUnsupported
	}
	if list, isList := value.([]any); isList {
		if len(list) == 0 {
			return nil, tocKeyEmptyList
		}
		value = list[0]
	}
	switch v := value.(type) {
	case bool:
		if v {
			return big.NewRat(1, 1), ""
		}
		return new(big.Rat), ""
	case *big.Int:
		return new(big.Rat).SetInt(v), ""
	case float64:
		if math.IsNaN(v) || math.IsInf(v, 0) {
			return nil, tocKeyUnsupported
		}
		return new(big.Rat).SetFloat64(v), ""
	}
	return nil, tocKeyUnsupported
}

// setTOCKey fills the row's TOC sort key fields from its page_num_int and top_int values (nil when absent).
func (c *Chunk) setTOCKey(page, top json.RawMessage) {
	p, reason := tocSortValue(page)
	if reason != "" {
		c.TOCKeyBad = reason
		return
	}
	t, reason := tocSortValue(top)
	if reason != "" {
		c.TOCKeyBad = reason
		return
	}
	c.TOCPage, c.TOCTop = p.RatString(), t.RatString()
}

// tocState is the gateway's view of the attempt's TOC step.
type tocState struct {
	// sourceID is the canonical id of the row the fork copies (docs[-1] after the
	// stable sort); sourceErr says why there is none.
	sourceID  string
	sourceErr string
	// copies are the distinct points admitted for sourceID, payload and vectors.
	copies []map[string]any
	// regions are the ordinary region vision units admitted so far: their
	// normalised positions and source_region_provenance. A stamp is a function of
	// the positions, so the TOC point's stamp must equal that of every region unit
	// with the source row's positions.
	regions []regionStamp
	// admittedID and admitted are the one TOC point of the attempt.
	admittedID string
	admitted   map[string]any
}

// initTOC finds the source row from the canonical rows' sort keys, as Python's
// stable sort by (page_num_int[0], top_int[0]) leaves it last: the maximum key,
// the last of equal keys in canonical order. An unorderable key anywhere makes
// the fork's sort fail, so no TOC point can exist.
func (g *Gateway) initTOC() {
	best := -1
	var bestPage, bestTop *big.Rat
	for i, chunk := range g.attempt.Chunks {
		if chunk.TOCKeyBad != "" {
			g.toc.sourceErr = "row " + chunk.TOCKeyBad + " sort key"
			return
		}
		page, okPage := new(big.Rat).SetString(chunk.TOCPage)
		top, okTop := new(big.Rat).SetString(chunk.TOCTop)
		if !okPage || !okTop {
			g.toc.sourceErr = "row without a sort key"
			return
		}
		if best < 0 || page.Cmp(bestPage) > 0 || (page.Cmp(bestPage) == 0 && top.Cmp(bestTop) >= 0) {
			best, bestPage, bestTop = i, page, top
		}
	}
	if best < 0 {
		g.toc.sourceErr = "no rows"
		return
	}
	g.toc.sourceID = g.attempt.Chunks[best].ID
}

// recordTOCSource keeps the admitted upsert of the source row (a point with its
// payload and vectors) for the TOC point to be compared with.
func (g *Gateway) recordTOCSource(chunkID string, point map[string]any) {
	if g.attempt.Chat == nil || chunkID != g.toc.sourceID {
		return
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	for _, copy := range g.toc.copies {
		if reflect.DeepEqual(copy, point) {
			return
		}
	}
	if len(g.toc.copies) < maxTOCSourceCopies {
		g.toc.copies = append(g.toc.copies, point)
	}
}

// regionStamp is one admitted region unit: its positions in the fork's
// _region_position_int form and its provenance value (nil when absent).
type regionStamp struct {
	positions string
	stamp     any
}

// recordRegionProvenance keeps the positions and provenance of an admitted
// ordinary region vision unit (task_executor.py:832-872: the unit's position_int
// is _region_position_int of its chunk).
func (g *Gateway) recordRegionProvenance(payload map[string]any) {
	if g.attempt.Chat == nil {
		return
	}
	positions := regionPositions(payload["position_int"])
	if positions == "" {
		return
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	g.toc.regions = append(g.toc.regions, regionStamp{positions: positions, stamp: payload[provenanceKey]})
}

// regionPositions is _region_position_int rendered as a comparable key: the
// entries of a list that are lists of at least five values whose first five
// convert with int(); everything else is dropped, as the fork's `except
// Exception: continue` does. "" for no positions.
func regionPositions(value any) string {
	list, ok := value.([]any)
	if !ok {
		return ""
	}
	var key strings.Builder
	for _, item := range list {
		position, ok := item.([]any)
		if !ok || len(position) < 5 {
			continue
		}
		var numbers [5]string
		converted := true
		for i := 0; i < 5; i++ {
			var parsed any = position[i]
			if n, isNumber := position[i].(json.Number); isNumber {
				if parsed, ok = pyJSONLoads(n.String()); !ok {
					converted = false
					break
				}
			}
			n, ok := pyInt(parsed)
			if !ok {
				converted = false
				break
			}
			numbers[i] = n.String()
		}
		if converted {
			key.WriteString(strings.Join(numbers[:], ",") + ";")
		}
	}
	return key.String()
}

// AdmittedTOCID is the id of the TOC point this attempt admitted, or "".
func (g *Gateway) AdmittedTOCID() string {
	g.mu.Lock()
	defer g.mu.Unlock()
	return g.toc.admittedID
}

// validProvenance is the shape of region_provenance's result
// (rag/utils/vision_provenance.py:74-103).
func validProvenance(value any) bool {
	stamp, err := object(value, "kind", "visible_glyphs", "invisible_glyphs", "source_images", "unresolved", "version")
	if err != nil {
		return false
	}
	switch stamp["kind"] {
	case "native", "mixed", "ocr", "unknown":
	default:
		return false
	}
	for _, key := range []string{"visible_glyphs", "invisible_glyphs", "source_images"} {
		n, ok := stamp[key].(json.Number)
		if !ok {
			return false
		}
		if v, err := n.Int64(); err != nil || v < 0 {
			return false
		}
	}
	if _, ok := stamp["unresolved"].(bool); !ok {
		return false
	}
	version, ok := stamp["version"].(json.Number)
	return ok && version.String() == "1"
}

// equalExcept compares two payloads on every key outside skip.
func equalExcept(a, b map[string]any, skip map[string]bool) bool {
	for key, value := range a {
		if skip[key] {
			continue
		}
		other, ok := b[key]
		if !ok || !reflect.DeepEqual(value, other) {
			return false
		}
	}
	for key := range b {
		if !skip[key] {
			if _, ok := a[key]; !ok {
				return false
			}
		}
	}
	return true
}

// checkTOCContent admits the content the fork writes: a nonempty JSON list of
// entries with a level, a title and, when the entry maps to chunks, ids that
// are all canonical ids of this attempt.
func (g *Gateway) checkTOCContent(content string) error {
	parsed, err := strictJSON([]byte(content))
	list, ok := parsed.([]any)
	if err != nil || !ok || len(list) == 0 {
		return errors.New("TOC point: content is not a nonempty JSON list")
	}
	for _, item := range list {
		entry, err := object(item, "level", "title", "ids")
		if err != nil {
			return errors.New("TOC point: entry is not a {level, title, ids} object")
		}
		if _, ok := entry["level"]; !ok {
			return errors.New("TOC point: entry without a level")
		}
		if _, ok := entry["title"]; !ok {
			return errors.New("TOC point: entry without a title")
		}
		ids, present := entry["ids"]
		if !present {
			continue
		}
		names, err := stringList(ids)
		if err != nil || len(names) == 0 {
			return errors.New("TOC point: entry ids must be a nonempty string list")
		}
		for _, id := range names {
			if _, known := g.chunks[id]; !known {
				return errors.New("TOC point: entry names a chunk outside this attempt")
			}
		}
	}
	return nil
}

// checkTOCPoint judges an upsert point whose id is not a canonical row's. It is
// admitted only in a TOC attempt, once per distinct TOC id; a byte-identical
// re-upsert of the admitted point (the fork's insert retries) is admitted again.
func (g *Gateway) checkTOCPoint(point map[string]any) error {
	if g.attempt.Chat == nil {
		return errors.New("point id outside this attempt")
	}
	if g.toc.sourceID == "" {
		return errors.New("TOC point: the fork's sort leaves no source row (" + g.toc.sourceErr + ")")
	}
	payload, ok := point["payload"].(map[string]any)
	if !ok {
		return errors.New("TOC point: no payload")
	}
	id, ok := payload["id"].(string)
	if !ok || id == "" {
		return errors.New("TOC point: payload has no id")
	}
	storage, err := qdrant.StorageID(id)
	if err != nil || pointKey(point["id"]) != pointKey(storage) {
		return errors.New("TOC point: point id is not the payload id")
	}
	if payload["kb_id"] != g.attempt.KBID || payload["doc_id"] != g.attempt.DocID {
		return errors.New("TOC point: outside this attempt's dataset or document")
	}
	content, ok := payload["content_with_weight"].(string)
	if !ok || TOCChunkID(content, g.attempt.DocID) != id {
		return errors.New("TOC point: id is not xxh64(content + doc_id)")
	}
	if payload["toc_kwd"] != tocKwd {
		return errors.New("TOC point: toc_kwd is not toc")
	}
	if available, ok := payload["available_int"].(json.Number); !ok || available.String() != "0" {
		return errors.New("TOC point: available_int is not 0")
	}
	if pages, ok := payload["page_num_int"].([]any); !ok || len(pages) != 1 || !jsonNumberIs(pages[0], tocPageNum) {
		return errors.New("TOC point: page_num_int is not [100000000]")
	}
	if err := g.checkTOCContent(content); err != nil {
		return err
	}

	g.mu.Lock()
	defer g.mu.Unlock()
	skip := map[string]bool{provenanceKey: true}
	for _, key := range tocOverrides {
		skip[key] = true
	}
	matched := false
	for _, source := range g.toc.copies {
		sourcePayload, _ := source["payload"].(map[string]any)
		if reflect.DeepEqual(point["vector"], source["vector"]) && equalExcept(payload, sourcePayload, skip) {
			matched = true
			break
		}
	}
	if !matched {
		return errors.New("TOC point: differs from its source row beyond the five overrides")
	}
	if stamp, present := payload[provenanceKey]; present {
		if !validProvenance(stamp) {
			return errors.New("TOC point: source_region_provenance has not the fork's shape")
		}
		positions := regionPositions(payload["position_int"])
		for _, region := range g.toc.regions {
			if region.positions == positions && !reflect.DeepEqual(stamp, region.stamp) {
				return errors.New("TOC point: source_region_provenance differs from the region unit with the same positions")
			}
		}
	}
	if g.toc.admittedID != "" {
		if g.toc.admittedID != id {
			return errors.New("TOC point: a second TOC chunk in one attempt")
		}
		if !reflect.DeepEqual(g.toc.admitted, point) {
			return errors.New("TOC point: a re-upsert that differs from the admitted TOC point")
		}
		return nil
	}
	g.toc.admittedID, g.toc.admitted = id, point
	return nil
}

func jsonNumberIs(value any, text string) bool {
	n, ok := value.(json.Number)
	return ok && n.String() == text
}
