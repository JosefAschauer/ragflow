package forkrun

import (
	"bytes"
	"context"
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

// imageRef is the tenant's image default (Tenant.img2txt_id) of the figure
// fixtures: a composite name, as the lab's live defaults are.
const imageRef = "vlm-x@default@OpenRouter"

// goldenImageRequests holds the parse requests canonicalRange builds for one
// document in the three slot states (T1 design 4.2, pin G1); the sidecar's
// read_request is pinned against the same file (test_canonical.py, pin S1).
const goldenImageRequests = "../../../vision_sidecar/testdata/go_parse_request_image.json"

func figurePlan() *visioncanonical.PlanResult {
	plan := twoRanges()
	plan.FigureDescription = true
	return plan
}

// figureStore is a store with a prior ledger row (the run purges only then, so
// the "before the purge" pins bite) and the tenant's image default.
func figureStore() *fakeStore {
	store := priorStore()
	store.defaults = entity.UserTenant{TenantID: "trial-tenant", Img2TxtID: imageRef}
	return store
}

func figureRunner(sidecar *fakeSidecar, store *fakeStore, models *fakeModels) *Runner {
	runner := testRunner(sidecar, store, nil)
	runner.Purger, runner.Models = orderedPurger{store}, models
	runner.ChatMode, runner.ImageMode, runner.ChatStubURL, runner.LLMCache = "stub", "stub", stubURL, newMemLLMCache()
	return runner
}

// imageKeyFile returns the path of an image key file holding content, or of a
// file that does not exist when present is false.
func imageKeyFile(t *testing.T, content string, present bool) string {
	t.Helper()
	return keyFile(t, content, present)
}

type slotWire struct {
	Config       *visioncanonical.ChatModelConfig `json:"image_model_config"`
	Unresolvable *bool                            `json:"image_model_unresolvable"`
}

// slotsOf decodes the image slot of every canonical request the fake received;
// both keys must be present in each.
func slotsOf(t *testing.T, sidecar *fakeSidecar) []slotWire {
	t.Helper()
	if len(sidecar.canonRequests) == 0 {
		t.Fatal("no canonical request")
	}
	var slots []slotWire
	for _, raw := range sidecar.canonRequests {
		var keys map[string]json.RawMessage
		var slot slotWire
		if json.Unmarshal(raw, &keys) != nil || json.Unmarshal(raw, &slot) != nil || keys["image_model_config"] == nil || slot.Unresolvable == nil {
			t.Fatalf("request without both image keys: %s", raw)
		}
		slots = append(slots, slot)
	}
	return slots
}

// TestFigureVerdictFalseSendsNoModel pins A1: a document that describes no
// figure never asks the image resolver, even with a tenant default, and every
// parse request carries null and false.
func TestFigureVerdictFalseSendsNoModel(t *testing.T) {
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	models := &fakeModels{}
	if _, err := figureRunner(sidecar, figureStore(), models).Run(context.Background(), tocInput(), nil); err != nil {
		t.Fatal(err)
	}
	if len(models.imageAsked) != 0 {
		t.Fatalf("image resolver asked %v", models.imageAsked)
	}
	for i, raw := range sidecar.canonRequests {
		if !bytes.Contains(raw, []byte(`"image_model_config":null,"image_model_unresolvable":false`)) {
			t.Fatalf("range %d: %s", i, raw)
		}
	}
}

// TestFigureResolvedStubSlot pins A2: a resolved default carries the stub
// endpoint and mode on every range, resolved once from the tenant row.
func TestFigureResolvedStubSlot(t *testing.T) {
	sidecar := &fakeSidecar{plan: figurePlan(), canonical: recordedDocling(t)}
	models := &fakeModels{}
	if _, err := figureRunner(sidecar, figureStore(), models).Run(context.Background(), tocInput(), nil); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(models.imageAsked, []string{"trial-tenant||" + imageRef}) {
		t.Fatalf("image resolver asked %v", models.imageAsked)
	}
	for i, slot := range slotsOf(t, sidecar) {
		c := slot.Config
		if c == nil || *slot.Unresolvable || c.Ref != imageRef || c.ModelType != visioncanonical.ImageModelType ||
			c.APIBase != stubURL || c.Mode != visioncanonical.ChatModeStub || c.LLMName != "image-model" {
			t.Fatalf("range %d slot %+v, unresolvable %v", i, c, *slot.Unresolvable)
		}
	}
}

// TestFigureUnresolvableDefaultParsesWithoutDescriptions pins A3: an
// unresolvable default admits the document, sends null and true, and the
// canonical step message names the skip.
func TestFigureUnresolvableDefaultParsesWithoutDescriptions(t *testing.T) {
	sidecar := &fakeSidecar{plan: figurePlan(), canonical: recordedDocling(t)}
	models := &fakeModels{imageErr: fmt.Errorf("%w: no provider OpenRouter", ErrImageModelUnresolvable)}
	progress := &recordedProgress{}
	if _, err := figureRunner(sidecar, figureStore(), models).Run(context.Background(), tocInput(), progress); err != nil {
		t.Fatal(err)
	}
	for i, slot := range slotsOf(t, sidecar) {
		if slot.Config != nil || !*slot.Unresolvable {
			t.Fatalf("range %d slot %+v", i, slot)
		}
	}
	canonical := 0
	for _, step := range progress.steps {
		if strings.HasPrefix(step, "canonical ") {
			canonical++
			if !strings.HasSuffix(step, "; figure descriptions skipped: image model not resolvable") {
				t.Fatalf("step %q lacks the skip note", step)
			}
		}
	}
	if canonical != 2 {
		t.Fatalf("steps %v", progress.steps)
	}
}

// TestFigureRefusalsComeBeforeThePurge pins A4, A5 and A11 (run halves) and the
// admission halves of A4 and A11: a refusal by name, an empty default name and
// a failed store read end the run before the purge of a prior run; a re-parse
// request gets the same text as the document's refusal reason (a store read
// error included, the recorded deviation of D2), never the unresolvable flag.
func TestFigureRefusalsComeBeforeThePurge(t *testing.T) {
	for name, tc := range map[string]struct {
		models      *fakeModels
		defaultName string
		admit       bool
	}{
		"A4 refused by name":  {&fakeModels{imageErr: fmt.Errorf("image model %q: %w", imageRef, ErrChatKeyPayload)}, imageRef, true},
		"A5 no default name":  {&fakeModels{}, "", false},
		"A11 store read fail": {&fakeModels{imageErr: storeReadError{errors.New("dial tcp: connection refused")}}, imageRef, true},
	} {
		t.Run(name, func(t *testing.T) {
			store := figureStore()
			store.defaults.Img2TxtID = tc.defaultName
			in := tocInput()
			sidecar := &fakeSidecar{plan: figurePlan(), canonical: recordedDocling(t)}
			_, runErr := figureRunner(sidecar, store, tc.models).Run(context.Background(), in, nil)
			if runErr == nil || errors.Is(runErr, ErrNotAdmitted) || len(store.order) != 0 {
				t.Fatalf("run: err = %v, order = %v; want a model error before any purge or ledger", runErr, store.order)
			}
			if errors.Is(runErr, ErrImageModelUnresolvable) {
				t.Fatalf("run: %v is the unresolvable outcome", runErr)
			}
			if !tc.admit {
				return
			}
			adm, admitter := admissionsFor(t, store, tc.models, in.Doc)
			admitter.verdict = func(visioncanonical.AdmitDocument) visioncanonical.AdmitVerdict {
				return visioncanonical.AdmitVerdict{Refused: []string{}, FigureDescription: true}
			}
			useAdmissions(t, adm)
			_, err := AdmitDocuments(context.Background(), in.KB, in.Tenant, []*entity.Document{in.Doc})
			if !errors.Is(err, ErrNotAdmitted) || err.Error() != "document docling_outline: "+runErr.Error() {
				t.Fatalf("request: %v\nrun:     %v", err, runErr)
			}
		})
	}
}

// TestFigureCloudModeNeedsTheImageKeyBeforeThePurge pins A6 and T3a P11: under
// image_model: cloud (chat_model: stub) a document that describes figures
// needs a non-empty image key file before the run's purge, and the refusal
// names image_model; the chat key file neither stands in for it nor is read.
func TestFigureCloudModeNeedsTheImageKeyBeforeThePurge(t *testing.T) {
	for _, image := range []string{"", " \n"} {
		for _, chatKey := range []bool{true, false} {
			t.Run(fmt.Sprintf("image %q chat key %v", image, chatKey), func(t *testing.T) {
				store := figureStore()
				runner := figureRunner(&fakeSidecar{plan: figurePlan(), canonical: recordedDocling(t)}, store, &fakeModels{})
				runner.ImageMode = visioncanonical.ChatModeCloud
				runner.ChatKeyFile = keyFile(t, "chat-key\n", chatKey)
				runner.ImageKeyFile = imageKeyFile(t, image, image != "")
				_, err := runner.Run(context.Background(), tocInput(), nil)
				if err == nil || !strings.Contains(err.Error(), "fork_sidecar.image_model is cloud but the image key file") || len(store.order) != 0 {
					t.Fatalf("err = %v, order = %v; want the image key refusal before the purge", err, store.order)
				}
			})
		}
	}
}

// TestFigureSameProviderTwoSlots pins A7: chat and image defaults on one row,
// TOC and figures both needed: two slots from one row, each with its own ref,
// and both modes cloud need both key files.
func TestFigureSameProviderTwoSlots(t *testing.T) {
	plan := figurePlan()
	row := "shared-model@default@OpenRouter"
	plan.TOC, plan.ChatLLMID = true, row
	run := func(chatKey, imageKey bool) (*fakeSidecar, *fakeModels, error) {
		store := figureStore()
		store.defaults.LLMID, store.defaults.Img2TxtID = row, row
		store.profile.ParserConfig = entity.JSONMap{"toc_extraction": true}
		sidecar := &fakeSidecar{plan: plan, canonical: recordedDocling(t)}
		runtime := "shared-model"
		shared := visioncanonical.ChatModelConfig{Ref: row, LLMFactory: "OpenRouter", LLMName: "shared-model",
			APIBase: "https://openrouter.ai/api/v1", MaxTokens: 8192, RuntimeModelName: &runtime}
		chat, image := shared, shared
		chat.ModelType, image.ModelType = visioncanonical.ChatModelType, visioncanonical.ImageModelType
		models := &fakeModels{chat: &chat, image: &image}
		runner := figureRunner(sidecar, store, models)
		runner.ChatMode, runner.ImageMode = visioncanonical.ChatModeCloud, visioncanonical.ChatModeCloud
		runner.ChatKeyFile = keyFile(t, "shared-key\n", chatKey)
		runner.ImageKeyFile = imageKeyFile(t, "shared-key\n", imageKey)
		_, err := runner.Run(context.Background(), tocInput(), nil)
		return sidecar, models, err
	}
	sidecar, models, err := run(true, true)
	if err != nil {
		t.Fatal(err)
	}
	if len(models.chatAsked) != 1 || len(models.imageAsked) != 1 {
		t.Fatalf("chat asked %v, image asked %v", models.chatAsked, models.imageAsked)
	}
	for i, slot := range slotsOf(t, sidecar) {
		chat := sidecar.requests[i].ChatModelConfig
		if slot.Config == nil || slot.Config.Ref != row || slot.Config.ModelType != visioncanonical.ImageModelType || slot.Config.Mode != "cloud" ||
			chat == nil || chat.Ref != row || chat.ModelType != visioncanonical.ChatModelType || chat.Mode != "cloud" {
			t.Fatalf("range %d image slot %+v, chat slot %+v", i, slot.Config, chat)
		}
	}
	for name, keys := range map[string][2]bool{"no chat key": {false, true}, "no image key": {true, false}} {
		if _, _, err := run(keys[0], keys[1]); err == nil {
			t.Fatalf("%s: the run started", name)
		}
	}
}

// TestFigureOtherProviderNeedsOnlyTheImageKey pins A8: chat and image models on
// different endpoints, image_model: cloud, figures but no TOC or extras: the
// image key alone admits the document; the chat key file is never required,
// also under chat_model: cloud (runOnlyChecks asks for it only for a TOC or
// the extras).
func TestFigureOtherProviderNeedsOnlyTheImageKey(t *testing.T) {
	for _, chatMode := range []string{visioncanonical.ChatModeStub, visioncanonical.ChatModeCloud} {
		t.Run("chat "+chatMode, func(t *testing.T) {
			store := figureStore()
			store.defaults.LLMID = "chat-model@LLM@OpenAI-API-Compatible"
			sidecar := &fakeSidecar{plan: figurePlan(), canonical: recordedDocling(t)}
			models := &fakeModels{}
			runner := figureRunner(sidecar, store, models)
			runner.ChatMode, runner.ImageMode = chatMode, visioncanonical.ChatModeCloud
			runner.ChatKeyFile = keyFile(t, "", false)
			runner.ImageKeyFile = imageKeyFile(t, "image-key\n", true)
			if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
				t.Fatal(err)
			}
			if len(models.chatAsked) != 0 {
				t.Fatalf("chat asked %v", models.chatAsked)
			}
			for i, slot := range slotsOf(t, sidecar) {
				if slot.Config == nil || slot.Config.APIBase != "https://image.cloud.example/v1" || slot.Config.Mode != "cloud" {
					t.Fatalf("range %d slot %+v", i, slot.Config)
				}
			}
		})
	}
}

// rebuildingSidecar rebuilds the request through the admission's rebuild hook
// (the release step's path) and records both.
type rebuildingSidecar struct {
	*fakeSidecar
	built, rebuilt []byte
}

func (s *rebuildingSidecar) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
	call := admissionCallOf(ctx)
	src, err := call.holder.src(ctx)
	if err != nil {
		return nil, err
	}
	s.built = append([]byte(nil), request...)
	if s.rebuilt, err = call.rebuild(src); err != nil {
		return nil, err
	}
	return s.fakeSidecar.Canonical(ctx, s.rebuilt, expected, workdir)
}

// TestFigureRebuiltRequestCarriesTheSlot pins A9: the request the admission
// rebuilds after a release carries the same slot.
func TestFigureRebuiltRequestCarriesTheSlot(t *testing.T) {
	for name, slot := range map[string]imageSlot{
		"resolved":     {config: &visioncanonical.ChatModelConfig{Ref: imageRef, LLMFactory: "OpenRouter", LLMName: "vlm", ModelType: "vision", APIBase: stubURL, MaxTokens: 8192, Mode: "stub"}},
		"unresolvable": {unresolvable: true},
	} {
		t.Run(name, func(t *testing.T) {
			in := tocInput()
			store := pipeStore()
			source, _ := store.SourceBytes(context.Background(), in.Doc)
			holder := newSourceHolder(in.Doc, store, source)
			fake := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
			sidecar := &rebuildingSidecar{fakeSidecar: fake}
			runner := testRunner(fake, store, &fakePurger{})
			runner.Sidecar = sidecar
			scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: in.Doc.ID, Generation: "log-1"}
			if _, _, err := runner.canonicalRange(context.Background(), in, scope, holder, "0123456789abcdef0123456789abcdef",
				twoRanges().Ranges[0], map[string]any{}, map[string]any{}, slot, nil, 0); err != nil {
				t.Fatal(err)
			}
			var built, rebuilt slotWire
			if json.Unmarshal(sidecar.built, &built) != nil || json.Unmarshal(sidecar.rebuilt, &rebuilt) != nil {
				t.Fatal("undecodable request")
			}
			if !reflect.DeepEqual(built, rebuilt) || *rebuilt.Unresolvable != slot.unresolvable || (rebuilt.Config == nil) != (slot.config == nil) {
				t.Fatalf("built %+v, rebuilt %+v", built, rebuilt)
			}
		})
	}
}

// TestFigureOtherAdmitModelsCallersNeverResolveTheImage pins A10: the
// enrichment and visual-graph inputs never ask for the image model, even with
// a tenant image default.
func TestFigureOtherAdmitModelsCallersNeverResolveTheImage(t *testing.T) {
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1, SettingsGeneration: 4,
		ParserConfig: entity.JSONMap{"vision_retrieval_id": "jina-v4@default@HuggingFace", "visual_graph_enabled": true,
			"visual_graph_align_k": 8}},
		docConfig: &entity.ForkDocumentConfig{}, defaults: entity.UserTenant{TenantID: "trial-tenant", Img2TxtID: imageRef}}
	r, models := enrichRunner(t, &enrichSidecar{call: doneCall("7")}, store)
	if _, err := r.PrepareEnrich(context.Background(), enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7",
		VisionForDoc: true})); err != nil {
		t.Fatal(err)
	}
	lang := "English"
	if _, err := r.VisualGraphInput(context.Background(), &entity.Knowledgebase{ID: "trial-kb", TenantID: "trial-tenant", EmbdID: "embd", Language: &lang}); err != nil {
		t.Fatal(err)
	}
	if len(models.imageAsked) != 0 {
		t.Fatalf("image resolver asked %v", models.imageAsked)
	}
}

// TestGoParseRequestImageGolden pins G1: the parse requests canonicalRange
// builds in the three slot states are byte for byte the golden the sidecar
// reads (FORKRUN_UPDATE_GOLDEN=1 rewrites it), and each passes ValidateRequest.
func TestGoParseRequestImageGolden(t *testing.T) {
	type entry struct {
		Name    string          `json:"name"`
		Request json.RawMessage `json:"request"`
	}
	var entries []entry
	for _, state := range []struct {
		name       string
		plan       *visioncanonical.PlanResult
		models     *fakeModels
		defaultRef string
	}{
		{"resolved", figurePlan(), &fakeModels{}, imageRef},
		{"unresolvable", figurePlan(), &fakeModels{imageErr: fmt.Errorf("%w: no provider", ErrImageModelUnresolvable)}, imageRef},
		{"none", twoRanges(), &fakeModels{}, ""},
	} {
		store := figureStore()
		store.visionGeneration = wireGeneration // the golden's case is at gN, N≠0
		store.defaults.Img2TxtID = state.defaultRef
		store.profile.ParserConfig = entity.JSONMap{"layout_recognize": "DeepDOC"}
		sidecar := &fakeSidecar{plan: state.plan, canonical: recordedDocling(t)}
		if _, err := figureRunner(sidecar, store, state.models).Run(context.Background(), tocInput(), nil); err != nil {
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
		must(t, os.WriteFile(goldenImageRequests, got, 0o644))
	}
	want, err := os.ReadFile(goldenImageRequests)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(got, want) {
		t.Fatalf("the parse requests differ from %s (the sidecar's reader is pinned against that file)", goldenImageRequests)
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

// endpointCases are the api_base shapes of review F1 and its fix review (N1,
// N2), and the slot shapes of P-PARSERS T2 U10 (pins W4, EP4). endpoint is the
// sidecar's _model_endpoint(config, ("http", "https")) verdict (ChatEndpoint,
// every lane); slot adds the Go readers' bounds (slotCheck: chat, image, extras
// and enrichment lanes): a base over 255 bytes or padded is refused there
// although the sidecar's urlsplit would take it, and a profile or runtime name
// over 512 characters (counted as characters: the names are multibyte here) is
// refused by every reader. profile and runtime are the names' lengths in
// characters, 0 for the default.
var endpointCases = map[string]struct {
	base             string
	endpoint, slot   bool
	profile, runtime int
}{
	"valid host":          {"https://openrouter.ai/api/v1", true, true, 0, 0},
	"valid host port":     {"http://llm.local:11434/v1", true, true, 0, 0},
	"port 0":              {"http://llm.local:0/v1", true, true, 0, 0},
	"empty port":          {"http://llm.local:/v1", true, true, 0, 0},
	"kelvin sign host":    {"http://\u212Aey.com/", true, true, 0, 0},
	"underscore host":     {"https://my_model.example/v1", false, false, 0, 0},
	"ipv6 literal":        {"http://[::1]:8000/v1", false, false, 0, 0},
	"port out of range":   {"http://llm.local:70000/v1", false, false, 0, 0},
	"over-length":         {"https://api.example/" + strings.Repeat("a", 250), true, false, 0, 0},
	"padded":              {" https://openrouter.ai/api/v1", true, false, 0, 0},
	"trailing space":      {"https://openrouter.ai/api/v1 ", true, false, 0, 0},
	"bracket in userinfo": {"http://a[@h:80/v1", false, false, 0, 0},
	"ipvfuture host":      {"http://[v1.foo]:80/v1", true, true, 0, 0},
	"profile 512":         {"https://openrouter.ai/api/v1", true, true, 512, 0},
	"profile 513":         {"https://openrouter.ai/api/v1", true, false, 513, 0},
	"runtime name 512":    {"https://openrouter.ai/api/v1", true, true, 0, 512},
	"runtime name 513":    {"https://openrouter.ai/api/v1", true, false, 0, 513},
}

// slotNames sets a case's profile and runtime name on config (multibyte
// characters, so a byte count would differ).
func slotNames(config *visioncanonical.ChatModelConfig, profile, runtime int) {
	if profile > 0 {
		p := strings.Repeat("\u00e9", profile)
		config.Profile = &p
	}
	if runtime > 0 {
		r := strings.Repeat("\u00e9", runtime)
		config.RuntimeModelName = &r
	}
}

// TestModelEndpointRule pins ChatEndpoint to the sidecar's endpoint rule in
// cloud mode and, for an http base, in stub mode.
func TestModelEndpointRule(t *testing.T) {
	for name, c := range endpointCases {
		_, err := ChatEndpoint(visioncanonical.ChatModelConfig{Ref: "r", APIBase: c.base}, "cloud", "")
		if (err == nil) != c.endpoint {
			t.Errorf("cloud %s: err = %v, want ok %v", name, err, c.endpoint)
		}
		if strings.HasPrefix(strings.TrimSpace(c.base), "http://") {
			_, err := ChatEndpoint(visioncanonical.ChatModelConfig{Ref: "r"}, "stub", c.base)
			if (err == nil) != c.endpoint {
				t.Errorf("stub %s: err = %v, want ok %v", name, err, c.endpoint)
			}
		}
		if c.endpoint {
			config := visioncanonical.ChatModelConfig{Ref: "r", APIBase: c.base}
			slotNames(&config, c.profile, c.runtime)
			if err := slotCheck(config); (err == nil) != c.slot {
				t.Errorf("slotCheck %s: err = %v, want ok %v", name, err, c.slot)
			}
		}
	}
}

// TestEndpointRefusedBeforeThePurge pins F1 on both lanes: in cloud mode an
// image or chat api_base the sidecar would refuse ends the run before the purge
// of a prior run, and a re-parse request is refused; a valid one runs.
func TestEndpointRefusedBeforeThePurge(t *testing.T) {
	for _, lane := range []string{"image", "chat"} {
		for name, c := range endpointCases {
			t.Run(lane+"/"+name, func(t *testing.T) {
				store := figureStore()
				plan := twoRanges()
				runtime := "m"
				config := visioncanonical.ChatModelConfig{LLMFactory: "OpenRouter", LLMName: "m", APIBase: c.base, MaxTokens: 8192, RuntimeModelName: &runtime}
				slotNames(&config, c.profile, c.runtime)
				models := &fakeModels{}
				if lane == "image" {
					plan.FigureDescription = true
					config.Ref, config.ModelType = imageRef, visioncanonical.ImageModelType
					models.image = &config
				} else {
					plan.TOC, plan.ChatLLMID = true, tocChatRef
					store.defaults.LLMID = tocChatRef
					store.profile.ParserConfig = entity.JSONMap{"toc_extraction": true}
					config.Ref, config.ModelType = tocChatRef, visioncanonical.ChatModelType
					models.chat = &config
				}
				runner := figureRunner(&fakeSidecar{plan: plan, canonical: recordedDocling(t)}, store, models)
				// Only the lane's own mode is cloud: the image lane follows image_model,
				// the chat lane chat_model.
				if lane == "image" {
					runner.ImageMode = visioncanonical.ChatModeCloud
				} else {
					runner.ChatMode = visioncanonical.ChatModeCloud
				}
				runner.ChatKeyFile = keyFile(t, "k\n", true)
				runner.ImageKeyFile = imageKeyFile(t, "k\n", true)
				in := tocInput()
				_, runErr := runner.Run(context.Background(), in, nil)
				if c.slot {
					if runErr != nil {
						t.Fatalf("valid base refused: %v", runErr)
					}
					return
				}
				if runErr == nil || len(store.order) != 0 {
					t.Fatalf("err = %v, order = %v; want a refusal before any purge", runErr, store.order)
				}
				adm, admitter := admissionsFor(t, store, models, in.Doc)
				adm.ChatMode, adm.ImageMode = runner.ChatMode, runner.ImageMode
				admitter.verdict = func(visioncanonical.AdmitDocument) visioncanonical.AdmitVerdict {
					verdict := visioncanonical.AdmitVerdict{Refused: []string{}, FigureDescription: lane == "image", TOC: lane == "chat"}
					if lane == "chat" {
						verdict.ChatLLMID = tocChatRef
					}
					return verdict
				}
				useAdmissions(t, adm)
				if _, err := AdmitDocuments(context.Background(), in.KB, in.Tenant, []*entity.Document{in.Doc}); !errors.Is(err, ErrNotAdmitted) {
					t.Fatalf("re-parse request: %v; want a refusal", err)
				}
			})
		}
	}
}
