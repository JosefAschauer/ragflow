# Retained upstream sources cited by `vg_late_write_design.md`

Flattened copies (path separators replaced by `_`) of the files the design cites, fetched 2026-11-06 from
`raw.githubusercontent.com` at the tags below. They are evidence, not code of this repository.

- Qdrant: tag `v1.19.0` (annotated tag object `af875b4bfd98103f7c0ee34fe4f25c5099893ca9`, commit
  `74f3e85b9473c62560006c043e13737ce6b48412`), `https://github.com/qdrant/qdrant/blob/74f3e85b9473c62560006c043e13737ce6b48412/<path>`:
  `src/actix/mod.rs`, `src/actix/api/update_api.rs`, `src/common/update.rs`, `lib/collection/src/collection/point_ops.rs`,
  `lib/collection/src/operations/config_diff.rs`, `lib/collection/src/operations/shared_storage_config.rs`,
  `lib/collection/src/shards/local_shard/{mod,shard_ops,resolve_submit}.rs`, `lib/collection/src/shards/replica_set/update.rs`,
  `lib/collection/src/shards/shard_trait.rs`, `lib/collection/src/update_workers/update_worker.rs`,
  `lib/shard/src/resolve.rs`, `lib/shard/src/update/{mod,helpers}.rs`; `Cargo.lock.actix-http.excerpt` holds the
  `actix-http`/`actix-web` entries of Qdrant's `Cargo.lock` at that commit.
- actix-http 3.13.1: tag `http-v3.13.1` of `actix/actix-web`, commit `a945e09da884351ebaec2c3d521008e0046c5f3c`:
  `actix-http/src/config.rs`, `actix-http/src/h1/dispatcher.rs`.

The lab `qdrant-go` container runs `qdrant/qdrant@sha256:057ee3a8…` (`docker/compose.go-lab.yml:6`), whose image label
`org.opencontainers.image.version` is `v1.19.0`.
