package forkindex

import (
	"math"
	"math/big"
	"strconv"

	"github.com/cespare/xxhash/v2"
	"github.com/google/uuid"

	"ragflow/internal/pyvalue"
)

// visionChunk is one canonical chunk as far as unit ids go. SourceBlocks is
// the raw JSON text of the row's source_blocks_json value: a JSON string
// holding JSON text, a JSON array, or anything else (null, number, object).
type visionChunk struct {
	ID           string
	SourceBlocks []byte
}

// visionUnitSet is the admission superset of the fork's vision unit ids of one
// range, by kind: page units (id -> 1-based page), region units (id -> the
// canonical chunk id) and structural units (id -> chunk, block and page).
type visionUnitSet struct {
	pages      map[string]int
	regions    map[string]string
	structural map[string]structuralUnit
}

// structuralUnit is what a structural unit id was derived from; the fork
// writes exactly this chunk, block and page into the point.
type structuralUnit struct {
	chunkID string
	blockID string
	page    int
}

// classifyVisionUnits is the admission superset of the fork's vision unit
// ids for the 1-based page interval (fromPage, toPage]: a page unit per page
// when pageUnits (the fork renders only PDF and VISUAL documents), a region
// unit per chunk and a structural unit per (chunk, parsed block, page of one
// of the block's positions inside the range: the fork builds units only for
// rendered pages). It ports task_executor.py (_parse_chunk_source_blocks, the
// structural/region/page id expressions) without _is_visual_block, crop
// success or native-prose page skipping.
func classifyVisionUnits(docID string, fromPage, toPage int, pageUnits bool, chunks []visionChunk) visionUnitSet {
	set := visionUnitSet{pages: map[string]int{}, regions: map[string]string{}, structural: map[string]structuralUnit{}}
	if pageUnits {
		for page := fromPage + 1; page <= toPage; page++ {
			set.pages[visionUnitHash("vision::"+docID+"::"+strconv.Itoa(page))] = page
		}
	}
	for _, chunk := range chunks {
		if chunk.ID == "" {
			continue
		}
		set.regions[visionUnitHash("vision::"+docID+"::region::"+chunk.ID)] = chunk.ID
		for _, block := range parseChunkSourceBlocks(chunk.SourceBlocks) {
			for _, page := range block.pages {
				n, ok := new(big.Int).SetString(page, 10)
				if !ok || n.Cmp(big.NewInt(int64(fromPage))) <= 0 || n.Cmp(big.NewInt(int64(toPage))) > 0 {
					continue
				}
				set.structural[visionUnitHash("vision::"+docID+"::block::"+chunk.ID+"::"+block.id+"::"+page)] =
					structuralUnit{chunkID: chunk.ID, blockID: block.id, page: int(n.Int64())}
			}
		}
	}
	return set
}

// expectedVisionUnits is the union of classifyVisionUnits' three kinds.
func expectedVisionUnits(docID string, fromPage, toPage int, pageUnits bool, chunks []visionChunk) map[string]struct{} {
	set := classifyVisionUnits(docID, fromPage, toPage, pageUnits, chunks)
	ids := make(map[string]struct{}, len(set.pages)+len(set.regions)+len(set.structural))
	for id := range set.pages {
		ids[id] = struct{}{}
	}
	for id := range set.regions {
		ids[id] = struct{}{}
	}
	for id := range set.structural {
		ids[id] = struct{}{}
	}
	return ids
}

// visionStorageID is the Qdrant point id of a unit id (qdrant_conn.py).
func visionStorageID(unitID string) string {
	return uuid.NewSHA1(uuid.NameSpaceURL, []byte("ragflow:"+unitID)).String()
}

// visionUnitHash is xxh64(s.encode("utf-8", "surrogatepass")).hexdigest().
// Go strings here hold lone surrogates as their 3-byte form
// (pyvalue.SurrogatePass), which is what surrogatepass emits, so the bytes are
// hashed as they are.
func visionUnitHash(s string) string {
	return hex16(xxhash.Sum64String(s))
}

func hex16(v uint64) string {
	const digits = "0123456789abcdef"
	var b [16]byte
	for i := 15; i >= 0; i-- {
		b[i] = digits[v&0xf]
		v >>= 4
	}
	return string(b[:])
}

// jsonMaxDepth bounds the nesting of the JSON the fork decodes here; deeper
// text counts as a json.loads failure (a recorded divergence: CPython decodes
// deeper, pyvalue.ErrJSONDepth).
const jsonMaxDepth = 900

type parsedBlock struct {
	id    string   // str(block.get("id") or f"block-{idx}")
	pages []string // distinct decimal page numbers of the block's valid positions
}

// parseChunkSourceBlocks ports _parse_chunk_source_blocks, keeping only what
// unit ids depend on. Where Python raises (a scalar after json.loads) the
// fork fails the task, so no blocks are admitted.
func parseChunkSourceBlocks(raw []byte) []parsedBlock {
	value, err := pyvalue.JSONLoads(string(raw), jsonMaxDepth, pyvalue.SurrogatePass)
	if err != nil || !pyvalue.Truthy(value) {
		return nil
	}
	var blocks []any
	switch v := value.(type) {
	case string:
		inner, err := pyvalue.JSONLoads(v, jsonMaxDepth, pyvalue.SurrogatePass)
		if err != nil {
			return nil
		}
		switch list := inner.(type) {
		case []any:
			blocks = list
		default:
			return nil // dict iterates keys (not dicts), strings iterate chars; scalars raise
		}
	case []any:
		blocks = v
	default:
		return nil
	}
	var parsed []parsedBlock
	for idx, item := range blocks {
		block, ok := item.(*pyvalue.Dict)
		if !ok {
			continue
		}
		text := ""
		if v, _ := block.Get("text"); pyvalue.Truthy(v) {
			text = pyvalue.Str(v)
		}
		rawPositions, _ := block.Get("positions")
		var positions []any
		if pyvalue.Truthy(rawPositions) {
			positions, _ = rawPositions.([]any)
		}
		seen := map[string]struct{}{}
		var pages []string
		for _, pos := range positions {
			list, ok := pos.([]any)
			if !ok || len(list) < 5 {
				continue
			}
			var page *big.Int
			valid := true
			for i := 0; i < 5; i++ {
				n, ok := pyInt(list[i])
				if !ok {
					valid = false
					break
				}
				if i == 0 {
					page = n
				}
			}
			if !valid {
				continue
			}
			key := page.String()
			if _, dup := seen[key]; !dup {
				seen[key] = struct{}{}
				pages = append(pages, key)
			}
		}
		// The fork's `re.sub(r"\s+", " ", text).strip()` is empty: re's \s
		// and str.strip() are both str.isspace().
		if pyvalue.Strip(text) == "" && len(pages) == 0 {
			continue
		}
		id := "block-" + strconv.Itoa(idx)
		if v, _ := block.Get("id"); pyvalue.Truthy(v) {
			id = pyvalue.Str(v)
		}
		parsed = append(parsed, parsedBlock{id: id, pages: pages})
	}
	return parsed
}

// pyInt is int(v) for a pyvalue.JSONLoads value.
func pyInt(v any) (*big.Int, bool) {
	switch x := v.(type) {
	case bool:
		if x {
			return big.NewInt(1), true
		}
		return big.NewInt(0), true
	case *big.Int:
		return x, true
	case float64:
		if math.IsNaN(x) || math.IsInf(x, 0) {
			return nil, false
		}
		n, _ := new(big.Float).SetFloat64(math.Trunc(x)).Int(nil)
		return n, true
	case string:
		// A lone surrogate (its 3-byte form) is neither whitespace nor a
		// digit here or in Python: int() refuses the text either way.
		return pyvalue.ParseInt(x)
	}
	return nil, false
}
