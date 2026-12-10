package forkrun

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// TestEnrichmentSweepRearmsByCodeIdentity pins pins 35 and 36 (design §7.1):
// a failed row with a child code re-runs once under a new enrichment code
// identity (queued unpublished, tried kept), never under one it already
// failed under; a Go code under a raised rules version; rejected requests,
// the lane's rejection and the cgroup limit never.
func TestEnrichmentSweepRearmsByCodeIdentity(t *testing.T) {
	rules := CodeIdentity(CodeGatewayRefused, "")
	cases := []struct {
		name   string
		cause  string
		code   string
		tried  []string
		rearms bool
	}{
		{"child code, identity tried", EnrichmentFailed, "runtime_failure:KeyError:x", []string{"child:new"}, false},
		{"child code, new identity", EnrichmentFailed, "runtime_failure:KeyError:x", []string{"child:old"}, true},
		{"legacy row, nothing tried", EnrichmentFailed, legacyCode, nil, true},
		{"Go code, rules version tried", EnrichmentRefused, CodeGatewayRefused, []string{rules}, false},
		{"Go code, rules version raised", EnrichmentRefused, CodeGatewayRefused, []string{"rules:0"}, true},
		{"rejected embedding (pin 36)", EnrichmentFailed, "resource_rejected_embedding", nil, false},
		{"lane rejected (pin 36)", EnrichmentFailed, CodeLaneRejected, nil, false},
		{"child too large (pin 36)", EnrichmentRefused, CodeChildTooLarge, nil, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			db := sweepDB(t, common.COMPLETED)
			sweepRow(t, db, "row", -1, 0, EnrichmentVerdict{Published: true, Cause: tc.cause, Code: tc.code, Tried: tc.tried, Executions: 3})
			s := EnrichmentSweep{ChildIdentity: "new"}
			ids := candidateIDsOf(t, EnrichmentRows{DB: db}, s)
			if (len(ids) == 1) != tc.rearms {
				t.Fatalf("candidates %v; want re-arm %v", ids, tc.rearms)
			}
			got, publisher := sweepOne(t, db, "row", s)
			row, v := enrichmentRow(t, db, "row")
			if !tc.rearms {
				if got != EnrichmentLeft || row.Progress != -1 {
					t.Fatalf("outcome %q row %v; want left", got, row.Progress)
				}
				return
			}
			if got != EnrichmentRequeued || row.Progress != 0 || v.Published || v.Code != "" || v.Cause != "" || v.Executions != 3 ||
				len(v.Tried) != len(tc.tried) || len(publisher.messages) != 0 {
				t.Fatalf("outcome %q row %v verdict %+v; want queued unpublished, tried kept", got, row.Progress, v)
			}
		})
	}
	t.Run("never by the binary: no live identity re-arms nothing", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		sweepRow(t, db, "row", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentFailed, Code: legacyCode})
		if ids := candidateIDsOf(t, EnrichmentRows{DB: db}, EnrichmentSweep{}); len(ids) != 0 {
			t.Fatalf("candidates %v", ids)
		}
	})
}

func candidateIDsOf(t *testing.T, rows EnrichmentRows, s EnrichmentSweep) []string {
	t.Helper()
	candidates, err := rows.SweepCandidates(context.Background(), s, nil)
	if err != nil {
		t.Fatal(err)
	}
	var ids []string
	for _, c := range candidates {
		ids = append(ids, c.ID)
	}
	return ids
}

// enrichmentRulesFiles are the sources of Go's enrichment rules: the
// classifier and setup, the gateway's enrichment admission, and the lane
// model's resolver, slot check and endpoint rule (P-PARSERS T2 U10; chatmodel.go
// also holds the chat and image lanes, so an edit there that leaves the
// enrichment lane alone still re-records the digest).
var enrichmentRulesFiles = []string{"enrich_failure.go", "enrich.go", "../forkindex/enrichment.go", "../forkindex/resource.go",
	"chatmodel.go", "../../visioncanonical/endpoint.go"}

// enrichmentRulesDigest is the sha256 of enrichmentRulesFiles at
// enrichmentRulesVersion. A change of those files fails
// TestEnrichmentRulesDigest until the version is raised (if the change can
// change a Go code's outcome) and the digest re-recorded. Re-recorded at 5
// for P-RC267 U9 S4 (enrich.go's Record passes the verdict's settings
// generation): it only adds a refusal for a stale record, so no row failed
// under 5 could pass now and none needs the re-run a raise grants.
// Re-recorded at 5 for the v1.1.0 merge: forkindex/enrichment.go's header
// comment names the task executor's file without its Python path, a comment
// edit that cannot change a Go code's outcome.
const enrichmentRulesDigest = "a93202fcd244bc01ccf43a076a22f9b8292f8b4b6113cf2f6d73c145fe828016"

// TestEnrichmentRulesDigest pins pin 37.
func TestEnrichmentRulesDigest(t *testing.T) {
	h := sha256.New()
	for _, name := range enrichmentRulesFiles {
		data, err := os.ReadFile(name)
		if err != nil {
			t.Fatal(err)
		}
		h.Write(data)
	}
	if got := hex.EncodeToString(h.Sum(nil)); got != enrichmentRulesDigest {
		t.Fatalf("the enrichment rules changed (digest %s, recorded %s at version %d): raise enrichmentRulesVersion if the change can "+
			"change a Go code's outcome, then record the new digest", got, enrichmentRulesDigest, enrichmentRulesVersion)
	}
	// P-RC267 U3 (pin P18): the setup names the verdict's vision generation's
	// collection and the gateway admits only that name, so a Go code is
	// produced under version 5.
	if got := CodeIdentity(CodeModel, testChildIdentity); got != "rules:5" {
		t.Fatalf("CodeIdentity(CodeModel) = %q, want rules:5", got)
	}
}

// TestEnrichmentCodeIdentity pins §7.1's identity: the manifest digests of the
// listed vendored files and the bytes of the lab files decide it; any other
// file (the binary, an unlisted vendored file) does not; a missing entry
// fails.
func TestEnrichmentCodeIdentity(t *testing.T) {
	dir := t.TempDir()
	for _, name := range enrichmentLabFiles {
		if err := os.WriteFile(filepath.Join(dir, name), []byte("# "+name), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	files := map[string]map[string]string{}
	for _, name := range enrichmentVendoredFiles {
		files[name] = map[string]string{"sha256": "aa"}
	}
	files["rag/app/naive.py"] = map[string]string{"sha256": "bb"}
	manifest := func() []byte {
		data, _ := json.Marshal(map[string]any{"files": files})
		return data
	}
	base, err := EnrichmentCodeIdentity(dir, manifest())
	if err != nil || len(base) != 64 {
		t.Fatalf("identity %q, %v", base, err)
	}
	files["rag/app/naive.py"] = map[string]string{"sha256": "cc"}
	if got, _ := EnrichmentCodeIdentity(dir, manifest()); got != base {
		t.Fatal("an unlisted vendored file changed the identity")
	}
	files["rag/llm/cv_model.py"] = map[string]string{"sha256": "dd"}
	if got, _ := EnrichmentCodeIdentity(dir, manifest()); got == base {
		t.Fatal("a listed vendored file did not change the identity")
	}
	files["rag/llm/cv_model.py"] = map[string]string{"sha256": "aa"}
	if err := os.WriteFile(filepath.Join(dir, "canonical_enrich.py"), []byte("# changed"), 0o600); err != nil {
		t.Fatal(err)
	}
	if got, _ := EnrichmentCodeIdentity(dir, manifest()); got == base {
		t.Fatal("a lab file did not change the identity")
	}
	delete(files, "rag/llm/chat_model.py")
	if _, err := EnrichmentCodeIdentity(dir, manifest()); err == nil {
		t.Fatal("a missing manifest entry was accepted")
	}
}

// TestEnrichmentCodeIdentityOfTheSidecar runs the identity over the checked-in
// sidecar: every listed file is in its manifest.
func TestEnrichmentCodeIdentityOfTheSidecar(t *testing.T) {
	dir := "../../../vision_sidecar"
	manifest, err := os.ReadFile(filepath.Join(dir, "manifest.json"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := EnrichmentCodeIdentity(dir, manifest); err != nil {
		t.Fatal(err)
	}
}

// TestMigrateLegacyEnrichmentVerdicts pins pins 43 and 44 (design §7.4, F15):
// retryable, exhausted and lane-error verdicts become failed, code legacy,
// nothing tried; every other row is byte-identical; a second run changes
// nothing; the start check refuses while a legacy row remains.
func TestMigrateLegacyEnrichmentVerdicts(t *testing.T) {
	ctx := context.Background()
	db := sweepDB(t, common.COMPLETED)
	legacy := map[string]string{
		"retryable": `{"generation":"gen-1","settings_generation":0,"expected_version":"7","vlm_model":"","vision_for_doc":false,"published":true,"cause":"retryable"}`,
		"exhausted": `{"generation":"gen-1","settings_generation":0,"expected_version":"7","vlm_model":"","vision_for_doc":false,"published":true,"cause":"exhausted"}`,
		"lane-error": `{"generation":"gen-1","settings_generation":0,"expected_version":"7","vlm_model":"m","vision_for_doc":false,"published":true,` +
			`"cause":"lane","lane":{"cause":"error","cap_used":3}}`,
	}
	kept := map[string]string{
		"done": `{"generation":"gen-1","settings_generation":0,"expected_version":"7","vlm_model":"","vision_for_doc":false,"published":true}`,
		"capped": `{"generation":"gen-1","settings_generation":0,"expected_version":"7","vlm_model":"m","vision_for_doc":false,"published":true,` +
			`"cause":"lane","lane":{"cause":"capped","cap_used":3}}`,
	}
	for id, verdict := range map[string]string{"retryable": legacy["retryable"], "exhausted": legacy["exhausted"],
		"lane-error": legacy["lane-error"], "done": kept["done"], "capped": kept["capped"]} {
		v := verdict
		if err := db.Create(&entity.Task{ID: id, DocID: "doc-1", TaskType: EnrichmentTaskType, Progress: -1, ChunkIDs: &v}).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := RequireEnrichmentVerdictsMigrated(ctx, db); !errors.Is(err, ErrLegacyEnrichmentVerdicts) {
		t.Fatalf("start check before the migration: %v; want refused", err)
	}
	converted, err := MigrateLegacyEnrichmentVerdicts(ctx, db)
	if err != nil || converted != 3 {
		t.Fatalf("converted %d, %v", converted, err)
	}
	for id := range legacy {
		if _, v := enrichmentRow(t, db, id); v.Cause != EnrichmentFailed || v.Code != legacyCode || v.Lane != nil || len(v.Tried) != 0 {
			t.Fatalf("%s: %+v", id, v)
		}
	}
	for id, verdict := range kept {
		if row, _ := enrichmentRow(t, db, id); *row.ChunkIDs != verdict {
			t.Fatalf("%s rewritten: %s", id, *row.ChunkIDs)
		}
	}
	if converted, err := MigrateLegacyEnrichmentVerdicts(ctx, db); err != nil || converted != 0 {
		t.Fatalf("second run converted %d, %v; want nothing", converted, err)
	}
	if err := RequireEnrichmentVerdictsMigrated(ctx, db); err != nil {
		t.Fatalf("start check after the migration: %v", err)
	}
	// Pin 44: a legacy row the conversion could not decode fails the step.
	broken := `{"cause":"retryable"}`
	if err := db.Create(&entity.Task{ID: "broken", DocID: "doc-1", TaskType: EnrichmentTaskType, Progress: -1, ChunkIDs: &broken}).Error; err != nil {
		t.Fatal(err)
	}
	if _, err := MigrateLegacyEnrichmentVerdicts(ctx, db); err == nil {
		t.Fatal("a legacy row left after the conversion: the step did not fail")
	}
	if err := RequireEnrichmentVerdictsMigrated(ctx, db); !errors.Is(err, ErrLegacyEnrichmentVerdicts) {
		t.Fatalf("start check with a legacy row: %v", err)
	}
}
