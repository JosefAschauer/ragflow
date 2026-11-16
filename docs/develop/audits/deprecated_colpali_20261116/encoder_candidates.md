# Replacement candidates for jina-embeddings-v4 (web research, 2026-11-16)

Question (operator, 2026-11-16): is there a modern model with jina-embeddings-v4's capabilities and better scores?
Requirements, one model for all of them:
- single-vector text embeddings;
- multi-vector (MaxSim) page-image embeddings;
- multilingual, covering ru/de/zh;
- open weights;
- fits on the shared 24 GB GPU;
- a supported runtime (not colpali-engine).

Primary sources only. AR = author-reported. VRAM = parameters × 2 bytes (bf16 weights) only. Research agent's report,
not re-verified by the coordinator.

## Verdict

- **None qualifies.** No verified open-weight model meets every requirement and beats v4 on both visual-document and
  text retrieval.
- **The one other dual-output model trails v4 everywhere:** NeoMME-800M-Retriever (Apache-2.0, 2026-08-31) has one
  backbone with jointly trained dense and late heads.
  - ViDoRe V1 late: 87.4 against 90.17.
  - ViDoRe V3: 55.6 against 57.52.
  - Dense head: BEIR 36.9.
  - No ru/de/zh evidence.
- **Licence of the baseline itself:** the jina-embeddings-v4 card states the **Qwen Research License**, first published
  as CC-BY-NC by mistake. That licence restricts commercial use, so v4 passes the open-weights requirement only for
  internal or research use. Operator to note.
- **Any switch re-encodes both indexes,** text and page images, since no candidate shares v4's vector space.

## Near-misses

- **Qwen3-VL-Embedding-8B** (Apache-2.0):
  - text: MMTEB Retrieval 69.4 AR, against v4's 66.49 (the task subsets may differ);
  - pages: its single vector is about even with v4's multi-vector on ViDoRe V3 (59.0 AR / 57.78 on the leaderboard,
    against 57.52);
  - no native multi-vector output, and about 17 GB on the shared card.
- **SMART** (research, 2026-05/10): training-free late interaction over Qwen3-VL-Embedding hidden states, one forward
  pass. On MMEB VisDoc it scores 82.88 against v4 multi-vector 80.91 (third-party measurement). Research code; the
  licence is not stated.
- **Split encoders** (breaks "one model", doubles GPU residency):

  | Model | Licence | ViDoRe V3 | Runtime | VRAM |
  |---|---|---|---|---|
  | pplx-embed-v2-late-9b | MIT | 65.2 AR | Sentence Transformers ≥ 6 `MultiVectorEncoder`, no custom code | ~16 GB |
  | pplx-embed-v2-late-0.6b | MIT | — | same | ~1.2 GB |
  | Ops-Colqwen3-4B | Apache-2.0 | 61.27 | transformers ≥ 4.57 | ~9 GB |
  | tomoro-colqwen3-embed-8b | Apache-2.0 | 61.59 | trust_remote_code | ~18 GB |
  | athrael-soju/colqwen3.5-4.5B-v3 (the chosen vision option) | — | 61.46 | MultiVectorEncoder | ~9 GB |

  Each would pair with a dense text model such as Qwen3-VL-Embedding-2B (Apache-2.0, MMTEB Retrieval 67.1 AR, ~4.4 GB).
- **Excluded:**
  - jina-embeddings-v5-omni (single-vector only, CC-BY-NC-4.0);
  - Nemotron ColEmbed V2 and webAI ColVec (non-commercial licences);
  - Vultron (no zh/ru);
  - Cohere and Voyage (API only).

## Sources (selection)

jina-v4 card https://huggingface.co/jinaai/jina-embeddings-v4 · paper https://arxiv.org/html/2506.18902v3 ·
NeoMME https://huggingface.co/Hcompany/NeoMME-800M-Retriever, https://arxiv.org/html/2609.01657 ·
Qwen3-VL-Embedding https://huggingface.co/Qwen/Qwen3-VL-Embedding-8B, https://arxiv.org/html/2601.04720 ·
SMART https://arxiv.org/html/2605.24938 · Nemotron V2 tables https://arxiv.org/html/2602.03992v1 ·
pplx https://huggingface.co/perplexity-ai/pplx-embed-v2-late-9b · Ops https://huggingface.co/OpenSearch-AI/Ops-Colqwen3-4B ·
ST multi-vector models https://sbert.net/docs/multi_vector_encoder/pretrained_models.html ·
jina v5 https://jina.ai/models/jina-embeddings-v5-omni-small/
