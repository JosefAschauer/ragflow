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
	// RC-237 S1: the error is set exactly on the cells where a failing reader
	// ran ("kb configured, meta never read" has a failing meta never read).
	readFails := map[string]bool{"kb read fails, meta resolves": true, "kb missing, meta fails": true}
	for _, cell := range g.Symbols.Detect {
		meta := &fakeMeta{meta: loads(t, cell.MetaJSON)}
		got, err := Detect(context.Background(), cell.KBIDs, cell.Known, fakeKBs{rows: loads(t, cell.KBsJSON).(*pyvalue.Dict)}, meta)
		if !reflect.DeepEqual(got, cell.Domains) {
			t.Errorf("%s: %v, fork %v", cell.Name, got, cell.Domains)
		}
		if (err != nil) != readFails[cell.Name] {
			t.Errorf("%s: error %v", cell.Name, err)
		}
		if cell.Name == "kb configured, meta never read" && meta.calls != 0 {
			t.Errorf("%s: the doc meta was read", cell.Name)
		}
	}
}

// RC-237 S2, S3: the error joins every failed read: both readers failing
// keep both causes; a failed KB before a configured one keeps its cause
// beside the configured domains (the doc meta never read).
func TestDetectJoinsReadErrors(t *testing.T) {
	kbErr, metaErr := errors.New("kb down"), errors.New("meta down")
	known := []string{"tcm", "music"}
	got, err := Detect(context.Background(), []string{"k1"}, known, failingKBs{err: kbErr}, failingMeta{err: metaErr})
	if got != nil || !errors.Is(err, kbErr) || !errors.Is(err, metaErr) {
		t.Errorf("S2: %v, %v", got, err)
	}
	cfg := pyvalue.NewDict()
	cfg.Set("symbol_domain", "music")
	rows := pyvalue.NewDict()
	rows.Set("k2", cfg)
	meta := &fakeMeta{meta: "fails"}
	got, err = Detect(context.Background(), []string{"k1", "k2"}, known, failingKBs{err: kbErr, failing: "k1", rows: rows}, meta)
	if !reflect.DeepEqual(got, []string{"music"}) || !errors.Is(err, kbErr) || meta.calls != 0 {
		t.Errorf("S3: %v, %v, %d meta reads", got, err, meta.calls)
	}
}

// failingKBs fails the read of failing (every id when empty) with err and
// answers rows for the others.
type failingKBs struct {
	err     error
	failing string
	rows    *pyvalue.Dict
}

func (f failingKBs) ParserConfig(_ context.Context, id string) (*pyvalue.Dict, bool, error) {
	if f.failing == "" || f.failing == id {
		return nil, false, f.err
	}
	row, ok := f.rows.Get(id)
	if !ok {
		return nil, false, nil
	}
	return row.(*pyvalue.Dict), true, nil
}

type failingMeta struct{ err error }

func (f failingMeta) DomainValues(context.Context, []string) ([]string, error) { return nil, f.err }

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
