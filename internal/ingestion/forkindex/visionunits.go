package forkindex

import (
	"math"
	"math/big"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"

	"github.com/cespare/xxhash/v2"
	"github.com/google/uuid"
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
// ids for the 1-based page interval (fromPage, toPage]: a page unit per page,
// a region unit per chunk and a structural unit per (chunk, parsed block,
// page of one of the block's positions inside the range: the fork builds
// units only for rendered pages). It ports task_executor.py
// (_parse_chunk_source_blocks, the structural/region/page id expressions)
// without _is_visual_block, crop success or native-prose page skipping.
func classifyVisionUnits(docID string, fromPage, toPage int, chunks []visionChunk) visionUnitSet {
	set := visionUnitSet{pages: map[string]int{}, regions: map[string]string{}, structural: map[string]structuralUnit{}}
	for page := fromPage + 1; page <= toPage; page++ {
		set.pages[visionUnitHash("vision::"+docID+"::"+strconv.Itoa(page))] = page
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
func expectedVisionUnits(docID string, fromPage, toPage int, chunks []visionChunk) map[string]struct{} {
	set := classifyVisionUnits(docID, fromPage, toPage, chunks)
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
// Go strings here hold lone surrogates as their 3-byte form, which is what
// surrogatepass emits, so the bytes are hashed as they are.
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

type parsedBlock struct {
	id    string   // str(block.get("id") or f"block-{idx}")
	pages []string // distinct decimal page numbers of the block's valid positions
}

// parseChunkSourceBlocks ports _parse_chunk_source_blocks, keeping only what
// unit ids depend on. Where Python raises (a scalar after json.loads) the
// fork fails the task, so no blocks are admitted.
func parseChunkSourceBlocks(raw []byte) []parsedBlock {
	value, ok := pyJSONLoads(string(raw))
	if !ok || !pyTruthy(value) {
		return nil
	}
	var blocks []any
	switch v := value.(type) {
	case string:
		inner, ok := pyJSONLoads(v)
		if !ok {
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
		block, ok := item.(*pyDict)
		if !ok {
			continue
		}
		text := ""
		if v := block.get("text"); pyTruthy(v) {
			text = pyStr(v)
		}
		rawPositions := block.get("positions")
		var positions []any
		if pyTruthy(rawPositions) {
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
		if !hasNonSpace(text) && len(pages) == 0 {
			continue
		}
		id := "block-" + strconv.Itoa(idx)
		if v := block.get("id"); pyTruthy(v) {
			id = pyStr(v)
		}
		parsed = append(parsed, parsedBlock{id: id, pages: pages})
	}
	return parsed
}

func hasNonSpace(s string) bool {
	for _, r := range pyRunes(s) {
		if !pyIsSpace(r) {
			return true
		}
	}
	return false
}

// pyIsSpace is str.isspace for one code point (also what re's \s and
// str.strip treat as whitespace).
func pyIsSpace(r rune) bool {
	switch {
	case r >= 0x09 && r <= 0x0d, r >= 0x1c && r <= 0x20:
		return true
	case r == 0x85, r == 0xa0, r == 0x1680, r >= 0x2000 && r <= 0x200a,
		r == 0x2028, r == 0x2029, r == 0x202f, r == 0x205f, r == 0x3000:
		return true
	}
	return false
}

// pyRunes decodes a Go string into code points, reading the 3-byte form of
// a lone surrogate as that surrogate (invalid UTF-8 otherwise stays U+FFFD).
func pyRunes(s string) []rune {
	var out []rune
	for i := 0; i < len(s); {
		if s[i] == 0xed && i+2 < len(s) && s[i+1] >= 0xa0 && s[i+1] <= 0xbf && s[i+2]&0xc0 == 0x80 {
			out = append(out, 0xd000|rune(s[i+1]&0x3f)<<6|rune(s[i+2]&0x3f))
			i += 3
			continue
		}
		r, n := utf8.DecodeRuneInString(s[i:])
		out = append(out, r)
		i += n
	}
	return out
}

// --- Python value model: nil, bool, *big.Int, float64, string, []any, *pyDict.

type pyDict struct {
	keys []string
	vals map[string]any
}

func (d *pyDict) set(k string, v any) {
	if _, ok := d.vals[k]; !ok {
		d.keys = append(d.keys, k)
	}
	d.vals[k] = v
}

func (d *pyDict) get(k string) any { return d.vals[k] }

func pyTruthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case *big.Int:
		return x.Sign() != 0
	case float64:
		return x != 0
	case string:
		return x != ""
	case []any:
		return len(x) > 0
	case *pyDict:
		return len(x.keys) > 0
	}
	return true
}

// pyStr is str(v).
func pyStr(v any) string {
	if s, ok := v.(string); ok {
		return s
	}
	return pyRepr(v)
}

func pyRepr(v any) string {
	switch x := v.(type) {
	case nil:
		return "None"
	case bool:
		if x {
			return "True"
		}
		return "False"
	case *big.Int:
		return x.String()
	case float64:
		return pyFloatRepr(x)
	case string:
		return pyStringRepr(x)
	case []any:
		parts := make([]string, len(x))
		for i, e := range x {
			parts[i] = pyRepr(e)
		}
		return "[" + strings.Join(parts, ", ") + "]"
	case *pyDict:
		parts := make([]string, len(x.keys))
		for i, k := range x.keys {
			parts[i] = pyStringRepr(k) + ": " + pyRepr(x.vals[k])
		}
		return "{" + strings.Join(parts, ", ") + "}"
	}
	return ""
}

// pyFloatRepr is repr(float): shortest round-trip digits, fixed notation
// when -4 <= exponent < 16, otherwise d.ddde+XX.
func pyFloatRepr(f float64) string {
	switch {
	case math.IsNaN(f):
		return "nan"
	case math.IsInf(f, 1):
		return "inf"
	case math.IsInf(f, -1):
		return "-inf"
	}
	if f == 0 {
		if math.Signbit(f) {
			return "-0.0"
		}
		return "0.0"
	}
	e := strconv.FormatFloat(f, 'e', -1, 64) // [-]d[.ddd]e±XX
	sign := ""
	if e[0] == '-' {
		sign, e = "-", e[1:]
	}
	mant, expStr, _ := strings.Cut(e, "e")
	exp, _ := strconv.Atoi(expStr)
	digits := strings.Replace(mant, ".", "", 1)
	decpt := exp + 1
	if decpt > -4 && decpt <= 16 {
		switch {
		case decpt <= 0:
			return sign + "0." + strings.Repeat("0", -decpt) + digits
		case decpt >= len(digits):
			return sign + digits + strings.Repeat("0", decpt-len(digits)) + ".0"
		default:
			return sign + digits[:decpt] + "." + digits[decpt:]
		}
	}
	m := digits[:1]
	if len(digits) > 1 {
		m += "." + digits[1:]
	}
	es := strconv.Itoa(exp)
	if exp >= 0 {
		es = "+" + es
	}
	if len(strings.TrimLeft(es, "+-")) < 2 {
		es = es[:1] + "0" + es[1:]
	}
	return sign + m + "e" + es
}

// pyStringRepr is repr(str).
func pyStringRepr(s string) string {
	quote := '\''
	if strings.ContainsRune(s, '\'') && !strings.ContainsRune(s, '"') {
		quote = '"'
	}
	var b strings.Builder
	b.WriteRune(quote)
	for _, r := range pyRunes(s) {
		switch {
		case r == quote || r == '\\':
			b.WriteByte('\\')
			b.WriteRune(r)
		case r == '\t':
			b.WriteString(`\t`)
		case r == '\n':
			b.WriteString(`\n`)
		case r == '\r':
			b.WriteString(`\r`)
		case r == ' ' || (r >= 0x21 && r < 0x7f):
			b.WriteRune(r)
		case r < 0x80 || !pyPrintable(r):
			switch {
			case r < 0x100:
				b.WriteString(`\x` + hexN(uint32(r), 2))
			case r < 0x10000:
				b.WriteString(`\u` + hexN(uint32(r), 4))
			default:
				b.WriteString(`\U` + hexN(uint32(r), 8))
			}
		default:
			b.WriteRune(r)
		}
	}
	b.WriteRune(quote)
	return b.String()
}

func hexN(v uint32, n int) string {
	s := strconv.FormatUint(uint64(v), 16)
	return strings.Repeat("0", n-len(s)) + s
}

// pyPrintable is str.isprintable for one code point. Surrogates are never
// printable; Go's tables follow the Go toolchain's Unicode version.
func pyPrintable(r rune) bool {
	if r >= 0xd800 && r <= 0xdfff {
		return false
	}
	return unicode.IsPrint(r)
}

// pyInt is int(v) for a JSON-loaded value.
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
		return pyIntFromString(x)
	}
	return nil, false
}

// pyIntFromString is int(str): surrounding whitespace, one optional sign,
// decimal digits (any Unicode Nd) with single underscores between digits.
func pyIntFromString(s string) (*big.Int, bool) {
	r := pyRunes(s)
	for len(r) > 0 && pyIsSpace(r[0]) {
		r = r[1:]
	}
	for len(r) > 0 && pyIsSpace(r[len(r)-1]) {
		r = r[:len(r)-1]
	}
	neg := false
	if len(r) > 0 && (r[0] == '+' || r[0] == '-') {
		neg = r[0] == '-'
		r = r[1:]
	}
	if len(r) == 0 {
		return nil, false
	}
	var digits []byte
	prevDigit := false
	for i, c := range r {
		if c == '_' {
			if !prevDigit || i == len(r)-1 {
				return nil, false
			}
			prevDigit = false
			continue
		}
		d, ok := decimalValue(c)
		if !ok {
			return nil, false
		}
		digits = append(digits, byte('0'+d))
		prevDigit = true
	}
	if len(digits) > 4300 {
		return nil, false // int(str) digit limit
	}
	n, ok := new(big.Int).SetString(string(digits), 10)
	if !ok {
		return nil, false
	}
	if neg {
		n.Neg(n)
	}
	return n, true
}

// decimalValue is unicodedata.decimal for a code point of category Nd.
func decimalValue(c rune) (int, bool) {
	if c >= '0' && c <= '9' {
		return int(c - '0'), true
	}
	if c < 0x80 || !unicode.Is(unicode.Nd, c) {
		return 0, false
	}
	start := c
	for unicode.Is(unicode.Nd, start-1) {
		start--
	}
	return int(c-start) % 10, true
}

// --- json.loads port: Python's accepted grammar (NaN/Infinity, lone
// surrogate escapes kept as 3-byte forms, ordered dicts, last duplicate wins).

const pyJSONMaxDepth = 900

func pyJSONLoads(s string) (any, bool) {
	p := &pyJSON{s: s}
	p.ws()
	v, ok := p.value(0)
	if !ok {
		return nil, false
	}
	p.ws()
	if p.i != len(p.s) {
		return nil, false
	}
	return v, true
}

type pyJSON struct {
	s string
	i int
}

func (p *pyJSON) ws() {
	for p.i < len(p.s) {
		switch p.s[p.i] {
		case ' ', '\t', '\n', '\r':
			p.i++
		default:
			return
		}
	}
}

func (p *pyJSON) lit(w string) bool {
	if strings.HasPrefix(p.s[p.i:], w) {
		p.i += len(w)
		return true
	}
	return false
}

func (p *pyJSON) value(depth int) (any, bool) {
	if p.i >= len(p.s) || depth > pyJSONMaxDepth {
		return nil, false
	}
	switch c := p.s[p.i]; {
	case c == '"':
		return p.str()
	case c == '{':
		return p.object(depth)
	case c == '[':
		return p.array(depth)
	case p.lit("null"):
		return nil, true
	case p.lit("true"):
		return true, true
	case p.lit("false"):
		return false, true
	case p.lit("NaN"):
		return math.NaN(), true
	case p.lit("Infinity"):
		return math.Inf(1), true
	case p.lit("-Infinity"):
		return math.Inf(-1), true
	}
	return p.number()
}

func (p *pyJSON) number() (any, bool) {
	start := p.i
	i := p.i
	if i < len(p.s) && p.s[i] == '-' {
		i++
	}
	switch {
	case i < len(p.s) && p.s[i] == '0':
		i++
	case i < len(p.s) && p.s[i] >= '1' && p.s[i] <= '9':
		for i < len(p.s) && p.s[i] >= '0' && p.s[i] <= '9' {
			i++
		}
	default:
		return nil, false
	}
	intEnd := i
	isFloat := false
	if i+1 < len(p.s) && p.s[i] == '.' && p.s[i+1] >= '0' && p.s[i+1] <= '9' {
		isFloat = true
		i++
		for i < len(p.s) && p.s[i] >= '0' && p.s[i] <= '9' {
			i++
		}
	}
	if i < len(p.s) && (p.s[i] == 'e' || p.s[i] == 'E') {
		j := i + 1
		if j < len(p.s) && (p.s[j] == '+' || p.s[j] == '-') {
			j++
		}
		if j < len(p.s) && p.s[j] >= '0' && p.s[j] <= '9' {
			for j < len(p.s) && p.s[j] >= '0' && p.s[j] <= '9' {
				j++
			}
			isFloat = true
			i = j
		}
	}
	p.i = i
	text := p.s[start:i]
	if !isFloat {
		if intEnd-start-strings.Count(text[:1], "-") > 4300 {
			return nil, false // int parsing digit limit
		}
		n, ok := new(big.Int).SetString(text, 10)
		return n, ok
	}
	f, _ := strconv.ParseFloat(text, 64) // out of range gives +-Inf like float()
	return f, true
}

func (p *pyJSON) array(depth int) (any, bool) {
	p.i++
	out := []any{}
	p.ws()
	if p.i < len(p.s) && p.s[p.i] == ']' {
		p.i++
		return out, true
	}
	for {
		p.ws()
		v, ok := p.value(depth + 1)
		if !ok {
			return nil, false
		}
		out = append(out, v)
		p.ws()
		if p.i >= len(p.s) {
			return nil, false
		}
		switch p.s[p.i] {
		case ',':
			p.i++
		case ']':
			p.i++
			return out, true
		default:
			return nil, false
		}
	}
}

func (p *pyJSON) object(depth int) (any, bool) {
	p.i++
	d := &pyDict{vals: map[string]any{}}
	p.ws()
	if p.i < len(p.s) && p.s[p.i] == '}' {
		p.i++
		return d, true
	}
	for {
		p.ws()
		if p.i >= len(p.s) || p.s[p.i] != '"' {
			return nil, false
		}
		k, ok := p.str()
		if !ok {
			return nil, false
		}
		p.ws()
		if p.i >= len(p.s) || p.s[p.i] != ':' {
			return nil, false
		}
		p.i++
		p.ws()
		v, ok := p.value(depth + 1)
		if !ok {
			return nil, false
		}
		d.set(k.(string), v)
		p.ws()
		if p.i >= len(p.s) {
			return nil, false
		}
		switch p.s[p.i] {
		case ',':
			p.i++
		case '}':
			p.i++
			return d, true
		default:
			return nil, false
		}
	}
}

func hex4(s string) (rune, bool) {
	if len(s) < 4 {
		return 0, false
	}
	var v rune
	for i := 0; i < 4; i++ {
		c := s[i]
		switch {
		case c >= '0' && c <= '9':
			v = v<<4 | rune(c-'0')
		case c >= 'a' && c <= 'f':
			v = v<<4 | rune(c-'a'+10)
		case c >= 'A' && c <= 'F':
			v = v<<4 | rune(c-'A'+10)
		default:
			return 0, false
		}
	}
	return v, true
}

// appendCodePoint writes r as UTF-8, or as the 3-byte form for a surrogate
// (what "utf-8, surrogatepass" produces).
func appendCodePoint(b []byte, r rune) []byte {
	if r >= 0xd800 && r <= 0xdfff {
		return append(b, 0xe0|byte(r>>12), 0x80|byte(r>>6)&0x3f, 0x80|byte(r)&0x3f)
	}
	return utf8.AppendRune(b, r)
}

func (p *pyJSON) str() (any, bool) {
	p.i++
	var b []byte
	for p.i < len(p.s) {
		c := p.s[p.i]
		switch {
		case c == '"':
			p.i++
			return string(b), true
		case c < 0x20:
			return nil, false
		case c != '\\':
			b = append(b, c)
			p.i++
			continue
		}
		p.i++
		if p.i >= len(p.s) {
			return nil, false
		}
		e := p.s[p.i]
		p.i++
		switch e {
		case '"', '\\', '/':
			b = append(b, e)
		case 'b':
			b = append(b, '\b')
		case 'f':
			b = append(b, '\f')
		case 'n':
			b = append(b, '\n')
		case 'r':
			b = append(b, '\r')
		case 't':
			b = append(b, '\t')
		case 'u':
			r, ok := hex4(p.s[p.i:])
			if !ok {
				return nil, false
			}
			p.i += 4
			if r >= 0xd800 && r <= 0xdbff && strings.HasPrefix(p.s[p.i:], `\u`) {
				if lo, ok := hex4(p.s[p.i+2:]); ok && lo >= 0xdc00 && lo <= 0xdfff {
					r = 0x10000 + (r-0xd800)<<10 + (lo - 0xdc00)
					p.i += 6
				}
			}
			b = appendCodePoint(b, r)
		default:
			return nil, false
		}
	}
	return nil, false
}
