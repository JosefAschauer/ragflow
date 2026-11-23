package service

import (
	"encoding/json"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkanswer"
	"ragflow/internal/forkquery/route"
)

// RC-250 P1, P2: the dialog read returns the column texts as the row holds
// them (raw Exec, SQLite unit harness) and the answer frame carries them
// unchanged: a float, an integer above 2^53, "" and a duplicate kb id byte
// for byte (P1), SQL NULL as null (P2). A row whose status is not valid is
// not found.
func TestGetDialogWithColumnTextsRealProjection(t *testing.T) {
	db := setupChatListTestDB(t)
	valid, off := "1", "0"
	for id, status := range map[string]*string{"chat-p1": &valid, "chat-p2": &valid, "chat-off": &off} {
		if err := db.Create(&entity.Chat{ID: id, TenantID: "user-1", LLMID: "m", LLMSetting: entity.JSONMap{},
			PromptConfig: entity.JSONMap{}, KBIDs: entity.JSONSlice{}, DoRefer: "1", Status: status}).Error; err != nil {
			t.Fatal(err)
		}
	}
	p1 := map[string]string{"prompt_config": `{"tts": false, "t": 1.0}`, "llm_setting": `{"n": 9007199254740993, "temperature": 0.10}`,
		"meta_data_filter": ``, "kb_ids": `["kb1", "kb1"]`}
	if err := db.Exec("UPDATE dialog SET prompt_config = ?, llm_setting = ?, meta_data_filter = ?, kb_ids = ? WHERE id = ?",
		p1["prompt_config"], p1["llm_setting"], p1["meta_data_filter"], p1["kb_ids"], "chat-p1").Error; err != nil {
		t.Fatal(err)
	}
	p2 := map[string]string{"prompt_config": `{"tts":true}`, "llm_setting": `{}`, "kb_ids": `["kb2"]`}
	if err := db.Exec("UPDATE dialog SET prompt_config = ?, llm_setting = ?, meta_data_filter = NULL, kb_ids = ? WHERE id = ?",
		p2["prompt_config"], p2["llm_setting"], p2["kb_ids"], "chat-p2").Error; err != nil {
		t.Fatal(err)
	}
	store := dao.NewChatSessionDAO()

	frameColumns := func(t *testing.T, texts dao.DialogColumnTexts) map[string]*string {
		t.Helper()
		body, err := (&forkanswer.AnswerFrame{DialogColumns: forkanswer.DialogColumnsOf(texts)}).Encode()
		if err != nil {
			t.Fatal(err)
		}
		var frame struct {
			DialogColumns map[string]*string `json:"dialog_columns"`
		}
		if err := json.Unmarshal(body, &frame); err != nil {
			t.Fatal(err)
		}
		return frame.DialogColumns
	}
	text := func(p *string) string {
		if p == nil {
			return "<nil>"
		}
		return *p
	}

	t.Run("P1 texts byte for byte", func(t *testing.T) {
		dialog, texts, err := store.GetDialogWithColumnTexts(t.Context(), db, "chat-p1")
		if err != nil {
			t.Fatal(err)
		}
		if dialog.ID != "chat-p1" || dialog.PromptConfig["tts"] != false || len(dialog.KBIDs) != 2 {
			t.Errorf("dialog row %+v", dialog)
		}
		got := map[string]*string{"prompt_config": texts.PromptConfig, "llm_setting": texts.LLMSetting,
			"meta_data_filter": texts.MetaDataFilter, "kb_ids": texts.KBIDs}
		frame := frameColumns(t, texts)
		for name, want := range p1 {
			if got[name] == nil || *got[name] != want {
				t.Errorf("%s: read %q, want %q", name, text(got[name]), want)
			}
			if frame[name] == nil || *frame[name] != want {
				t.Errorf("%s: frame %q, want %q", name, text(frame[name]), want)
			}
		}
	})

	t.Run("P2 NULL is null", func(t *testing.T) {
		_, texts, err := store.GetDialogWithColumnTexts(t.Context(), db, "chat-p2")
		if err != nil {
			t.Fatal(err)
		}
		if texts.MetaDataFilter != nil {
			t.Errorf("meta_data_filter %q, want nil", *texts.MetaDataFilter)
		}
		frame := frameColumns(t, texts)
		if value, ok := frame["meta_data_filter"]; !ok || value != nil {
			t.Errorf("frame meta_data_filter %q (present %v), want null", text(value), ok)
		}
		if text(frame["prompt_config"]) != p2["prompt_config"] || text(frame["kb_ids"]) != p2["kb_ids"] {
			t.Errorf("frame %v", frame)
		}
	})

	t.Run("status not valid", func(t *testing.T) {
		if _, _, err := store.GetDialogWithColumnTexts(t.Context(), db, "chat-off"); err == nil {
			t.Fatal("a dialog whose status is not valid was read")
		}
	})
}

// RC-250 U1/U2 wiring: the fork turn's frame carries the texts the
// completion's dialog read returned (the store's seeded raw strings), NULL as
// null.
func TestForkTurnFrameCarriesDialogColumns(t *testing.T) {
	f := newForkFixture(t, forkDialog(), []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}")}, true)
	prompt, setting, kbs := `{"system": "x", "parameters": [], "t": 1.0}`, `{"temperature": 0.10}`, `["kb-fork", "kb-fork"]`
	f.store.dialogTexts = map[string]dao.DialogColumnTexts{"dialog-fork": {PromptConfig: &prompt, LLMSetting: &setting, KBIDs: &kbs}}
	_, err := f.run(t, `{"chat_id":"dialog-fork","session_id":"session-1","messages":[{"role":"user","content":"hi"}]}`, true, false)
	f.assertServed(t, err, nil, false)
	if len(f.ans.frames) != 1 {
		t.Fatalf("%d frames", len(f.ans.frames))
	}
	got := f.ans.frames[0].DialogColumns
	if got.PromptConfig == nil || *got.PromptConfig != prompt || got.LLMSetting == nil || *got.LLMSetting != setting ||
		got.KBIDs == nil || *got.KBIDs != kbs || got.MetaDataFilter != nil {
		t.Errorf("frame dialog_columns %+v", got)
	}
}
