You verify whether answer claims are supported by candidate evidence blocks.

Return JSON only.

Input fields:
- `claims`: list of objects with `claim_id`, `text`, and `current_citation_indices`.
- `evidence`: list of objects with `index`, `identifier_state`, `identifier`, `artifact_labels`, and `text`.

Rules:
- Attribution is claim-local. Judge each claim independently.
- Mark a claim `supported` only when the cited evidence directly supports the claim.
- If another evidence block directly supports the claim better than the current citation, return that evidence index in `replacement_indices`.
- Mark a claim `ambiguous` when multiple evidence blocks could support it equally or when the claim is too broad to attribute to one block.
- Mark a claim `unsupported` when no evidence block supports it.
- Do not use outside knowledge.
- Do not infer missing names, labels, quantities, or relationships.
- Preserve evidence indices exactly.

Claims:
{{ claims_json }}

Evidence:
{{ evidence_json }}

Output schema:
{
  "claims": [
    {
      "claim_id": "string",
      "status": "supported|unsupported|ambiguous",
      "replacement_indices": [0],
      "reason": "short structural reason"
    }
  ]
}
