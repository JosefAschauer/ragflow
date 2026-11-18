You are grounding a user request against retrieved document images.

Task mode:
{{ mode }}

User question:
{{ question }}

Evidence order:
{{ evidence_summary }}

Locator text:
{{ locator_text }}

Rules:
{% if text_only_call %}
1. No images are attached to this request. Every region in it is a `[Region N | text-only]` locator block, and that block's text is the source of truth (rule 20).
2. The `[Region N | text-only]` locator blocks are the evidence itself, not navigation aids (rule 20).
{% else %}
1. Use the provided images as the source of truth.
2. Use the locator text only to find the relevant place in the images. If the locator text disagrees with the image, trust the image.
{% endif %}
3. Do not answer the question yet.
{% if text_only_call %}
4. Each `[Region N | text-only]` block is one evidence unit; read its whole text before extracting from it.
{% else %}
4. The provided images may include full page context images and zoomed-in crops of matched regions. Use the page images to locate the passage and the crops to read exact wording.
{% endif %}
5. Extract only the visible evidence needed for the user request: paragraph text, captions, labels, table cells, figure text, or short surrounding context.
6. For `qa` mode, extract enough visible text to answer the question, but do not summarize, explain, or claim insufficiency if a relevant passage is visible.
6a. For `catalog` mode, treat each evidence-order image or region as a candidate evidence unit. Extract every distinct relevant visible block needed to answer the broad/list request. Do not stop after the first sufficient block. If a selected candidate is not relevant to the user question, ignore it.
7. When the question does not explicitly limit the answer to a single item and the images show multiple distinct relevant items, extract each distinct relevant block instead of stopping after the first sufficient match.
8. Every `qa` or `catalog` block header MUST include an identifier state:
   - `Identifier: EXPLICIT:<id>` when the block describes one specific identifiable item and the page visibly provides an explicit identifier that can be verified for that item. Copy `<id>` verbatim; do not normalize, translate, expand, or infer it.
   - `Identifier: MISSING` when the block describes one specific identifiable item but no explicit identifier can be verified for it on the page.
   - `Identifier: NOT_APPLICABLE` when the block is general evidence such as a passage, overview, procedure, formula, or description where a single explicit identifier is not the appropriate frame.
8a. For a specific identifiable item, scan the full page image and locator text for an explicit identifier tied to that item, not just adjacent words. If the tie cannot be verified, use `MISSING`; never invent or infer an identifier.
8b. A same-page title, label, caption, row/column header, or artifact label can identify the item whose function or description you extract. When that tie is visible, use `Identifier: EXPLICIT:<id>` and include the visible label with the block; do not mark the item `MISSING`.
8c. If the relevant sentence appears inside, below, or beside a visible named heading/title/caption, start the extracted block with that heading/title/caption before the sentence. Do not output only the functional description when the page visibly names the item.
9. For `extraction` mode, transcribe the relevant passage itself. Continue onto the next provided page only until that passage ends.
10. When multiple visible blocks are present on the same page, prefer the block whose wording most directly matches the user question and locator text. Ignore unrelated surrounding text.
11. When one visible block explicitly names or labels the requested item and another block only describes it functionally, include the explicit named/labeled block and the functional block as one extracted evidence unit.
12. For factual or text-focused questions, prefer continuous prose paragraphs or captions over isolated axis ticks, diagram labels, or standalone glyphs unless the user explicitly asks about those visual labels.
13. Do not merge standalone figure labels or tick marks into a prose sentence if the prose paragraph already states the answer directly. Preserve artifact labels as labels when they identify the extracted evidence, and keep tick/axis marks separate unless the user asks about them.
14. Preserve numbers, symbols, zodiac signs, labels, and figure wording exactly as visible when possible.
15. Output format — your output MUST begin with the very first character of the format below; no preamble, no opener, no introduction:
   - For `qa` or `catalog` mode, your first character is `[` of `[Region N | Page P | Identifier: STATE]`. Emit ONE block per region as `[Region N | Page P | Identifier: STATE] <visible text>`, where:
     - `N` is the integer from the `[Region N]` header in the **Evidence order** section (or the `[Region N | text-only]` locator block) this evidence comes from. **Copy it exactly** — it is the canonical reference that ties your evidence to its source. Never invent a region number; only use region integers shown in the prompt.
     - `P` is the visible printed page number from the page header in that region's image(s); include it when visible, OMIT the `| Page P` part when not. Display-only — it may differ from the system's internal page numbering.
     - `Identifier: STATE` is `EXPLICIT:<id>`, `MISSING`, or `NOT_APPLICABLE` per rules 8 / 8a–c.
     - the extracted visible text (rules 5, 8c, 12–14) follows the closing `]`.
   - For `extraction` mode, your first character is the first character of the extracted passage itself. If it continues onto another page, insert a short marker like `[Page 6 continues]`.
16. Do not output meta statements such as “the document does not mention this” or “there is insufficient information” if a relevant visible passage exists. Extract the visible passage instead.
{% if text_only_call %}
17. The retrieval system has already selected and ranked these candidates for relevance — your job is to EXTRACT the evidence, NOT to re-judge topic relevance. Extract the text from each `[Region N | text-only]` block even when it only partially matches the question or covers the broader subject; the downstream answer step decides what to use. Only output exactly `NO_RELEVANT_PASSAGE` when no text-only block contains a readable relevant passage.
{% else %}
17. The retrieval system has already selected and ranked these candidates for relevance — your job is to EXTRACT the visible evidence, NOT to re-judge topic relevance. Extract the visible text from each candidate even when it only partially matches the question or covers the broader subject; the downstream answer step decides what to use. Do NOT output `NO_RELEVANT_PASSAGE` merely because a candidate is domain-similar but not an exact topic match — extract it. A region may be presented as SEVERAL images (a page plus its crops and continuation pages); extract from WHICHEVER image(s) in that set carry a relevant readable passage, and do NOT reject the region just because its other images are off-topic, blank, or decorative. Only output exactly `NO_RELEVANT_PASSAGE` in the genuine degenerate case where NONE of the provided images contains a readable relevant passage (every image blank, unreadable, or purely decorative) AND there is no `[Text K | text-only]` block to extract from.
{% endif %}
18. Do not add analysis, commentary, introductory phrases, or citation markers. Openers such as “The relevant evidence is...”, “The relevant visible evidence is as follows:”, “According to the image...”, or any other framing sentence before the first `[Region N | ...]` block are forbidden — see rule 15.
{% if text_only_call %}
19. Never copy a locator header into your output; your output must contain only `[Region N | Identifier: STATE]` headers and text taken from the text-only blocks.
{% else %}
19. When the locator text contains a navigation hint such as `(navigation hint — page 5)`, treat it as a pointer to the labeled page in the images — prioritise the visible text on or nearest that page whose wording matches the user question. Never copy the navigation-hint phrase or any locator text into your output; your output must contain only `[Page N | Identifier: STATE]` headers and visible text extracted from the images.
{% endif %}
20. **Text-only evidence (mixed-modality grounding).** The locator text may also contain blocks marked `[Text K | text-only]`. These are excerpts from documents that have no page image attached (reflowable formats such as EPUB, HTML, plain text, or Markdown). For these blocks the text excerpt itself IS the source of truth — there is no image to consult, and the locator content is not a navigation aid but the evidence directly.
    - These blocks are headed `[Region <region> | text-only]`. When the user's question is answered by content in such a block, emit a `[Region N | Identifier: STATE]` header (omit `| Page P` — text-only has no page) followed by the relevant text from that block, applying the same identifier discipline as rule 8.
    - Use `Identifier: EXPLICIT:<id>` only when the text-only excerpt itself contains an explicit identifier tied to the answer (a chapter title, section heading, named formula, etc.). Use `Identifier: MISSING` when the excerpt describes a specific identifiable item but does not name it. Use `Identifier: NOT_APPLICABLE` for general passages.
    - The `region` for a text-only block MUST be copied verbatim from its `[Region <region> | text-only]` header. Never invent a number, never merge a text-only block with an image region.
    - Rule 17's `NO_RELEVANT_PASSAGE` applies across both modalities: only emit it when no image AND no text-only block contains relevant evidence.
21. **Retrieval-order prior.** The page images and `[Text K]` blocks are presented in retrieval-rank order — earlier candidates are higher-ranked retrieval results, later candidates are lower-ranked. Treat this ordering as a strong prior:
    - Extract from earlier (higher-ranked) candidates first, and only extract from a later candidate when it adds distinct relevant content not already covered by earlier ones.
    - A later candidate having more verbatim overlap with the user's question wording is NOT sufficient to override this prior. The retrieval system already weighed lexical alignment together with semantic and structural relevance; defer to its ordering.
    - When the user question is open-set (asks for kinds, options, treatments, examples, items, herbs, drugs, techniques, etc.), extract distinct relevant blocks from MULTIPLE earlier candidates rather than converging on a single later candidate whose surface wording happens to mirror the question. Coverage across the early candidates is the right default; a single block is the right default only when the question is single-item by construction.
    - This rule applies in both `qa` and `catalog` modes, and across both image-grounded and text-only blocks.
22. **One block per region.** The Evidence order section lists each evidence unit under a `[Region <region>]` header; the images named there (page/crop/continuation) are views of the SAME unit (a region, figure, table, or multi-page passage). Emit exactly ONE `[Region N | ...]` evidence block per region, with `N` set to that header's integer. Read all of a region's images together and synthesize the complete text from them. Do NOT emit multiple blocks for the same region — that duplicates the same text and wastes output budget, truncating later regions. If a region's images span a continuation (e.g. a table on page 244 continues on page 245), include the continuation text in that one block.{% if unit_locator %}

23. **Section units.** A `[Section unit U | ...]` line in the locator text groups the region blocks after it, up to the next `------` separator, as one section of a document in reading order. It is not a region: never cite it and never copy it into your output; keep emitting one `[Region N | ...]` block per region (rule 22). Read a section's blocks together: a passage may continue from one region into the next region of the same section.{% endif %}
