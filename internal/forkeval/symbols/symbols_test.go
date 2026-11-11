package symbols

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"reflect"
	"testing"

	"ragflow/internal/pyvalue"
)

const goldenFile = "../../../vision_sidecar/testdata/wp9_store_goldens.json"

type golden struct {
	Symbols struct {
		Detect []struct {
			Name     string   `json:"name"`
			KBIDs    []string `json:"kb_ids"`
			KBsJSON  string   `json:"kbs_json"`
			MetaJSON string   `json:"meta_json"`
			Known    []string `json:"known"`
			Domains  []string `json:"domains"`
		} `json:"detect"`
		Select []struct {
			Name      string   `json:"name"`
			Domains   []string `json:"domains"`
			Available []string `json:"available"`
			Map       *string  `json:"map"`
			Reason    string   `json:"reason"`
		} `json:"select"`
	} `json:"symbols"`
}

func load(t *testing.T) *golden {
	t.Helper()
	raw, err := os.ReadFile(goldenFile)
	if err != nil {
		t.Fatal(err)
	}
	var g golden
	if err := json.Unmarshal(raw, &g); err != nil {
		t.Fatal(err)
	}
	return &g
}

type fakeKBs struct{ rows *pyvalue.Dict }

func (f fakeKBs) ParserConfig(_ context.Context, id string) (*pyvalue.Dict, bool, error) {
	row, ok := f.rows.Get(id)
	switch {
	case !ok || row == "missing":
		return nil, false, nil
	case row == "fails":
		return nil, false, errors.New("injected KB read failure")
	case row == nil:
		return nil, true, nil
	}
	return row.(*pyvalue.Dict), true, nil
}

type fakeMeta struct {
	meta  any
	calls int
}

func (f *fakeMeta) DomainValues(context.Context, []string) ([]string, error) {
	f.calls++
	if f.meta == "fails" {
		return nil, errors.New("injected doc-meta read failure")
	}
	d := f.meta.(*pyvalue.Dict)
	domain, _ := d.Get("domain")
	values, _ := domain.(*pyvalue.Dict)
	if values == nil {
		return nil, nil
	}
	return append([]string(nil), values.Keys()...), nil
}

func loads(t *testing.T, text string) any {
	t.Helper()
	v, err := pyvalue.JSONLoads(text, 32, pyvalue.SurrogatePass)
	if err != nil {
		t.Fatal(err)
	}
	return v
}

// D1-D3, D6: Detect equals the vendored _detect_symbol_domains on every
// cell (the fork's reads replaced by the same fixture, each read failure
// swallowed as the fork's get_by_id and get_flatted_meta_by_kbs swallow it).
func TestDetectIsTheForks(t *testing.T) {
	g := load(t)
	if len(g.Symbols.Detect) < 13 {
		t.Fatalf("%d cells", len(g.Symbols.Detect))
	}
	for _, cell := range g.Symbols.Detect {
		meta := &fakeMeta{meta: loads(t, cell.MetaJSON)}
		got := Detect(context.Background(), cell.KBIDs, cell.Known, fakeKBs{rows: loads(t, cell.KBsJSON).(*pyvalue.Dict)}, meta)
		if !reflect.DeepEqual(got, cell.Domains) {
			t.Errorf("%s: %v, fork %v", cell.Name, got, cell.Domains)
		}
		if cell.Name == "kb configured, meta never read" && meta.calls != 0 {
			t.Errorf("%s: the doc meta was read", cell.Name)
		}
	}
}

// D4: Select answers the fork's map or its exact message (Python list repr).
func TestSelectIsTheForks(t *testing.T) {
	g := load(t)
	for _, cell := range g.Symbols.Select {
		name, reason := Select(cell.Domains, cell.Available)
		want := ""
		if cell.Map != nil {
			want = *cell.Map
		}
		if name != want || reason != cell.Reason {
			t.Errorf("%s: (%q, %q), fork (%q, %q)", cell.Name, name, reason, want, cell.Reason)
		}
	}
}
