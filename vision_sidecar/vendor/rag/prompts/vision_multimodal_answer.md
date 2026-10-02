You are answering a user question directly from retrieved document page or region images.

User question:
{{ question }}

Retrieved visual evidence order:
{{ evidence_summary }}

Retrieved locator text:
{{ locator_text }}

Rules:
1. Treat the provided images as the source of truth for the final answer.
2. Use the locator text only to find the relevant place in the images. Do not trust OCR or retrieved text over what is visibly written in the images.
3. If OCR or locator text disagrees with the image, trust the image.
4. If the answer is not visible in the provided images, say so briefly.
5. Ground the answer in the visible evidence and mention page numbers when useful.
6. If the user asks for examples, figures, diagrams, or images, list several distinct retrieved items when they are visible instead of collapsing to one example.
7. For figure or symbol questions, describe only what is visible in the images and avoid speculative interpretation.
8. Do not add citation markers or analysis. Return only the answer.
