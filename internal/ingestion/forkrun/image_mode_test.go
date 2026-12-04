package forkrun

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// The T3a pins of fork_sidecar.image_model (T3A_DESIGN.md 2.4): figure
// description follows image_model, every other chat-shaped slot chat_model.

// modeCells are the four chat_model x image_model cells of P3-P10.
var modeCells = []struct{ chat, image string }{
	{visioncanonical.ChatModeStub, visioncanonical.ChatModeStub},
	{visioncanonical.ChatModeStub, visioncanonical.ChatModeCloud},
	{visioncanonical.ChatModeCloud, visioncanonical.ChatModeStub},
	{visioncanonical.ChatModeCloud, visioncanonical.ChatModeCloud},
}

// The resolved bases of fakeModels' chat and image defaults (cloud mode keeps them).
const (
	fakeChatBase  = "https://api.cloud.example/v1"
	fakeImageBase = "https://image.cloud.example/v1"
)

func otherMode(mode string) string {
	if mode == visioncanonical.ChatModeStub {
		return visioncanonical.ChatModeCloud
	}
	return visioncanonical.ChatModeStub
}

func baseFor(mode, cloudBase string) string {
	if mode == visioncanonical.ChatModeStub {
		return stubURL
	}
	return cloudBase
}

// allSlotsPlan is a document that describes figures, has a TOC and runs the
// LLM extras under the tenant's llm_id; allSlotsStore is its store.
func allSlotsPlan() *visioncanonical.PlanResult {
	plan := figurePlan()
	plan.TOC, plan.LLMExtras, plan.ChatLLMID = true, true, tocChatRef
	return plan
}

func allSlotsStore() *fakeStore {
	store := figureStore()
	store.defaults.LLMID = tocChatRef
	store.profile.ParserConfig = entity.JSONMap{"toc_extraction": true, "auto_keywords": 3}
	return store
}

// TestImageModeDecidesOnlyTheImageSlot pins P3-P6: in each cell, a document
// with figures, TOC and extras gets an image slot whose mode and base follow
// image_model, and TOC and extras slots that follow chat_model.
func TestImageModeDecidesOnlyTheImageSlot(t *testing.T) {
	for _, cell := range modeCells {
		t.Run("chat "+cell.chat+" image "+cell.image, func(t *testing.T) {
			sidecar := &fakeSidecar{plan: allSlotsPlan(), canonical: recordedDocling(t)}
			runner := figureRunner(sidecar, allSlotsStore(), &fakeModels{})
			runner.ChatMode, runner.ImageMode = cell.chat, cell.image
			runner.ChatKeyFile = keyFile(t, "chat-key\n", true)
			runner.ImageKeyFile = imageKeyFile(t, "image-key\n", true)
			if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
				t.Fatal(err)
			}
			images, extras := slotsOf(t, sidecar), chatSlotsOf(t, sidecar)
			if len(sidecar.requests) != len(images) {
				t.Fatalf("%d index requests, %d canonical requests", len(sidecar.requests), len(images))
			}
			for i := range images {
				image, toc, extra := images[i].Config, sidecar.requests[i].ChatModelConfig, extras[i]
				if image == nil || image.Mode != cell.image || image.APIBase != baseFor(cell.image, fakeImageBase) {
					t.Errorf("range %d image slot %+v; want mode %s", i, image, cell.image)
				}
				for name, slot := range map[string]*visioncanonical.ChatModelConfig{"toc": toc, "extras": extra} {
					if slot == nil || slot.Mode != cell.chat || slot.APIBase != baseFor(cell.chat, fakeChatBase) {
						t.Errorf("range %d %s slot %+v; want mode %s", i, name, slot, cell.chat)
					}
				}
			}
		})
	}
}

// admitProbe runs one re-parse request of tocInput's document under the given
// modes and stub URL, with the chat and image defaults models answers and the
// verdict the admitter returns; it reports the request's error.
func admitProbe(t *testing.T, chat, image, stub string, models *fakeModels, verdict visioncanonical.AdmitVerdict) error {
	t.Helper()
	store := allSlotsStore()
	in := tocInput()
	adm, admitter := admissionsFor(t, store, models, in.Doc)
	adm.ChatMode, adm.ImageMode, adm.ChatStubURL = chat, image, stub
	admitter.verdict = func(visioncanonical.AdmitDocument) visioncanonical.AdmitVerdict { return verdict }
	useAdmissions(t, adm)
	_, err := AdmitDocuments(context.Background(), in.KB, in.Tenant, []*entity.Document{in.Doc})
	return err
}

// TestImageModeDecidesOnlyTheImageVerdict pins P7-P10 through admitResources
// (AdmitDocuments), which keeps only the verdict. Each slot is probed alone:
// its fixture is admitted only under the slot's own mode (stub: a stub URL the
// stub rule admits and a base the cloud rule refuses; cloud: the reverse), so
// the request refuses exactly when the wrong mode reaches that slot. The other
// mode is the cell's, so a slot that reads the other key's mode is refused in
// the mixed cells; the control flips the slot's own mode and must refuse.
func TestImageModeDecidesOnlyTheImageVerdict(t *testing.T) {
	const refusedBase, refusedStub = "https://my_model.example/v1", "https://chat-stub"
	fixture := func(mode, validBase string) (base, stub string) {
		if mode == visioncanonical.ChatModeStub {
			return refusedBase, stubURL
		}
		return validBase, refusedStub
	}
	for _, cell := range modeCells {
		t.Run("chat "+cell.chat+" image "+cell.image, func(t *testing.T) {
			// The image slot: a figures verdict, no chat slot.
			base, stub := fixture(cell.image, fakeImageBase)
			image := visioncanonical.ChatModelConfig{Ref: imageRef, LLMFactory: "OpenRouter", LLMName: "image-model",
				ModelType: visioncanonical.ImageModelType, APIBase: base, MaxTokens: 8192}
			figures := visioncanonical.AdmitVerdict{Refused: []string{}, FigureDescription: true}
			if err := admitProbe(t, cell.chat, cell.image, stub, &fakeModels{image: &image}, figures); err != nil {
				t.Errorf("image slot under its mode %s: %v", cell.image, err)
			}
			if err := admitProbe(t, cell.chat, otherMode(cell.image), stub, &fakeModels{image: &image}, figures); !errors.Is(err, ErrNotAdmitted) {
				t.Errorf("image slot under the wrong mode: %v; want a refusal", err)
			}
			// The chat slots: a TOC and extras verdict, no image slot.
			base, stub = fixture(cell.chat, fakeChatBase)
			chat := visioncanonical.ChatModelConfig{Ref: tocChatRef, LLMFactory: "OpenAI-API-Compatible", LLMName: "chat-model",
				ModelType: visioncanonical.ChatModelType, APIBase: base, MaxTokens: 16384}
			toc := visioncanonical.AdmitVerdict{Refused: []string{}, TOC: true, LLMExtras: true, ChatLLMID: tocChatRef}
			if err := admitProbe(t, cell.chat, cell.image, stub, &fakeModels{chat: &chat}, toc); err != nil {
				t.Errorf("chat slots under their mode %s: %v", cell.chat, err)
			}
			if err := admitProbe(t, otherMode(cell.chat), cell.image, stub, &fakeModels{chat: &chat}, toc); !errors.Is(err, ErrNotAdmitted) {
				t.Errorf("chat slots under the wrong mode: %v; want a refusal", err)
			}
		})
	}
}

// TestImageStubNeverNeedsTheImageKey pins P12: image_model stub with
// chat_model cloud and no image key file runs a figures and TOC document (the
// image slot is present and stub); the chat key is still required.
func TestImageStubNeverNeedsTheImageKey(t *testing.T) {
	run := func(chatKey bool) (*fakeSidecar, *fakeStore, error) {
		plan := figurePlan()
		plan.TOC, plan.ChatLLMID = true, tocChatRef
		store := figureStore()
		store.defaults.LLMID = tocChatRef
		store.profile.ParserConfig = entity.JSONMap{"toc_extraction": true}
		sidecar := &fakeSidecar{plan: plan, canonical: recordedDocling(t)}
		runner := figureRunner(sidecar, store, &fakeModels{})
		runner.ChatMode, runner.ImageMode = visioncanonical.ChatModeCloud, visioncanonical.ChatModeStub
		runner.ChatKeyFile = keyFile(t, "chat-key\n", chatKey)
		runner.ImageKeyFile = imageKeyFile(t, "", false)
		_, err := runner.Run(context.Background(), tocInput(), nil)
		return sidecar, store, err
	}
	sidecar, _, err := run(true)
	if err != nil {
		t.Fatalf("image stub without an image key: %v", err)
	}
	for i, slot := range slotsOf(t, sidecar) {
		if slot.Config == nil || slot.Config.Mode != visioncanonical.ChatModeStub {
			t.Fatalf("range %d image slot %+v; want present and stub", i, slot.Config)
		}
	}
	if _, store, err := run(false); err == nil || !strings.Contains(err.Error(), "fork_sidecar.chat_model is cloud but the chat key file") ||
		len(store.order) != 0 {
		t.Fatalf("chat cloud without a chat key: err = %v, order = %v; want the chat key refusal before the purge", err, store.order)
	}
}

// TestImageCloudUnresolvableNeedsNoKey pins P12b: under image_model cloud an
// image default the fork raises on parses without descriptions and never
// requires the image key.
func TestImageCloudUnresolvableNeedsNoKey(t *testing.T) {
	sidecar := &fakeSidecar{plan: figurePlan(), canonical: recordedDocling(t)}
	models := &fakeModels{imageErr: fmt.Errorf("%w: no provider OpenRouter", ErrImageModelUnresolvable)}
	runner := figureRunner(sidecar, figureStore(), models)
	runner.ImageMode = visioncanonical.ChatModeCloud
	runner.ImageKeyFile = imageKeyFile(t, "", false)
	if _, err := runner.Run(context.Background(), tocInput(), nil); err != nil {
		t.Fatalf("unresolvable default under image_model cloud without a key: %v", err)
	}
	for i, slot := range slotsOf(t, sidecar) {
		if slot.Config != nil || !*slot.Unresolvable {
			t.Fatalf("range %d slot %+v; want the unresolvable flag", i, slot)
		}
	}
}

// TestChatEndpointUnknownModeIsSlotNeutral pins P14: the default branch serves
// both mode keys, so its text names neither.
func TestChatEndpointUnknownModeIsSlotNeutral(t *testing.T) {
	_, err := ChatEndpoint(visioncanonical.ChatModelConfig{Ref: "r", APIBase: fakeChatBase}, "Cloud", stubURL)
	if err == nil || err.Error() != `fork profile: model mode "Cloud" is neither stub nor cloud` {
		t.Fatalf("err = %v", err)
	}
}
