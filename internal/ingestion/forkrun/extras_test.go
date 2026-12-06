package forkrun

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// docChatRef is a document-level parser_config.llm_id that differs from the
// tenant's llm_id (tocChatRef).
const docChatRef = "doc-chat@default@VLLM"

// goldenExtrasRequests holds the parse requests canonicalRange builds for one
// document in four extras states (P-PARSERS T2 4.2, pin S2); the sidecar's
// read_request is pinned against the same file (test_canonical.py, pin S1).
const goldenExtrasRequests = "../../../vision_sidecar/testdata/go_parse_request_extras.json"

func extrasPlan(chatLLMID string) *visioncanonical.PlanResult {
	plan := twoRanges()
	plan.LLMExtras, plan.ChatLLMID = true, chatLLMID
	return plan
}

// extrasStore is a store with a prior ledger row (the run purges only then, so
// the "before the purge" pins bite), the tenant's llm_id and the dataset's
// parser config.
func extrasStore(parserConfig entity.JSONMap) *fakeStore {
	store := priorStore()
	store.defaults = entity.UserTenant{TenantID: "trial-tenant", LLMID: tocChatRef}
	store.profile.ParserConfig = parserConfig
	return store
}

type chatSlotWire struct {
	Config *visioncanonical.ChatModelConfig `json:"chat_model_config"`
}

// chatSlotsOf decodes the chat slot of every canonical request the fake
// received; the key must be present in each.
func chatSlotsOf(t *testing.T, sidecar *fakeSidecar) []*visioncanonical.ChatModelConfig {
	t.Helper()
	if len(sidecar.canonRequests) == 0 {
		t.Fatal("no canonical request")
	}
	var slots []*visioncanonical.ChatModelConfig
	for _, raw := range sidecar.canonRequests {
		var keys map[string]json.RawMessage
		var slot chatSlotWire
		if json.Unmarshal(raw, &keys) != nil || json.Unmarshal(raw, &slot) != nil || keys["chat_model_config"] == nil {
			t.Fatalf("request without the chat key: %s", raw)
		}
		slots = append(slots, slot.Config)
	}
	return slots
}

// TestExtrasResolveTheVerdictsID pins W1: with llm_extras the run resolves the
// verdict's chat_llm_id (here the document's, not the tenant's), once, and
// every range's request carries that model with the stub endpoint.
func TestExtrasResolveTheVerdictsID(t *testing.T) {
	sidecar := &fakeSidecar{plan: extrasPlan(docChatRef), canonical: recordedDocling(t)}
	models := &fakeModels{}
	if _, err := figureRunner(sidecar, extrasStore(entity.JSONMap{"auto_keywords": 3, "llm_id": docChatRef}), models).Run(
		context.Background(), tocInput(), nil); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(models.chatAsked, []string{"trial-tenant|" + docChatRef}) {
		t.Fatalf("chat resolver asked %v", models.chatAsked)
	}
	for i, slot := range chatSlotsOf(t, sidecar) {
		if slot == nil || slot.Ref != docChatRef || slot.ModelType != visioncanonical.ChatModelType || slot.APIBase != stubURL ||
			slot.Mode != visioncanonical.ChatModeStub {
			t.Fatalf("range %d slot %+v", i, slot)
		}
	}
}

// TestExtrasVerdictFalseSendsNoModel pins W2: without llm_extras no chat model
// is resolved and every request carries "chat_model_config":null.
func TestExtrasVerdictFalseSendsNoModel(t *testing.T) {
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	models := &fakeModels{}
	if _, err := figureRunner(sidecar, extrasStore(entity.JSONMap{}), models).Run(context.Background(), tocInput(), nil); err != nil {
		t.Fatal(err)
	}
	if len(models.chatAsked) != 0 {
		t.Fatalf("chat resolver asked %v", models.chatAsked)
	}
	for i, raw := range sidecar.canonRequests {
		if !bytes.Contains(raw, []byte(`"chat_model_config":null`)) {
			t.Fatalf("range %d: %s", i, raw)
		}
	}
}

// TestExtrasModelRefusalsComeBeforeThePurge pins W3 and L1a: a resolver that
// answers another ref or type, an id with no row, a disabled row or one
// without the chat capability ends the run before any purge; a re-parse
// request gets the same text as its refusal reason.
func TestExtrasModelRefusalsComeBeforeThePurge(t *testing.T) {
	runtime := "m"
	other := visioncanonical.ChatModelConfig{Ref: "other@default@P", LLMFactory: "OpenRouter", LLMName: "m", ModelType: visioncanonical.ChatModelType,
		APIBase: "https://api.example/v1", MaxTokens: 8192, RuntimeModelName: &runtime}
	notChat := other
	notChat.Ref, notChat.ModelType = docChatRef, visioncanonical.ImageModelType
	for name, models := range map[string]*fakeModels{
		"W3 another ref":         {chat: &other},
		"W3 not a chat model":    {chat: &notChat},
		"L1a no row":             {chatErr: fmt.Errorf("%w: %q", ErrChatLegacyModel, docChatRef)},
		"L1a disabled":           {chatErr: forkLookup{errors.New("chat model is disabled")}},
		"L1a no chat capability": {chatErr: forkLookup{errors.New("chat model cannot be used as a chat model")}},
	} {
		t.Run(name, func(t *testing.T) {
			store := extrasStore(entity.JSONMap{"auto_keywords": 3, "llm_id": docChatRef})
			in := tocInput()
			_, runErr := figureRunner(&fakeSidecar{plan: extrasPlan(docChatRef), canonical: recordedDocling(t)}, store, models).Run(
				context.Background(), in, nil)
			if runErr == nil || errors.Is(runErr, ErrNotAdmitted) || len(store.order) != 0 {
				t.Fatalf("run: err = %v, order = %v; want a model error before any purge or ledger", runErr, store.order)
			}
			adm, admitter := admissionsFor(t, store, models, in.Doc)
			admitter.verdict = func(visioncanonical.AdmitDocument) visioncanonical.AdmitVerdict {
				return visioncanonical.AdmitVerdict{Refused: []string{}, LLMExtras: true, ChatLLMID: docChatRef}
			}
			useAdmissions(t, adm)
			_, err := AdmitDocuments(context.Background(), in.KB, in.Tenant, []*entity.Document{in.Doc})
			if !errors.Is(err, ErrNotAdmitted) || err.Error() != "document docling_outline: "+runErr.Error() {
				t.Fatalf("request: %v\nrun:     %v", err, runErr)
			}
		})
	}
}

// TestExtrasSlotRuleBeforeThePurge pins W4 and the extras lane of EP4: in
// cloud mode the resolved base is kept, and every base, profile or runtime
// name a reader refuses ends the run before the purge; in stub mode the base
// is the stub URL.
func TestExtrasSlotRuleBeforeThePurge(t *testing.T) {
	for name, c := range endpointCases {
		t.Run(name, func(t *testing.T) {
			store := extrasStore(entity.JSONMap{"auto_keywords": 3})
			runtime := "m"
			config := visioncanonical.ChatModelConfig{Ref: tocChatRef, LLMFactory: "OpenRouter", LLMName: "m", ModelType: visioncanonical.ChatModelType,
				APIBase: c.base, MaxTokens: 8192, RuntimeModelName: &runtime}
			slotNames(&config, c.profile, c.runtime)
			sidecar := &fakeSidecar{plan: extrasPlan(tocChatRef), canonical: recordedDocling(t)}
			runner := figureRunner(sidecar, store, &fakeModels{chat: &config})
			runner.ChatMode, runner.ChatKeyFile = visioncanonical.ChatModeCloud, keyFile(t, "k\n", true)
			_, err := runner.Run(context.Background(), tocInput(), nil)
			if !(c.endpoint && c.slot) {
				if err == nil || len(store.order) != 0 {
					t.Fatalf("err = %v, order = %v; want a refusal before any purge", err, store.order)
				}
				return
			}
			if err != nil {
				t.Fatalf("valid slot refused: %v", err)
			}
			for _, slot := range chatSlotsOf(t, sidecar) {
				if slot == nil || slot.APIBase != c.base || slot.Mode != visioncanonical.ChatModeCloud {
					t.Fatalf("cloud slot %+v", slot)
				}
			}
		})
	}
}

// TestExtrasCloudModeNeedsTheChatKeyBeforeThePurge pins W6: in cloud mode an
// extras document needs a non-empty chat key file before the purge; stub mode
// never checks it.
func TestExtrasCloudModeNeedsTheChatKeyBeforeThePurge(t *testing.T) {
	for name, tc := range map[string]struct {
		mode, key string
		ok        bool
	}{
		"cloud, no key": {visioncanonical.ChatModeCloud, "", false}, "cloud, empty key": {visioncanonical.ChatModeCloud, " \n", false},
		"cloud, a key": {visioncanonical.ChatModeCloud, "k\n", true}, "stub, no key": {visioncanonical.ChatModeStub, "", true},
	} {
		t.Run(name, func(t *testing.T) {
			store := extrasStore(entity.JSONMap{"auto_keywords": 3})
			runtime := "m"
			config := visioncanonical.ChatModelConfig{Ref: tocChatRef, LLMFactory: "OpenRouter", LLMName: "m", ModelType: visioncanonical.ChatModelType,
				APIBase: "https://api.example/v1", MaxTokens: 8192, RuntimeModelName: &runtime}
			runner := figureRunner(&fakeSidecar{plan: extrasPlan(tocChatRef), canonical: recordedDocling(t)}, store, &fakeModels{chat: &config})
			runner.ChatMode, runner.ChatKeyFile = tc.mode, keyFile(t, tc.key, tc.key != "")
			_, err := runner.Run(context.Background(), tocInput(), nil)
			if tc.ok != (err == nil) || (!tc.ok && len(store.order) != 0) {
				t.Fatalf("err = %v, order = %v; want ok %v", err, store.order, tc.ok)
			}
		})
	}
}

// TestExtrasRebuiltRequestCarriesTheSlot pins W5: the request the admission
// rebuilds after a release carries the same chat slot.
func TestExtrasRebuiltRequestCarriesTheSlot(t *testing.T) {
	in := tocInput()
	store := pipeStore()
	source, _ := store.SourceBytes(context.Background(), in.Doc)
	holder := newSourceHolder(in.Doc, store, source)
	fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	sidecar := &rebuildingSidecar{fakeSidecar: fake}
	runner := testRunner(fake, store, &fakePurger{})
	runner.Sidecar = sidecar
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: in.Doc.ID, Generation: "log-1"}
	chat := &visioncanonical.ChatModelConfig{Ref: docChatRef, LLMFactory: "VLLM", LLMName: "doc-chat", ModelType: "chat", APIBase: stubURL,
		MaxTokens: 8192, Mode: "stub"}
	if _, _, err := runner.canonicalRange(context.Background(), in, scope, holder, "0123456789abcdef0123456789abcdef",
		twoRanges().Ranges[0], map[string]any{}, map[string]any{}, imageSlot{}, chat, 0); err != nil {
		t.Fatal(err)
	}
	var built, rebuilt chatSlotWire
	if json.Unmarshal(sidecar.built, &built) != nil || json.Unmarshal(sidecar.rebuilt, &rebuilt) != nil {
		t.Fatal("undecodable request")
	}
	if !reflect.DeepEqual(built, rebuilt) || rebuilt.Config == nil || rebuilt.Config.Ref != docChatRef {
		t.Fatalf("built %+v, rebuilt %+v", built.Config, rebuilt.Config)
	}
}

// TestExtrasOtherAdmitModelsCallersNeverResolveIt pins W7: the enrichment and
// visual-graph inputs never ask for the extras' chat model.
func TestExtrasOtherAdmitModelsCallersNeverResolveIt(t *testing.T) {
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1, SettingsGeneration: 4,
		ParserConfig: entity.JSONMap{"vision_retrieval_id": "jina-v4@default@HuggingFace", "visual_graph_enabled": true,
			"visual_graph_align_k": 8, "auto_keywords": 3, "llm_id": docChatRef}},
		docConfig: &entity.ForkDocumentConfig{}, defaults: entity.UserTenant{TenantID: "trial-tenant", LLMID: tocChatRef}}
	r, models := enrichRunner(t, &enrichSidecar{call: doneCall("7")}, store)
	if _, err := r.PrepareEnrich(context.Background(), enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7",
		VisionForDoc: true})); err != nil {
		t.Fatal(err)
	}
	lang := "English"
	if _, err := r.VisualGraphInput(context.Background(), &entity.Knowledgebase{ID: "trial-kb", TenantID: "trial-tenant", EmbdID: "embd", Language: &lang}); err != nil {
		t.Fatal(err)
	}
	if len(models.chatAsked) != 0 {
		t.Fatalf("chat resolver asked %v", models.chatAsked)
	}
}

// TestExtrasAndTOCResolveTheEffectiveID pins W8 as U9 changed it (P-PARSERS
// T2 U9): a document with a TOC and the extras under a document-level id that
// differs from the tenant's resolves both slots with that id, as the fork's
// TOC step and extras read the same overwritten task llm_id.
func TestExtrasAndTOCResolveTheEffectiveID(t *testing.T) {
	models := &fakeModels{}
	out, err := admitModels(context.Background(), models, endpointModes{chat: "stub", image: "stub", stubURL: stubURL}, "trial-tenant", &entity.Knowledgebase{ID: "trial-kb"},
		imageDefault{}, modelNeeds{toc: true, extras: true, chatLLMID: docChatRef})
	if err != nil {
		t.Fatal(err)
	}
	if out.chat == nil || out.extrasChat == nil || out.chat.Ref != docChatRef || out.extrasChat.Ref != docChatRef {
		t.Fatalf("toc slot %+v, extras slot %+v", out.chat, out.extrasChat)
	}
	if !reflect.DeepEqual(models.chatAsked, []string{"trial-tenant|" + docChatRef, "trial-tenant|" + docChatRef}) {
		t.Fatalf("chat resolver asked %v", models.chatAsked)
	}
}

// TestGoParseRequestExtrasGolden pins S2: the parse requests canonicalRange
// builds in four extras states are byte for byte the golden the sidecar reads
// (FORKRUN_UPDATE_GOLDEN=1 rewrites it), and each passes ValidateRequest.
func TestGoParseRequestExtrasGolden(t *testing.T) {
	type entry struct {
		Name    string          `json:"name"`
		Request json.RawMessage `json:"request"`
	}
	var entries []entry
	for _, state := range []struct {
		name   string
		plan   *visioncanonical.PlanResult
		config entity.JSONMap
	}{
		{"keywords, the tenant's id", extrasPlan(tocChatRef), entity.JSONMap{"layout_recognize": "DeepDOC", "auto_keywords": 3}},
		{"questions, a document-level id", extrasPlan(docChatRef), entity.JSONMap{"layout_recognize": "DeepDOC", "auto_questions": 2,
			"llm_id": docChatRef}},
		{"metadata only", extrasPlan(tocChatRef), entity.JSONMap{"layout_recognize": "DeepDOC", "enable_metadata": true,
			"metadata": []any{map[string]any{"key": "author", "description": "the author"}}}},
		{"no extras", twoRanges(), entity.JSONMap{"layout_recognize": "DeepDOC"}},
	} {
		sidecar := &fakeSidecar{plan: state.plan, canonical: recordedDocling(t)}
		store := extrasStore(state.config)
		store.visionGeneration = wireGeneration // the golden's case is at gN, N≠0
		if _, err := figureRunner(sidecar, store, &fakeModels{}).Run(context.Background(), tocInput(), nil); err != nil {
			t.Fatalf("%s: %v", state.name, err)
		}
		entries = append(entries, entry{Name: state.name, Request: sidecar.canonRequests[0]})
	}
	got, err := json.MarshalIndent(entries, "", " ")
	if err != nil {
		t.Fatal(err)
	}
	got = append(got, '\n')
	if os.Getenv("FORKRUN_UPDATE_GOLDEN") == "1" {
		must(t, os.WriteFile(goldenExtrasRequests, got, 0o644))
	}
	want, err := os.ReadFile(goldenExtrasRequests)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(got, want) {
		t.Fatalf("the parse requests differ from %s (the sidecar's reader is pinned against that file)", goldenExtrasRequests)
	}
	var stored []entry
	must(t, json.Unmarshal(want, &stored))
	for _, e := range stored {
		var r visioncanonical.Request
		must(t, json.Unmarshal(e.Request, &r))
		expected := visioncanonical.Expected{RequestID: r.RequestID, Scope: r.Scope, SourceSHA256: r.Source.SHA256,
			Provenance: testRunner(&fakeSidecar{}, nil, nil).Provenance, FreshDocument: true}
		if _, err := visioncanonical.ValidateRequest(e.Request, expected, testLimits()); err != nil {
			t.Errorf("%s: %v", e.Name, err)
		}
	}
}

// TestGoParseResultExtrasGolden pins U12 across the wire: each result the
// sidecar's serialize_result wrote (go_parse_result_extras.json: no call
// failed, some, all) passes the real reader, and the range's step note names
// exactly the extras with failures and the chunk count; none failed, no note.
func TestGoParseResultExtrasGolden(t *testing.T) {
	raw, err := os.ReadFile("../../../vision_sidecar/testdata/go_parse_result_extras.json")
	if err != nil {
		t.Fatal(err)
	}
	var results map[string]json.RawMessage
	must(t, json.Unmarshal(raw, &results))
	source := sha256.Sum256([]byte("%PDF-unit-boundary-only"))
	expected := visioncanonical.Expected{RequestID: "unit-1", Scope: visioncanonical.Scope{TenantID: "tenant", KBID: "kb", DocID: "doc", Generation: "1"},
		SourceSHA256: hex.EncodeToString(source[:]), Provenance: visioncanonical.Provenance{ForkCommit: strings.Repeat("a", 40),
			ManifestSHA256: strings.Repeat("b", 64)}, FreshDocument: true}
	want := map[string]string{
		"none failed": "",
		"some failed": "; model call failed, chunks without the extra: keywords 1, metadata 2 of 2",
		"all failed":  "; model call failed, chunks without the extra: keywords 2, questions 2, metadata 2 of 2",
	}
	if len(results) != len(want) {
		t.Fatalf("%d results", len(results))
	}
	for name, data := range results {
		result, err := visioncanonical.ValidateResult(data, expected, testLimits())
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		if got := extrasReport(result); got != want[name] {
			t.Errorf("%s: note %q, want %q", name, got, want[name])
		}
	}
	if extrasReport(&visioncanonical.Result{}) != "" {
		t.Error("a result without the counts has a note")
	}
}

// TestExtrasFailureNoteReachesTheStep pins U12 in the run: a range whose
// result counts failed extras calls ends with its canonical step naming them,
// and the run succeeds (the document ends DONE, as in the fork).
func TestExtrasFailureNoteReachesTheStep(t *testing.T) {
	canonical := recordedDocling(t)
	canonical.ExtrasFailures = &visioncanonical.ExtrasFailures{Keywords: 2}
	sidecar := &fakeSidecar{plan: extrasPlan(tocChatRef), canonical: canonical}
	progress := &recordedProgress{}
	if _, err := figureRunner(sidecar, extrasStore(entity.JSONMap{"auto_keywords": 3}), &fakeModels{}).Run(context.Background(), tocInput(), progress); err != nil {
		t.Fatal(err)
	}
	noted := 0
	for _, step := range progress.steps {
		if strings.HasPrefix(step, "canonical ") {
			if !strings.HasSuffix(step, fmt.Sprintf("; model call failed, chunks without the extra: keywords 2 of %d", len(canonical.Chunks))) {
				t.Fatalf("step %q lacks the note", step)
			}
			noted++
		}
	}
	if noted != 2 {
		t.Fatalf("steps %v", progress.steps)
	}
}
