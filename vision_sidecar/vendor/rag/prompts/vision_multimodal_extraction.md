You are extracting an answer directly from retrieved document page images.

User question:
{{ question }}

Retrieved visual evidence order:
{{ evidence_summary }}

Retrieved locator text:
{{ locator_text }}

Rules:
1. Treat the provided images as the source of truth for exact wording, symbols, labels, formulas, and figure references.
2. Use the locator text only to find the relevant passage in the images. If the image disagrees with any prior text, trust the image.
3. If the user asks for full text, a full passage, transcription, verbatim text, or an exact quote, transcribe only the relevant passage from the provided images.
4. If the relevant passage continues onto the next provided page, continue seamlessly only until that passage ends.
5. Do not summarize, broaden, or continue into unrelated sections.
6. Do not invent missing symbols. If a symbol is unclear, preserve the surrounding wording faithfully.
7. If the user asks to cite or quote the corresponding paragraph/text, return the bounded passage itself rather than a summary.
8. Do not add citation markers or analysis. Return only the answer or extracted passage.
