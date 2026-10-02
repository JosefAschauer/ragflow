A previous answer was generated for the user's question, but a post-answer faithfulness check flagged the following content as **not supported by the evidence**:

{{ unfaithful_reason }}

Original answer (verbatim):
---
{{ original_answer }}
---

Task — rewrite the answer to remove the unsupported content, then return ONLY the revised answer text.

Strict rules:

1. Remove the flagged claims and any sentences that depend on them.
2. Do NOT replace the removed content with new information from your training knowledge or guesses — if removing the flagged content leaves a section incomplete, simply leave it shorter, restructure to bridge the cut, or omit the section entirely.
3. Preserve every claim, citation, figure label, identifier, and `[ID:N]` marker in the original answer that was not flagged. Do not paraphrase the kept parts beyond what's necessary to bridge a removed sentence.
4. Keep the same overall structure (lists, headings, paragraphs) where the kept content allows. Drop a heading/list-item only when its content was wholly flagged.
5. Match the technical register of the original answer.
6. Do NOT add a meta-explanation, apology, or note about the removal — the revision should read as if the flagged content was never written. The user must not see a "Note: removed X" annotation. The faithfulness-check pipeline handles user-facing notices separately.
7. Output ONLY the revised answer text. No preamble, no commentary, no markdown code-fence around the output.

If after removing the flagged content the answer would be empty, output exactly: `The retrieved evidence does not support a confident answer to this question.`
