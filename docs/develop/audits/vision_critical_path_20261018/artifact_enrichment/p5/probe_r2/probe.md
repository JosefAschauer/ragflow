# P5 run 2 admission probe (2026-11-06, plan `../p5_run2_plan.md` A0, r1 F3)

- Dataset `33695765ae80412e8a8525d9454fee83` (`vgflag01-p5probe-…`) in TCM's tenant `18ae692a25c011f0b40b0242ac140007`, so that VLM `2c389cc2…` resolves. Its profile
  is TCM's with `chunk_token_num` 0, the VLM `2c389cc2…`, `children_delimiter` "" and `visual_graph_enabled`
  true. It equals the intended P5 profile except for GraphRAG/RAPTOR timeout defaults that the create path filled in.
- The create path also flattened `parent_child` to `children_delimiter "\n"` (RC-119 at create time). It was
  corrected by a PUT without `parent_child`.
- Documents, copies from the TCM MinIO prefix (sizes equal to the sources):
  - `24577fc9722e4728bca1f204799669ca`: copy of `1d68adfb…`. Its name was set by SQL to the WebDAV name, because upload keeps the basename only;
  - `288d48b7a4ba4b168ea9f0eb10b98db9`: the Yang PDF, 2.4 MB;
  - `d1074b88539249db8c4e1df6f729acda`: the Seem EPUB.
- 17:36:40, batch 1 (`24577fc9722e4728bca1f204799669ca` alone, `run:1, delete:true`): **admitted**, code 0. 17:36:54, batch 2 (PDF + EPUB):
  **admitted**, code 0. Run 1's refusals (`visual_graph`, `source_name`) are gone at admission.
- **17:37:13, `24577fc9722e4728bca1f204799669ca` FAILED after 31 s:** `fork profile: range 0-12: canonical: canonical transport: invalid
  request` (`ingestor_probe_lines.txt`).
  - The cause is Go's `visioncanonical.ValidateRequest` (`internal/visioncanonical/validate.go:113-114`), which
    still refuses `/` in `source.name`.
  - U12 (`7410ac2ec`, `9315e22de`) changed only the sidecar's `check_source_name` and a Go test sample.
  - In P5, batch 1 would have purged `1d68adfb…` and then failed it.
- 17:37 the PDF and EPUB parses were cancelled (STOPPED). Their vision encodes would have mixed into the TCM build's
  Jina window, and their index calls take TCM's tenant lock.
