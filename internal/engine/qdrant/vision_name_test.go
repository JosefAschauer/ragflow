package qdrant

import (
	"encoding/json"
	"errors"
	"go/scanner"
	"go/token"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"testing"
)

// The RC-267 name golden, vendored byte-equal from prod (PLAN D5): one byte
// source for prod's codec and this one.
const visionNameGoldenPath = "../../../vision_sidecar/vendor/test/unit_test/rag/utils/rc267_vision_collection_name_golden.json"

type visionNameGolden struct {
	Version int `json:"version"`
	Encode  []struct {
		ID         string          `json:"id"`
		TenantID   string          `json:"tenant_id"`
		KBID       *string         `json:"kb_id"`
		Generation json.RawMessage `json:"generation"`
		Name       string          `json:"name"`
	} `json:"encode"`
	EncodeRefused []struct {
		ID         string          `json:"id"`
		TenantID   string          `json:"tenant_id"`
		KBID       *string         `json:"kb_id"`
		Generation json.RawMessage `json:"generation"`
	} `json:"encode_refused"`
	Parse []struct {
		ID     string `json:"id"`
		Name   string `json:"name"`
		Result struct {
			Kind       string `json:"kind"`
			TenantID   string `json:"tenant_id"`
			KBID       string `json:"kb_id"`
			Generation int64  `json:"generation"`
		} `json:"result"`
	} `json:"parse"`
	Owns []struct {
		ID       string `json:"id"`
		TenantID string `json:"tenant_id"`
		KBID     string `json:"kb_id"`
		Name     string `json:"name"`
		Owns     bool   `json:"owns"`
	} `json:"owns"`
}

func loadVisionNameGolden(t *testing.T) visionNameGolden {
	t.Helper()
	raw, err := os.ReadFile(visionNameGoldenPath)
	if err != nil {
		t.Fatalf("read the vendored RC-267 name golden: %v", err)
	}
	var golden visionNameGolden
	decoder := json.NewDecoder(strings.NewReader(string(raw)))
	if err := decoder.Decode(&golden); err != nil {
		t.Fatal(err)
	}
	if golden.Version != 2 || len(golden.Encode) != 5 || len(golden.EncodeRefused) != 5 || len(golden.Parse) != 31 || len(golden.Owns) != 11 {
		t.Fatalf("golden version %d with %d/%d/%d/%d rows, want version 2 with 5/5/31/11",
			golden.Version, len(golden.Encode), len(golden.EncodeRefused), len(golden.Parse), len(golden.Owns))
	}
	return golden
}

// goldenGeneration decodes a row's generation: null or "absent" is no
// generation (ok false), a number is the generation.
func goldenGeneration(t *testing.T, id string, raw json.RawMessage) (int64, bool) {
	t.Helper()
	text := strings.TrimSpace(string(raw))
	if text == "" || text == "null" || text == `"absent"` {
		return 0, false
	}
	generation, err := strconv.ParseInt(text, 10, 64)
	if err != nil {
		t.Fatalf("%s: generation %s", id, text)
	}
	return generation, true
}

// TestVisionNameGoldenEncode binds every encode row: a null kb_id is the
// legacy name, a kb_id with a generation the per-dataset name.
func TestVisionNameGoldenEncode(t *testing.T) {
	for _, row := range loadVisionNameGolden(t).Encode {
		generation, hasGeneration := goldenGeneration(t, row.ID, row.Generation)
		var got string
		switch {
		case row.KBID == nil && !hasGeneration:
			got = LegacyVisionName(row.TenantID)
		case row.KBID != nil && hasGeneration:
			var err error
			if got, err = VisionName(row.TenantID, *row.KBID, generation); err != nil {
				t.Fatalf("%s: %v", row.ID, err)
			}
		default:
			t.Fatalf("%s: a row shape the codec has no call for", row.ID)
		}
		if got != row.Name {
			t.Errorf("%s: %q, want %q", row.ID, got, row.Name)
		}
	}
}

// TestVisionNameGoldenEncodeRefused binds every refused row. R1 (a dataset
// without a generation) has no Go call: VisionName's generation parameter is
// not optional, so the type system refuses that row. R4 and R5 (empty
// kb_id) are refused at the generation every U2 caller passes and at the
// generations the encode rows use.
func TestVisionNameGoldenEncodeRefused(t *testing.T) {
	for _, row := range loadVisionNameGolden(t).EncodeRefused {
		if row.KBID == nil {
			t.Fatalf("%s: a refused row without kb_id", row.ID)
		}
		generation, hasGeneration := goldenGeneration(t, row.ID, row.Generation)
		if !hasGeneration {
			if row.ID == "R1-kb-without-generation" {
				continue // type-enforced: VisionName has no call without a generation
			}
			if *row.KBID != "" {
				t.Fatalf("%s: a row without a generation and with a dataset other than R1", row.ID)
			}
			for _, g := range []int64{0, 1, MaxVisionGeneration} {
				if name, err := VisionName(row.TenantID, *row.KBID, g); !errors.Is(err, ErrVisionName) {
					t.Errorf("%s at generation %d: %q, %v; want ErrVisionName", row.ID, g, name, err)
				}
			}
			continue
		}
		if name, err := VisionName(row.TenantID, *row.KBID, generation); !errors.Is(err, ErrVisionName) {
			t.Errorf("%s: %q, %v; want ErrVisionName", row.ID, name, err)
		}
	}
}

// TestVisionNameGoldenParse binds every parse row, P1-P5 accepted and
// X1-X26 rejected.
func TestVisionNameGoldenParse(t *testing.T) {
	for _, row := range loadVisionNameGolden(t).Parse {
		parts, err := ParseVisionName(row.Name)
		switch row.Result.Kind {
		case "reject":
			if !errors.Is(err, ErrVisionName) || parts != (VisionNameParts{}) {
				t.Errorf("%s: %+v, %v; want ErrVisionName", row.ID, parts, err)
			}
		case "legacy":
			if want := (VisionNameParts{Kind: VisionNameLegacy, TenantID: row.Result.TenantID}); err != nil || parts != want {
				t.Errorf("%s: %+v, %v; want %+v", row.ID, parts, err, want)
			}
		case "per_kb":
			want := VisionNameParts{Kind: VisionNamePerKB, TenantID: row.Result.TenantID, KBID: row.Result.KBID, Generation: row.Result.Generation}
			if err != nil || parts != want {
				t.Errorf("%s: %+v, %v; want %+v", row.ID, parts, err, want)
			}
		default:
			t.Fatalf("%s: result kind %q", row.ID, row.Result.Kind)
		}
	}
}

// TestVisionNameGoldenOwns binds every owns row.
func TestVisionNameGoldenOwns(t *testing.T) {
	for _, row := range loadVisionNameGolden(t).Owns {
		if got := OwnsVisionCollection(row.TenantID, row.KBID, row.Name); got != row.Owns {
			t.Errorf("%s: %v, want %v", row.ID, got, row.Owns)
		}
	}
}

// TestIsVisionCollectionIsTheSuffix pins the classification the vision
// routes use: the suffix alone, ids of any shape, not the parser.
func TestIsVisionCollectionIsTheSuffix(t *testing.T) {
	for name, want := range map[string]bool{
		"ragflow_tenant1_kb1_vision":    true, // non-hex ids: the parser rejects, the routes admit
		"ragflow_tenant1_vision":        true,
		"ragflow_tenant1_kb1_g1_vision": true,
		"ragflow_tenant1_kb1_g0_vision": true,
		"ragflow_tenant1_kb1_vision_g1": false,
		"ragflow_tenant1":               false,
		"ragflow_doc_meta_tenant1":      false,
		"ragflow_tenant1_vision\n":      false,
	} {
		if got := IsVisionCollection(name); got != want {
			t.Errorf("IsVisionCollection(%q) = %v, want %v", name, got, want)
		}
	}
}

// TestOwnsVisionCollectionNeverTheLegacy pins the legacy collection as owned
// by no dataset, an empty dataset id included.
func TestOwnsVisionCollectionNeverTheLegacy(t *testing.T) {
	tenant := "0123456789abcdef0123456789abcdef"
	for _, kb := range []string{"", "fedcba9876543210fedcba9876543210"} {
		if OwnsVisionCollection(tenant, kb, LegacyVisionName(tenant)) {
			t.Errorf("the legacy collection is owned by dataset %q", kb)
		}
	}
}

// TestVisionNameGenerationZeroIsTheNameBefore pins generation 0 for ids of
// any shape (the encoder checks no id shape) and the legacy name.
func TestVisionNameGenerationZeroIsTheNameBefore(t *testing.T) {
	if name, err := VisionName("tenant1", "kb1", 0); err != nil || name != "ragflow_tenant1_kb1_vision" {
		t.Fatalf("VisionName gen 0 = %q, %v", name, err)
	}
	if name, err := VisionName("tenant1", "kb1", 3); err != nil || name != "ragflow_tenant1_kb1_g3_vision" {
		t.Fatalf("VisionName gen 3 = %q, %v", name, err)
	}
	if name := LegacyVisionName("tenant1"); name != "ragflow_tenant1_vision" {
		t.Fatalf("LegacyVisionName = %q", name)
	}
}

// visionNameLiteral matches a string literal that spells a vision collection
// name: "_vision" at the end of the value or before a non-identifier
// character ("%s_vision", "_vision/"), not "enable_vision_rag".
var visionNameLiteral = regexp.MustCompile(`_vision($|[^A-Za-z0-9_])`)

// visionNameLiteralExceptions lists the non-test files outside the codec that
// may hold such a literal, each with its reason. None today.
var visionNameLiteralExceptions = map[string]string{}

// TestNoVisionNameOutsideTheCodec fails when a Go non-test file under
// internal/, cmd/ or tools/ other than vision_name.go holds a string literal
// that spells a vision collection name: every builder goes through the codec.
func TestNoVisionNameOutsideTheCodec(t *testing.T) {
	root := "../../.."
	var found []string
	files := 0
	for _, dir := range []string{"internal", "cmd", "tools"} {
		err := filepath.WalkDir(filepath.Join(root, dir), func(path string, entry os.DirEntry, err error) error {
			if err != nil {
				return err
			}
			if entry.IsDir() || !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
				return nil
			}
			rel, err := filepath.Rel(root, path)
			if err != nil {
				return err
			}
			rel = filepath.ToSlash(rel)
			if rel == "internal/engine/qdrant/vision_name.go" {
				return nil
			}
			src, err := os.ReadFile(path)
			if err != nil {
				return err
			}
			files++
			fset := token.NewFileSet()
			var s scanner.Scanner
			s.Init(fset.AddFile(rel, -1, len(src)), src, nil, 0)
			for {
				pos, tok, lit := s.Scan()
				if tok == token.EOF {
					break
				}
				if tok != token.STRING {
					continue
				}
				value, err := strconv.Unquote(lit)
				if err != nil {
					value = lit
				}
				if visionNameLiteral.MatchString(value) {
					if _, ok := visionNameLiteralExceptions[rel]; !ok {
						found = append(found, fset.Position(pos).String()+" "+lit)
					}
				}
			}
			return nil
		})
		if err != nil {
			t.Fatal(err)
		}
	}
	if files < 100 {
		t.Fatalf("scanned %d files; the walk does not reach the tree", files)
	}
	sort.Strings(found)
	if len(found) > 0 {
		t.Fatalf("vision collection names spelled outside the codec (use qdrant.VisionName, LegacyVisionName or IsVisionCollection):\n%s",
			strings.Join(found, "\n"))
	}
}
