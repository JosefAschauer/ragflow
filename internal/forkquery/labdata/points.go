package labdata

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"sort"
	"strconv"
	"strings"
)

// VectorKind is a named vector's shape.
type VectorKind uint8

const (
	// DenseVector is one row of float32.
	DenseVector VectorKind = 1
	// MultiVector is a MaxSim multivector: rows of equal width.
	MultiVector VectorKind = 2
	// SparseVector is indices plus values, in stored order.
	SparseVector VectorKind = 3
)

// Vector is one named vector of a point, exactly as stored: Qdrant keeps
// float32, and the JSON text it serves round-trips to the same float32.
type Vector struct {
	Kind    VectorKind
	Dense   []float32
	Multi   [][]float32
	Indices []uint32
	Values  []float32
}

// Point is one Qdrant point: the id as text, the payload re-encoded
// canonically (keys sorted, numbers as their original JSON text) and every
// named vector.
type Point struct {
	ID      string
	Payload []byte
	Vectors map[string]Vector
}

// parsePoint reads one scroll point (decoded with UseNumber).
func parsePoint(raw any) (Point, error) {
	obj, ok := raw.(map[string]any)
	if !ok {
		return Point{}, errors.New("point is not an object")
	}
	var p Point
	switch id := obj["id"].(type) {
	case string:
		p.ID = id
	case json.Number:
		p.ID = id.String()
	default:
		return Point{}, errors.New("point has no id")
	}
	payload, ok := obj["payload"].(map[string]any)
	if !ok {
		return Point{}, fmt.Errorf("point %s has no payload object", p.ID)
	}
	p.Payload = canonicalJSON(payload)
	p.Vectors = map[string]Vector{}
	switch vectors := obj["vector"].(type) {
	case nil:
	case map[string]any:
		for name, raw := range vectors {
			v, err := parseVector(raw)
			if err != nil {
				return Point{}, fmt.Errorf("point %s vector %s: %w", p.ID, name, err)
			}
			p.Vectors[name] = v
		}
	default:
		return Point{}, fmt.Errorf("point %s: vectors are not named", p.ID)
	}
	return p, nil
}

func parseVector(raw any) (Vector, error) {
	switch v := raw.(type) {
	case map[string]any:
		indices, _ := v["indices"].([]any)
		values, _ := v["values"].([]any)
		if v["indices"] == nil || v["values"] == nil || len(indices) != len(values) {
			return Vector{}, errors.New("sparse vector needs indices and values of equal length")
		}
		out := Vector{Kind: SparseVector, Indices: make([]uint32, len(indices)), Values: make([]float32, len(values))}
		for i := range indices {
			n, ok := indices[i].(json.Number)
			if !ok {
				return Vector{}, errors.New("sparse index is not a number")
			}
			idx, err := strconv.ParseUint(n.String(), 10, 32)
			if err != nil {
				return Vector{}, fmt.Errorf("sparse index %s: %w", n, err)
			}
			out.Indices[i] = uint32(idx)
			f, err := parseFloat32(values[i])
			if err != nil {
				return Vector{}, err
			}
			out.Values[i] = f
		}
		return out, nil
	case []any:
		if len(v) == 0 {
			return Vector{Kind: DenseVector, Dense: []float32{}}, nil
		}
		if _, multi := v[0].([]any); multi {
			out := Vector{Kind: MultiVector}
			width := -1
			for _, rowRaw := range v {
				row, ok := rowRaw.([]any)
				if !ok {
					return Vector{}, errors.New("multivector row is not an array")
				}
				if width >= 0 && len(row) != width {
					return Vector{}, errors.New("multivector rows differ in width")
				}
				width = len(row)
				dense, err := parseDense(row)
				if err != nil {
					return Vector{}, err
				}
				out.Multi = append(out.Multi, dense)
			}
			return out, nil
		}
		dense, err := parseDense(v)
		if err != nil {
			return Vector{}, err
		}
		return Vector{Kind: DenseVector, Dense: dense}, nil
	}
	return Vector{}, errors.New("unknown vector shape")
}

func parseDense(raw []any) ([]float32, error) {
	out := make([]float32, len(raw))
	for i := range raw {
		f, err := parseFloat32(raw[i])
		if err != nil {
			return nil, err
		}
		out[i] = f
	}
	return out, nil
}

func parseFloat32(raw any) (float32, error) {
	n, ok := raw.(json.Number)
	if !ok {
		return 0, errors.New("vector element is not a number")
	}
	f, err := strconv.ParseFloat(n.String(), 32)
	if err != nil {
		return 0, err
	}
	return float32(f), nil
}

// canonicalJSON encodes a decoded JSON value with object keys sorted, numbers
// as their original text (json.Number) and strings as Go's JSON encoding.
func canonicalJSON(value any) []byte {
	var buf bytes.Buffer
	writeCanonical(&buf, value)
	return buf.Bytes()
}

func writeCanonical(buf *bytes.Buffer, value any) {
	switch v := value.(type) {
	case map[string]any:
		buf.WriteByte('{')
		for i, key := range sortedKeys(v) {
			if i > 0 {
				buf.WriteByte(',')
			}
			keyJSON, _ := json.Marshal(key)
			buf.Write(keyJSON)
			buf.WriteByte(':')
			writeCanonical(buf, v[key])
		}
		buf.WriteByte('}')
	case []any:
		buf.WriteByte('[')
		for i, item := range v {
			if i > 0 {
				buf.WriteByte(',')
			}
			writeCanonical(buf, item)
		}
		buf.WriteByte(']')
	case json.Number:
		buf.WriteString(v.String())
	case string:
		data, _ := json.Marshal(v)
		buf.Write(data)
	case bool:
		if v {
			buf.WriteString("true")
		} else {
			buf.WriteString("false")
		}
	case nil:
		buf.WriteString("null")
	default:
		data, _ := json.Marshal(v)
		buf.Write(data)
	}
}

func sortedKeys[V any](m map[string]V) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

// upsertJSON renders the point for PUT /points: the canonical payload bytes
// verbatim and every vector with float32 shortest-round-trip text.
func (p Point) upsertJSON() json.RawMessage {
	var buf bytes.Buffer
	buf.WriteString(`{"id":`)
	if numericID(p.ID) {
		// Qdrant ids are UUID strings or unsigned integers; an integer id
		// read as text goes back as a number.
		buf.WriteString(p.ID)
	} else {
		id, _ := json.Marshal(p.ID)
		buf.Write(id)
	}
	buf.WriteString(`,"payload":`)
	buf.Write(p.Payload)
	buf.WriteString(`,"vector":{`)
	for i, name := range sortedKeys(p.Vectors) {
		if i > 0 {
			buf.WriteByte(',')
		}
		nameJSON, _ := json.Marshal(name)
		buf.Write(nameJSON)
		buf.WriteByte(':')
		writeVectorJSON(&buf, p.Vectors[name])
	}
	buf.WriteString("}}")
	return buf.Bytes()
}

func numericID(id string) bool {
	_, err := strconv.ParseUint(id, 10, 64)
	return err == nil
}

func writeVectorJSON(buf *bytes.Buffer, v Vector) {
	switch v.Kind {
	case DenseVector:
		writeFloats(buf, v.Dense)
	case MultiVector:
		buf.WriteByte('[')
		for i, row := range v.Multi {
			if i > 0 {
				buf.WriteByte(',')
			}
			writeFloats(buf, row)
		}
		buf.WriteByte(']')
	case SparseVector:
		buf.WriteString(`{"indices":[`)
		for i, idx := range v.Indices {
			if i > 0 {
				buf.WriteByte(',')
			}
			buf.WriteString(strconv.FormatUint(uint64(idx), 10))
		}
		buf.WriteString(`],"values":`)
		writeFloats(buf, v.Values)
		buf.WriteByte('}')
	}
}

func writeFloats(buf *bytes.Buffer, values []float32) {
	buf.WriteByte('[')
	for i, f := range values {
		if i > 0 {
			buf.WriteByte(',')
		}
		buf.WriteString(strconv.FormatFloat(float64(f), 'g', -1, 32))
	}
	buf.WriteByte(']')
}

// encode writes the point's digest form (plan v2.1 G4): every field
// length-prefixed (uint64 LE): the id text; the canonical payload; then each
// named vector in name order as name, kind, and its data — dense: float32 LE;
// multivector: row count (uint32 LE) then rows; sparse: count (uint32 LE),
// indices (uint32 LE) and values (float32 LE) in stored order.
func (p Point) encode() []byte {
	var buf bytes.Buffer
	writeField(&buf, []byte(p.ID))
	writeField(&buf, p.Payload)
	for _, name := range sortedKeys(p.Vectors) {
		writeField(&buf, []byte(name))
		writeField(&buf, p.Vectors[name].encode())
	}
	return buf.Bytes()
}

func writeField(buf *bytes.Buffer, data []byte) {
	var n [8]byte
	binary.LittleEndian.PutUint64(n[:], uint64(len(data)))
	buf.Write(n[:])
	buf.Write(data)
}

func (v Vector) encode() []byte {
	var buf bytes.Buffer
	buf.WriteByte(byte(v.Kind))
	switch v.Kind {
	case DenseVector:
		writeFloat32s(&buf, v.Dense)
	case MultiVector:
		writeUint32(&buf, uint32(len(v.Multi)))
		for _, row := range v.Multi {
			writeUint32(&buf, uint32(len(row)))
			writeFloat32s(&buf, row)
		}
	case SparseVector:
		writeUint32(&buf, uint32(len(v.Indices)))
		for _, idx := range v.Indices {
			writeUint32(&buf, idx)
		}
		writeFloat32s(&buf, v.Values)
	}
	return buf.Bytes()
}

func writeUint32(buf *bytes.Buffer, n uint32) {
	var b [4]byte
	binary.LittleEndian.PutUint32(b[:], n)
	buf.Write(b[:])
}

func writeFloat32s(buf *bytes.Buffer, values []float32) {
	var b [4]byte
	for _, f := range values {
		binary.LittleEndian.PutUint32(b[:], math.Float32bits(f))
		buf.Write(b[:])
	}
}

// Digester accumulates a collection digest over any number of points in any
// order: each point contributes sha256 of its encoded form, keyed by id; the
// collection digest is sha256 over, in id text order, the id (length-
// prefixed) and that 32-byte point digest. Per-point hashes keep the memory
// bounded for the multi-GB vision collections while every byte of every
// payload and vector (dense, multivector rows, sparse indices and values)
// still determines the result. A repeated id is an error.
type Digester struct {
	points map[string][32]byte
}

// NewDigester starts an empty digest.
func NewDigester() *Digester { return &Digester{points: map[string][32]byte{}} }

// Add hashes one point.
func (d *Digester) Add(p Point) error {
	if _, dup := d.points[p.ID]; dup {
		return fmt.Errorf("point %s digested twice", p.ID)
	}
	d.points[p.ID] = sha256.Sum256(p.encode())
	return nil
}

// Count is the number of points digested.
func (d *Digester) Count() int { return len(d.points) }

// Sum is the collection digest as hex.
func (d *Digester) Sum() string {
	ids := sortedKeys(d.points)
	h := sha256.New()
	var n [8]byte
	for _, id := range ids {
		binary.LittleEndian.PutUint64(n[:], uint64(len(id)))
		h.Write(n[:])
		h.Write([]byte(id))
		sum := d.points[id]
		h.Write(sum[:])
	}
	return hex.EncodeToString(h.Sum(nil))
}

// Batch files: one self-describing binary file per scroll batch holding the
// points' ids, canonical payloads and vectors (never JSON vectors).
const batchMagic = "LABDATA1"

// WriteBatch writes points to path.
func WriteBatch(path string, points []Point) error {
	f, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o644)
	if err != nil {
		return err
	}
	w := bufio.NewWriterSize(f, 1<<20)
	if _, err := w.WriteString(batchMagic); err != nil {
		f.Close()
		return err
	}
	var buf bytes.Buffer
	writeUint32(&buf, uint32(len(points)))
	for _, p := range points {
		writeField(&buf, []byte(p.ID))
		writeField(&buf, p.Payload)
		writeUint32(&buf, uint32(len(p.Vectors)))
		for _, name := range sortedKeys(p.Vectors) {
			writeField(&buf, []byte(name))
			writeField(&buf, p.Vectors[name].encode())
		}
		if _, err := w.Write(buf.Bytes()); err != nil {
			f.Close()
			return err
		}
		buf.Reset()
	}
	if err := w.Flush(); err != nil {
		f.Close()
		return err
	}
	return f.Close()
}

// ReadBatch reads a batch file.
func ReadBatch(path string) ([]Point, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	if !bytes.HasPrefix(data, []byte(batchMagic)) {
		return nil, fmt.Errorf("%s: not a batch file", path)
	}
	r := &reader{data: data[len(batchMagic):]}
	count := r.uint32()
	points := make([]Point, 0, count)
	for i := uint32(0); i < count && r.err == nil; i++ {
		p := Point{ID: string(r.field()), Payload: r.field(), Vectors: map[string]Vector{}}
		n := r.uint32()
		for j := uint32(0); j < n && r.err == nil; j++ {
			name := string(r.field())
			v, err := decodeVector(r.field())
			if err != nil {
				return nil, fmt.Errorf("%s: point %s vector %s: %w", path, p.ID, name, err)
			}
			p.Vectors[name] = v
		}
		points = append(points, p)
	}
	if r.err != nil {
		return nil, fmt.Errorf("%s: %w", path, r.err)
	}
	if len(r.data) != 0 {
		return nil, fmt.Errorf("%s: trailing bytes", path)
	}
	return points, nil
}

type reader struct {
	data []byte
	err  error
}

func (r *reader) take(n int) []byte {
	if r.err != nil {
		return nil
	}
	if n < 0 || n > len(r.data) {
		r.err = io.ErrUnexpectedEOF
		return nil
	}
	out := r.data[:n]
	r.data = r.data[n:]
	return out
}

func (r *reader) uint32() uint32 {
	b := r.take(4)
	if b == nil {
		return 0
	}
	return binary.LittleEndian.Uint32(b)
}

func (r *reader) field() []byte {
	b := r.take(8)
	if b == nil {
		return nil
	}
	n := binary.LittleEndian.Uint64(b)
	if n > uint64(len(r.data)) {
		r.err = io.ErrUnexpectedEOF
		return nil
	}
	return r.take(int(n))
}

func decodeVector(data []byte) (Vector, error) {
	if len(data) == 0 {
		return Vector{}, errors.New("empty vector")
	}
	r := &reader{data: data[1:]}
	v := Vector{Kind: VectorKind(data[0])}
	switch v.Kind {
	case DenseVector:
		v.Dense = readFloat32s(r, len(r.data)/4)
	case MultiVector:
		rows := r.uint32()
		for i := uint32(0); i < rows && r.err == nil; i++ {
			width := r.uint32()
			v.Multi = append(v.Multi, readFloat32s(r, int(width)))
		}
	case SparseVector:
		n := r.uint32()
		v.Indices = make([]uint32, n)
		for i := range v.Indices {
			v.Indices[i] = r.uint32()
		}
		v.Values = readFloat32s(r, int(n))
	default:
		return Vector{}, fmt.Errorf("unknown vector kind %d", data[0])
	}
	if r.err != nil {
		return Vector{}, r.err
	}
	if len(r.data) != 0 {
		return Vector{}, errors.New("trailing vector bytes")
	}
	return v, nil
}

func readFloat32s(r *reader, n int) []float32 {
	b := r.take(n * 4)
	if b == nil {
		return nil
	}
	out := make([]float32, n)
	for i := range out {
		out[i] = math.Float32frombits(binary.LittleEndian.Uint32(b[i*4:]))
	}
	return out
}

// payloadMap decodes the canonical payload.
func (p Point) payloadMap() (map[string]any, error) {
	value, err := decodeNumbers(p.Payload)
	if err != nil {
		return nil, err
	}
	m, ok := value.(map[string]any)
	if !ok {
		return nil, fmt.Errorf("point %s payload is not an object", p.ID)
	}
	return m, nil
}

// vectorKinds summarizes the point's vectors for the manifest.
func (p Point) vectorKinds() string {
	var parts []string
	for _, name := range sortedKeys(p.Vectors) {
		v := p.Vectors[name]
		switch v.Kind {
		case DenseVector:
			parts = append(parts, fmt.Sprintf("%s:dense[%d]", name, len(v.Dense)))
		case MultiVector:
			width := 0
			if len(v.Multi) > 0 {
				width = len(v.Multi[0])
			}
			parts = append(parts, fmt.Sprintf("%s:multi[%dx%d]", name, len(v.Multi), width))
		case SparseVector:
			parts = append(parts, fmt.Sprintf("%s:sparse[%d]", name, len(v.Indices)))
		}
	}
	return strings.Join(parts, " ")
}
