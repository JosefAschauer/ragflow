package store

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"ragflow/internal/forkeval/py"
	"ragflow/internal/pyvalue"
	"ragflow/internal/server/config"
)

const goldenFile = "../../../vision_sidecar/testdata/wp9_store_goldens.json"

// testDS is the goldens' dataset id.
const testDS = "c0ffee01c0ffee01c0ffee01c0ffee01"

type goldens struct {
	Frozen float64 `json:"frozen"`
	R9     []struct {
		Name      string    `json:"name"`
		ConvJSON  string    `json:"conv_json"`
		MessageID string    `json:"message_id"`
		BodyJSON  string    `json:"body_json"`
		EntryJSON *string   `json:"entry_json"`
		Error     *string   `json:"error"`
		Exc       *[]string `json:"exc"`
	} `json:"r9"`
	R10 []struct {
		Name      string    `json:"name"`
		BodyJSON  string    `json:"body_json"`
		EntryJSON *string   `json:"entry_json"`
		Error     *string   `json:"error"`
		Exc       *[]string `json:"exc"`
	} `json:"r10"`
	JournalLine []struct {
		Name      string `json:"name"`
		EntryJSON string `json:"entry_json"`
		Line      string `json:"line"`
	} `json:"journal_line"`
	Gold []struct {
		Name         string    `json:"name"`
		JournalText  *string   `json:"journal_text"`
		ManagedText  *string   `json:"managed_text"`
		ManagedJSON  *string   `json:"managed_json"`
		CapturedJSON *string   `json:"captured_json"`
		GoldSetJSON  *string   `json:"gold_set_json"`
		Exc          *[]string `json:"exc"`
	} `json:"gold"`
	WriteManaged []struct {
		Name        string `json:"name"`
		CasesJSON   string `json:"cases_json"`
		WrittenJSON string `json:"written_json"`
		ReadJSON    string `json:"read_json"`
	} `json:"write_managed"`
	Abstain []struct {
		Name         string    `json:"name"`
		DatasetID    string    `json:"dataset_id"`
		RecordsText  *string   `json:"records_text"`
		ABText       *string   `json:"ab_text"`
		RecordsJSON  *string   `json:"records_json"`
		RecordsExc   *[]string `json:"records_exc"`
		SummaryJSON  *string   `json:"summary_json"`
		SummaryExc   *[]string `json:"summary_exc"`
		LabelledJSON *string   `json:"labelled_json"`
		LabelledExc  *[]string `json:"labelled_exc"`
		ABJSON       *string   `json:"ab_json"`
		ABExc        *[]string `json:"ab_exc"`
	} `json:"abstain"`
}

func loadGoldens(t *testing.T) *goldens {
	t.Helper()
	raw, err := os.ReadFile(goldenFile)
	if err != nil {
		t.Fatal(err)
	}
	var g goldens
	if err := json.Unmarshal(raw, &g); err != nil {
		t.Fatal(err)
	}
	return &g
}

func loads(t *testing.T, text string) any {
	t.Helper()
	v, err := pyvalue.JSONLoads(text, 64, pyvalue.SurrogatePass)
	if err != nil {
		t.Fatalf("JSONLoads(%.80s): %v", text, err)
	}
	return v
}

// same compares a value with a golden json.dumps text through one dumper, so
// key order and number kinds count.
func same(t *testing.T, label string, got any, want string) {
	t.Helper()
	if g, w := pyvalue.JSONDumps(got), pyvalue.JSONDumps(loads(t, want)); g != w {
		t.Errorf("%s\n got %s\nwant %s", label, g, w)
	}
}

func testStore(t *testing.T, now time.Time) (*Store, string) {
	t.Helper()
	root := t.TempDir()
	cfg := config.ForkEvalStoreConfig{Dir: root, FeedbackPath: filepath.Join(root, "fb.jsonl"),
		GoldSetDir: filepath.Join(root, "gold_sets"), ArtifactGoldDir: filepath.Join(root, "artifact_gold"),
		RunsDir: filepath.Join(root, "eval_runs")}
	return New(cfg, nil, func() time.Time { return now }), root
}

func frozen(g *goldens) time.Time { return time.UnixMilli(int64(g.Frozen * 1000)) }

// convMessages is the lab's message list for a fork conversation of the
// regular layout: each assistant message carries conv.reference[(i-1)//2].
func convMessages(t *testing.T, conv *pyvalue.Dict) []Message {
	raw, _ := conv.Get("message")
	refs, _ := conv.Get("reference")
	refList, _ := refs.([]any)
	var out []Message
	for i, item := range raw.([]any) {
		m := item.(*pyvalue.Dict)
		id, _ := m.Get("id")
		role, _ := m.Get("role")
		content, _ := m.Get("content")
		msg := Message{ID: id.(string), Role: role.(string), Content: content.(string)}
		if msg.Role == "assistant" {
			if k := (i - 1) / 2; i >= 1 && k < len(refList) {
				msg.Reference, _ = refList[k].(*pyvalue.Dict)
			}
		}
		out = append(out, msg)
	}
	return out
}

// withoutProvenance pops the lab's provenance keys (D6) and checks them.
func withoutProvenance(t *testing.T, label string, entry *pyvalue.Dict, who Provenance) *pyvalue.Dict {
	t.Helper()
	p, _ := entry.Get("provenance")
	prov := p.(*pyvalue.Dict)
	keys := prov.Keys()
	if len(keys) < 2 || keys[len(keys)-2] != "user_id" || keys[len(keys)-1] != "tenant_id" {
		t.Errorf("%s: provenance keys %v (user_id, tenant_id last)", label, keys)
	}
	if u, _ := prov.Get("user_id"); u != who.UserID {
		t.Errorf("%s: user_id %v", label, u)
	}
	if tn, _ := prov.Get("tenant_id"); tn != who.TenantID {
		t.Errorf("%s: tenant_id %v", label, tn)
	}
	prov.Pop("user_id")
	prov.Pop("tenant_id")
	return entry
}

// S4, S6: R9's checks and builder equal the fork's on every cell; the lab's
// provenance keys are the caller and the chat's tenant, never the auth tenant.
func TestCitationFeedbackIsTheForks(t *testing.T) {
	g := loadGoldens(t)
	who := Provenance{UserID: "user-1", TenantID: "chat-tenant"}
	if len(g.R9) < 25 {
		t.Fatalf("%d R9 cells", len(g.R9))
	}
	for _, cell := range g.R9 {
		conv := loads(t, cell.ConvJSON).(*pyvalue.Dict)
		body := loads(t, cell.BodyJSON).(*pyvalue.Dict)
		got, err := CitationFeedback(body, "chat1", "s1", cell.MessageID, convMessages(t, conv), who, frozen(g))
		switch {
		case cell.EntryJSON != nil:
			if err != nil {
				t.Errorf("%s: %v", cell.Name, err)
				continue
			}
			got.Set("id", "fb-1731240000500")
			same(t, cell.Name, withoutProvenance(t, cell.Name, got, who), *cell.EntryJSON)
		case cell.Error != nil:
			var fe *FeedbackError
			if !errors.As(err, &fe) || fe.Message != *cell.Error {
				t.Errorf("%s: %v, fork %q", cell.Name, err, *cell.Error)
			}
		default:
			// D4: int(Infinity) raises OverflowError in the fork (code 100); the lab answers R9's 102.
			var fe *FeedbackError
			if (*cell.Exc)[0] != "OverflowError" || !errors.As(err, &fe) || fe.Message != errIndexNotInteger {
				t.Errorf("%s: %v, fork %v", cell.Name, err, *cell.Exc)
			}
		}
	}
}

// S5, S6: R10's builder equals the fork's; every citation_index int() cannot
// read is R9's 102 (RC-b, D4).
func TestDirectFeedbackIsTheForks(t *testing.T) {
	g := loadGoldens(t)
	who := Provenance{UserID: "user-1", TenantID: "kb-tenant"}
	for _, cell := range g.R10 {
		body := loads(t, cell.BodyJSON).(*pyvalue.Dict)
		got, err := DirectFeedback(body, testDS, who, frozen(g))
		indexRefused := cell.Exc != nil || (cell.Error != nil && strings.HasPrefix(*cell.Error, "invalid literal for int()"))
		switch {
		case cell.EntryJSON != nil:
			if err != nil {
				t.Errorf("%s: %v", cell.Name, err)
				continue
			}
			got.Set("id", "fb-1731240000500")
			same(t, cell.Name, withoutProvenance(t, cell.Name, got, who), *cell.EntryJSON)
		case indexRefused:
			var fe *FeedbackError
			if !errors.As(err, &fe) || fe.Message != errIndexNotInteger {
				t.Errorf("%s: %v, want the D4 refusal", cell.Name, err)
			}
		default:
			var fe *FeedbackError
			if !errors.As(err, &fe) || fe.Message != *cell.Error {
				t.Errorf("%s: %v, fork %q", cell.Name, err, *cell.Error)
			}
		}
	}
}

// S1: the journal line is json.dumps(entry, ensure_ascii=False) + "\n".
func TestJournalLineIsJSONDumps(t *testing.T) {
	g := loadGoldens(t)
	s, _ := testStore(t, frozen(g))
	for _, cell := range g.JournalLine {
		before, _ := os.ReadFile(s.cfg.FeedbackPath)
		entry := loads(t, cell.EntryJSON).(*pyvalue.Dict)
		oldID, _ := entry.Get("id")
		id, err := s.Append(entry)
		if err != nil {
			t.Fatalf("%s: %v", cell.Name, err)
		}
		after, _ := os.ReadFile(s.cfg.FeedbackPath)
		want := strings.Replace(cell.Line, `"id": "`+oldID.(string)+`"`, `"id": "`+id+`"`, 1)
		if got := string(after[len(before):]); got != want {
			t.Errorf("%s\n got %q\nwant %q", cell.Name, got, want)
		}
	}
	// A lone surrogate cannot be written as UTF-8: refused, the journal untouched.
	before, _ := os.ReadFile(s.cfg.FeedbackPath)
	if _, err := s.Append(loads(t, `{"id": "", "question": "\ud800"}`).(*pyvalue.Dict)); err == nil {
		t.Error("a lone surrogate was appended")
	}
	if after, _ := os.ReadFile(s.cfg.FeedbackPath); len(after) != len(before) {
		t.Error("the refused line reached the journal")
	}
}

func wantExc(t *testing.T, label string, err error, exc []string, root string) {
	t.Helper()
	msg := strings.ReplaceAll(exc[1], "<dir>", root)
	if strings.Contains(msg, "is corrupt") {
		// The fork's json.JSONDecodeError detail is not ported (corruptDetail, deviation).
		msg = msg[:strings.LastIndex(msg, ".json: ")+len(".json: ")] + corruptDetail
	}
	var e *py.Exc
	if !errors.As(err, &e) || e.Type != exc[0] || e.Msg != msg {
		t.Errorf("%s: %v (%T), fork %s: %s", label, err, err, exc[0], msg)
	}
}

// S7: the managed read, the captured fold and the live union equal the fork's.
func TestGoldSetIsTheForks(t *testing.T) {
	g := loadGoldens(t)
	if len(g.Gold) < 15 {
		t.Fatalf("%d gold cells", len(g.Gold))
	}
	for _, cell := range g.Gold {
		s, root := testStore(t, frozen(g))
		if cell.JournalText != nil {
			if err := os.WriteFile(s.cfg.FeedbackPath, []byte(*cell.JournalText), 0o644); err != nil {
				t.Fatal(err)
			}
		}
		if cell.ManagedText != nil {
			_ = os.MkdirAll(s.cfg.GoldSetDir, 0o755)
			if err := os.WriteFile(s.ManagedPath(testDS), []byte(*cell.ManagedText), 0o644); err != nil {
				t.Fatal(err)
			}
		}
		managed, mErr := s.ReadManaged(testDS)
		captured, cErr := s.Captured(testDS)
		gold, gErr := s.GoldSet(testDS)
		if cell.Exc != nil {
			err := mErr
			if err == nil {
				err = cErr
			}
			wantExc(t, cell.Name, err, *cell.Exc, root)
			if gErr == nil {
				t.Errorf("%s: GoldSet answered", cell.Name)
			}
			continue
		}
		if mErr != nil || cErr != nil || gErr != nil {
			t.Errorf("%s: %v %v %v", cell.Name, mErr, cErr, gErr)
			continue
		}
		capturedAny := make([]any, len(captured))
		for i, c := range captured {
			capturedAny[i] = c
		}
		same(t, cell.Name+" managed", managed, *cell.ManagedJSON)
		same(t, cell.Name+" captured", capturedAny, *cell.CapturedJSON)
		same(t, cell.Name+" gold_set", gold, *cell.GoldSetJSON)
	}
}

// S8: R5's write keeps the fork's cleaning; the lab writes it durably.
func TestWriteManagedIsTheForks(t *testing.T) {
	g := loadGoldens(t)
	for _, cell := range g.WriteManaged {
		s, _ := testStore(t, frozen(g))
		cases := loads(t, cell.CasesJSON).([]any)
		if err := s.WriteManaged(testDS, cases); err != nil {
			t.Fatalf("%s: %v", cell.Name, err)
		}
		raw, err := os.ReadFile(s.ManagedPath(testDS))
		if err != nil {
			t.Fatal(err)
		}
		same(t, cell.Name+" written", loads(t, string(raw)), cell.WrittenJSON)
		read, err := s.ReadManaged(testDS)
		if err != nil {
			t.Fatal(err)
		}
		same(t, cell.Name+" read", read, cell.ReadJSON)
	}
}

// S9: the abstain read side equals the fork's: records, summary, labelled,
// the A/B result; a corrupt file is the fork's RuntimeError, never empty.
func TestAbstainReadsAreTheForks(t *testing.T) {
	g := loadGoldens(t)
	for _, cell := range g.Abstain {
		s, root := testStore(t, frozen(g))
		_ = os.MkdirAll(s.cfg.ArtifactGoldDir, 0o755)
		stem := pyvalue.Strip(cell.DatasetID)
		for _, f := range []struct {
			text   *string
			suffix string
		}{{cell.RecordsText, ".json"}, {cell.ABText, ".abtest.json"}} {
			if f.text != nil && stem != "" && !strings.Contains(stem, "/") {
				if err := os.WriteFile(filepath.Join(s.cfg.ArtifactGoldDir, stem+f.suffix), []byte(*f.text), 0o644); err != nil {
					t.Fatal(err)
				}
			}
		}
		records, rErr := s.ReadRecords(cell.DatasetID)
		check := func(what string, got any, err error, want *string, exc *[]string) {
			if exc != nil {
				wantExc(t, cell.Name+" "+what, err, *exc, root)
				return
			}
			if err != nil {
				t.Errorf("%s %s: %v", cell.Name, what, err)
				return
			}
			same(t, cell.Name+" "+what, got, *want)
		}
		recordsAny := func(rs []*pyvalue.Dict) []any {
			out := make([]any, len(rs))
			for i, r := range rs {
				out[i] = r
			}
			return out
		}
		check("records", recordsAny(records), rErr, cell.RecordsJSON, cell.RecordsExc)
		if rErr == nil {
			check("summary", GoldSummary(cell.DatasetID, records), nil, cell.SummaryJSON, cell.SummaryExc)
			check("labelled", recordsAny(LabelledRecords(records)), nil, cell.LabelledJSON, cell.LabelledExc)
		} else if cell.SummaryExc == nil || cell.LabelledExc == nil {
			t.Errorf("%s: the records read failed where the fork's summary did not", cell.Name)
		}
		ab, abErr := s.ReadABResult(cell.DatasetID)
		check("ab_result", ab, abErr, cell.ABJSON, cell.ABExc)
	}
}
