package knowledge_compile

import "testing"

// T5 (RC-649 U7c): a status event of a document that holds no compiled product
// (the toggle now enqueues one for every document of a scheduled dataset) is
// acked and changes nothing: nothing is merged into the dataset products and
// the store stays empty.
func TestRC649U7cT5_StatusEventOfADocumentWithoutProductsChangesNothing(t *testing.T) {
	h := newRC653Harness(t)
	h.setDoc(t, "d1", "1")
	if err := h.process(rc653Event("d1", EventTypeEnabled)); err != nil {
		t.Fatalf("processBatch = %v, want the batch acked", err)
	}
	if h.retracted("d1") || h.structureStripped("d1") {
		t.Fatal("d1 was retracted or its structure stripped on an enabled event, but it is at status 1")
	}
	if h.merged("d1") {
		t.Fatal("d1 was merged into the dataset navigation, but it holds no product")
	}
	if len(h.store.items) != 0 {
		t.Fatalf("contribution store %v, want empty", h.store.items)
	}
}
