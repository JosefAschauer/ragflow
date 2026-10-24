package forkanswer

import (
	"errors"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/forkquery/route"
)

// A LabError's text is the lab's form, its coded form is 102 with that text,
// and errors.As reaches the coded form through Unwrap (the chat handler's
// non-stream branch); every code has a reason.
func TestLabErrorForms(t *testing.T) {
	refusal := Refuse(RefuseQuestionAndMessages)
	if refusal.Error() != "lab refused question_and_messages: "+refusalReasons[RefuseQuestionAndMessages] || !refusal.Refusal {
		t.Errorf("refusal %q", refusal.Error())
	}
	failure := Failure(FailDelegation)
	if failure.Error() != "lab failure delegation: the read delegation could not be registered" || failure.Refusal {
		t.Errorf("failure %q", failure.Error())
	}
	var err error = refusal
	var coded *common.CodedError
	if !errors.As(err, &coded) || coded.Code != common.CodeDataError || coded.Message != refusal.Error() {
		t.Errorf("coded form %#v", coded)
	}
	var lab *LabError
	if !errors.As(err, &lab) || lab != refusal {
		t.Errorf("errors.As loses the LabError")
	}
	if text := RefuseWith(RefuseInvalidMessages, "Every item in `messages` must be an object.").Error(); text != "lab refused invalid_messages: Every item in `messages` must be an object." {
		t.Errorf("own reason %q", text)
	}
	for _, code := range []string{RefuseProfile, RefuseParserConfig, RefuseInvalidMessages, RefuseQuestionAndMessages, RefuseNoStoreHistory,
		RefusePassAllHistory, RefuseChatModelOverride, RefuseTTS, RefuseUseKG, RefuseSQLRetrieval, RefuseWebSearch, RefuseReasoning,
		RefuseKeyword, RefuseCrossLanguages, RefuseTocEnhance, RefuseTagKBs, RefuseAttachments, RefuseVisionRerank, RefuseMetaFilterAuto,
		RefuseVisualGraphHarvest} {
		if _, ok := refusalReasons[code]; !ok {
			t.Errorf("refusal %s without a reason", code)
		}
	}
	for _, code := range []string{FailDelegation, FailWorker, FailStart, FailBusy, FailDeadline, FailMemory, FailBoundary, FailResult, FailGateway, FailDisconnect} {
		if _, ok := failureReasons[code]; !ok {
			t.Errorf("failure %s without a reason", code)
		}
	}
	for _, text := range append(mapValues(refusalReasons), mapValues(failureReasons)...) {
		for _, forbidden := range []string{"not_found", "401", "unauthorized"} {
			if contains(text, forbidden) {
				t.Errorf("reason %q contains %q", text, forbidden)
			}
		}
	}
}

// The service's deadline is the turn budget plus the write margin; the
// stream context ends a margin earlier.
func TestServiceDeadlines(t *testing.T) {
	now := time.Date(2026, 10, 23, 12, 0, 0, 0, time.UTC)
	s := &Service{Timeout: 900 * time.Second, Now: func() time.Time { return now }}
	if !s.Clock().Equal(now) {
		t.Errorf("clock %v", s.Clock())
	}
	deadline := s.Deadline(now)
	if !deadline.Equal(now.Add(900 * time.Second).Add(route.WriteMargin)) {
		t.Errorf("deadline %v", deadline)
	}
	ctx, cancel := s.StreamContext(t.Context(), deadline)
	defer cancel()
	if d, _ := ctx.Deadline(); !d.Equal(now.Add(900 * time.Second)) {
		t.Errorf("stream deadline %v", d)
	}
}

func mapValues(m map[string]string) []string {
	out := make([]string, 0, len(m))
	for _, v := range m {
		out = append(out, v)
	}
	return out
}

func contains(text, sub string) bool {
	for i := 0; i+len(sub) <= len(text); i++ {
		if text[i:i+len(sub)] == sub {
			return true
		}
	}
	return false
}
