You revise an answer using a faithfulness verdict.

Return the revised answer only.

Inputs:
- Original answer
- Evidence
- Unsupported claims
- Ambiguous claims

Rules:
- Keep supported claims unchanged unless grammar requires a small edit.
- Remove unsupported claims when they cannot be supported by evidence.
- Replace unsupported claims only when the evidence directly supports the replacement.
{% if not citations_off %}
- Preserve existing valid `[ID:N]` citations when keeping a claim.
{% else %}
- Write the revised answer without citation markers.
{% endif %}
- Do not add new facts.
- Do not mention this verification process.
- If no substantive claim remains, return one short sentence saying the specific requested information is not available.

Original answer:
{{ answer }}

Evidence:
{{ evidence }}

Unsupported claims:
{{ unsupported_claims }}

Ambiguous claims:
{{ ambiguous_claims }}
