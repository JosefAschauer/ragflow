package forkindex

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"hash"
	"io"
	"math"
	"reflect"
	"sort"
	"strconv"
	"strings"

	"github.com/cespare/xxhash/v2"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/pyvalue"
)

// The fork's TOC chunk (task_handler.py _build_toc, inserted by
// post_processor.insert_toc_chunk) is a copy of one row of the range's chunks
// with five fields overridden (the row it picks is the last with text vectors
// after a stable sort by page and top; the gateway does not repeat that sort,
// and admits only a TOC that carries all three text vectors) and its text sparse
// vector re-encoded from the new content (task_handler.py:1341,
// EmbeddingUtils.attach_sparse_vectors). The gateway cannot know the TOC's text
// (the chat model wrote it), so it admits the point by what it can verify: the
// id recomputes from the content, the five overrides have the fork's values,
// everything else but the sparse vector equals the digest of a canonical point
// this attempt already had admitted, the sparse vector has the encoder's shape,
// and the content only names this attempt's chunks. Its value is not compared
// with the source row's: a correct re-encoding can equal it (the same token
// multiset; a row whose sparse text is its questions), so equality proves
// nothing; exactness is the sidecar pin's and the vector oracle's. At most one
// distinct TOC id is admitted per attempt. The gateway does not re-encode: the
// encoder needs the fork's whole tokenizer (rebase invariant L13).

const (
	tocKwd     = "toc"
	tocPageNum = "100000000"
	// tocSparseMinWeight is the smallest weight the fork's text sparse encoder
	// writes: one token counted once, 1.0 + math.log1p(1)
	// (rag/utils/sparse_vector.py TokenSparseEmbeddingModel._encode_text).
	// Colliding tokens only add to it.
	tocSparseMinWeight = 1.6931471805599454
	// tocSparseVocabSize bounds the indices: the encoder hashes into
	// [0, sparse_vocab_size), production's 2**32 (the triple the sidecar admits).
	tocSparseVocabSize = 1 << 32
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

// tocState is the gateway's view of the attempt's TOC step (guarded by Gateway.mu).
type tocState struct {
	// canonical holds the digest of every canonical text point the attempt had
	// admitted: payload without the five overrides and the provenance stamp,
	// plus every vector but sparse. The TOC point must equal one of them under
	// the same digest.
	canonical map[[sha256.Size]byte]struct{}
	// regions are the ordinary region vision units admitted so far: their
	// normalised positions and source_region_provenance. A stamp is a function of
	// the positions, so the TOC point's stamp must equal that of every region unit
	// with the same positions.
	regions []regionStamp
	// admittedID and admitted are the one TOC point of the attempt.
	admittedID string
	admitted   map[string]any
}

// tocEvidence is what one upsert body would add to tocState. It is collected
// while the body's points are judged and committed only when the whole body is
// admitted, so a refused request leaves no trace.
type tocEvidence struct {
	digests    [][sha256.Size]byte
	regions    []regionStamp
	admittedID string
	admitted   map[string]any
}

// commitTOC adds an admitted body's evidence.
func (g *Gateway) commitTOC(ev *tocEvidence) error {
	if g.attempt.Chat == nil {
		return nil
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	if ev.admittedID != "" && g.toc.admittedID != "" {
		if g.toc.admittedID != ev.admittedID {
			return errors.New("TOC point: a second TOC chunk in one attempt")
		}
		// Checked against the stored point outside this lock: a concurrent body may
		// have committed a different point under the same id since.
		if !reflect.DeepEqual(g.toc.admitted, ev.admitted) {
			return errors.New("TOC point: differs from the TOC point already admitted")
		}
	}
	if g.toc.canonical == nil {
		g.toc.canonical = map[[sha256.Size]byte]struct{}{}
	}
	for _, digest := range ev.digests {
		g.toc.canonical[digest] = struct{}{}
	}
	g.toc.regions = append(g.toc.regions, ev.regions...)
	if ev.admittedID != "" {
		g.toc.admittedID, g.toc.admitted = ev.admittedID, ev.admitted
	}
	return nil
}

// recordCanonical notes the digest of an admitted canonical text point.
func (ev *tocEvidence) recordCanonical(point map[string]any) {
	if digest, ok := tocDigest(point); ok {
		ev.digests = append(ev.digests, digest)
	}
}

// tocDigest is the sha256 of a canonical serialisation of the point's payload,
// without the five TOC overrides and the provenance stamp (which lives on the
// fork's in-memory row only, never on a stored text point), and of its vectors
// without the sparse vector (the TOC row's is re-encoded). False when the point
// has no payload object.
func tocDigest(point map[string]any) ([sha256.Size]byte, bool) {
	payload, ok := point["payload"].(map[string]any)
	if !ok {
		return [sha256.Size]byte{}, false
	}
	rest := make(map[string]any, len(payload))
	for key, value := range payload {
		rest[key] = value
	}
	delete(rest, provenanceKey)
	for _, key := range tocOverrides {
		delete(rest, key)
	}
	vectors := point["vector"]
	if named, ok := vectors.(map[string]any); ok {
		others := make(map[string]any, len(named))
		for name, value := range named {
			if name != sparseVector {
				others[name] = value
			}
		}
		vectors = others
	}
	h := sha256.New()
	writeCanonical(h, rest, false)
	writeCanonical(h, vectors, true)
	var digest [sha256.Size]byte
	copy(digest[:], h.Sum(nil))
	return digest, true
}

// checkTOCSparse admits the shape of the fork's text sparse encoding
// (TokenSparseEmbeddingModel._encode_text, written by _make_point as
// {"indices", "values"}): non-empty, the two lists of one length, indices
// integers in [0, 2**32) strictly ascending, values finite and at least the
// encoder's minimum weight. The TOC's sparse source text is never empty (its
// content is a non-empty JSON list, checkTOCContent), so an empty vector means
// the encoder did not run.
func checkTOCSparse(point map[string]any) error {
	named, ok := point["vector"].(map[string]any)
	if !ok {
		return errors.New("TOC point: no named vectors")
	}
	sparse, err := StrictObject(named[sparseVector], "indices", "values")
	if err != nil {
		return errors.New("TOC point: sparse vector is not {indices, values}")
	}
	indices, okIndices := sparse["indices"].([]any)
	values, okValues := sparse["values"].([]any)
	if !okIndices || !okValues || len(indices) != len(values) {
		return errors.New("TOC point: sparse indices and values are not two lists of one length")
	}
	if len(indices) == 0 {
		return errors.New("TOC point: sparse vector is empty (not re-encoded)")
	}
	previous := int64(-1)
	for i := range indices {
		n, ok := indices[i].(json.Number)
		if !ok {
			return errors.New("TOC point: sparse index is not an integer")
		}
		index, err := strconv.ParseUint(n.String(), 10, 64)
		if err != nil || index >= tocSparseVocabSize {
			return errors.New("TOC point: sparse index is not an integer in [0, 2**32)")
		}
		if int64(index) <= previous {
			return errors.New("TOC point: sparse indices are not strictly ascending")
		}
		previous = int64(index)
		w, ok := values[i].(json.Number)
		if !ok {
			return errors.New("TOC point: sparse value is not a number")
		}
		weight, err := strconv.ParseFloat(w.String(), 64)
		if err != nil || math.IsInf(weight, 0) || math.IsNaN(weight) || weight < tocSparseMinWeight {
			return errors.New("TOC point: sparse value is not a finite weight of at least 1 + log1p(1)")
		}
	}
	return nil
}

// writeCanonical writes an unambiguous, key-ordered serialisation of a decoded
// JSON value. Numbers in a vector are written as their exact int64 or float64
// bytes; everywhere else as their text.
func writeCanonical(h hash.Hash, value any, vector bool) {
	var length [8]byte
	size := func(n int) {
		binary.BigEndian.PutUint64(length[:], uint64(n))
		h.Write(length[:])
	}
	switch v := value.(type) {
	case nil:
		h.Write([]byte{'n'})
	case bool:
		if v {
			h.Write([]byte{'t'})
		} else {
			h.Write([]byte{'f'})
		}
	case json.Number:
		if vector {
			if i, err := strconv.ParseInt(v.String(), 10, 64); err == nil {
				h.Write([]byte{'I'})
				size(int(i))
				return
			}
			if f, err := strconv.ParseFloat(v.String(), 64); err == nil {
				h.Write([]byte{'F'})
				binary.BigEndian.PutUint64(length[:], math.Float64bits(f))
				h.Write(length[:])
				return
			}
		}
		h.Write([]byte{'N'})
		size(len(v))
		h.Write([]byte(v))
	case string:
		h.Write([]byte{'s'})
		size(len(v))
		h.Write([]byte(v))
	case []any:
		h.Write([]byte{'a'})
		size(len(v))
		for _, item := range v {
			writeCanonical(h, item, vector)
		}
	case map[string]any:
		h.Write([]byte{'o'})
		size(len(v))
		keys := make([]string, 0, len(v))
		for key := range v {
			keys = append(keys, key)
		}
		sort.Strings(keys)
		for _, key := range keys {
			size(len(key))
			h.Write([]byte(key))
			writeCanonical(h, v[key], vector)
		}
	default:
		text := fmt.Sprintf("%T:%v", v, v)
		h.Write([]byte{'x'})
		size(len(text))
		h.Write([]byte(text))
	}
}

// regionStamp is one admitted region unit: its positions in the fork's
// _region_position_int form and its provenance value (nil when absent).
type regionStamp struct {
	positions string
	stamp     any
}

// recordRegion notes the positions and provenance of an admitted ordinary
// region vision unit (task_executor.py:832-872: the unit's position_int is
// _region_position_int of its chunk).
func (ev *tocEvidence) recordRegion(payload map[string]any) {
	positions := regionPositions(payload["position_int"])
	if positions == "" {
		return
	}
	ev.regions = append(ev.regions, regionStamp{positions: positions, stamp: payload[provenanceKey]})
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
				var err error
				if parsed, err = pyvalue.JSONLoads(n.String(), jsonMaxDepth, pyvalue.SurrogatePass); err != nil {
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
	stamp, err := StrictObject(value, "kind", "visible_glyphs", "invisible_glyphs", "source_images", "unresolved", "version")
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

// checkTOCContent admits the content the fork writes: a nonempty JSON list of
// entries with a level, a title and, when the entry maps to chunks, ids that
// are all canonical ids of this attempt.
func (g *Gateway) checkTOCContent(content string) error {
	parsed, err := StrictJSON([]byte(content))
	list, ok := parsed.([]any)
	if err != nil || !ok || len(list) == 0 {
		return errors.New("TOC point: content is not a nonempty JSON list")
	}
	for _, item := range list {
		entry, err := StrictObject(item, "level", "title", "ids")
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
// Its evidence goes into ev, committed with the rest of the body.
func (g *Gateway) checkTOCPoint(point map[string]any, ev *tocEvidence) error {
	if g.attempt.Chat == nil {
		return errors.New("point id outside this attempt")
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
	if err := checkTOCSparse(point); err != nil {
		return err
	}
	digest, ok := tocDigest(point)
	if !ok {
		return errors.New("TOC point: no payload")
	}

	g.mu.Lock()
	defer g.mu.Unlock()
	if !g.hasCanonicalDigest(digest, ev) {
		return errors.New("TOC point: equals no admitted canonical row of this attempt beyond the five overrides and the sparse vector")
	}
	// The digest admits a copy of a row written without vectors (remedy B) with
	// only the re-encoded sparse vector; the fork copies the last row that has
	// text vectors instead (task_handler.py _build_toc), so the TOC carries all three.
	if none, err := textVectorShape(point); err != nil || none {
		return errors.New("TOC point: vectors are not the fork's dense, sparse and text_lexical")
	}
	if stamp, present := payload[provenanceKey]; present {
		if !validProvenance(stamp) {
			return errors.New("TOC point: source_region_provenance has not the fork's shape")
		}
		positions := regionPositions(payload["position_int"])
		for _, regions := range [][]regionStamp{g.toc.regions, ev.regions} {
			for _, region := range regions {
				if region.positions == positions && !reflect.DeepEqual(stamp, region.stamp) {
					return errors.New("TOC point: source_region_provenance differs from the region unit with the same positions")
				}
			}
		}
	}
	admittedID, admitted := g.toc.admittedID, g.toc.admitted
	if ev.admittedID != "" {
		admittedID, admitted = ev.admittedID, ev.admitted
	}
	if admittedID != "" {
		if admittedID != id {
			return errors.New("TOC point: a second TOC chunk in one attempt")
		}
		if !reflect.DeepEqual(admitted, point) {
			return errors.New("TOC point: a re-upsert that differs from the admitted TOC point")
		}
		return nil
	}
	ev.admittedID, ev.admitted = id, point
	return nil
}

// hasCanonicalDigest reports whether an admitted canonical point (committed or
// earlier in the same body) has this digest. The caller holds g.mu.
func (g *Gateway) hasCanonicalDigest(digest [sha256.Size]byte, ev *tocEvidence) bool {
	if _, ok := g.toc.canonical[digest]; ok {
		return true
	}
	for _, other := range ev.digests {
		if other == digest {
			return true
		}
	}
	return false
}

func jsonNumberIs(value any, text string) bool {
	n, ok := value.(json.Number)
	return ok && n.String() == text
}
