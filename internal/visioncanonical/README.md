# Canonical boundary validation

The request/result envelopes carry the required trusted tenant, KB, document
and generation scope. The task additionally requires top-level `tenant_id`,
`kb_id`, `doc_id` and source `name`. Each chunk requires top-level `id`, `doc_id`
and `kb_id`, plus a string `content_with_weight` (empty strings are valid).
Top-level `tenant_id` and `generation`, when present, must match.
These checks do not traverse open dictionaries. Nested metadata schemas,
`parser_config`, source blocks and arbitrary properties may contain these names
without making an ownership claim. Their original JSON is retained.

Known image references are the chunk's top-level `img_id` and `display_img_id`.
Absent, null and empty values represent no reference. Every other value must be
a string equal to `bucket + "-" + key` for a returned object or a coordinator
authorized read snapshot. Bucket and key are validated and authorized separately;
neither is recovered by splitting the image string. Hyphens in either component
are valid. Distinct authorized identities with the same concatenated name reject
the entire result as ambiguous, including collisions between objects and snapshots.
Nested properties named `img_id` or `display_img_id` are open data, not references.

This validates the transport boundary without normalizing or rewriting full fork
chunks. It does not authorize arbitrary nested references for downstream use.
