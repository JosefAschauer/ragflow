// Package labdata copies three production datasets into the lab as a one-time
// test-data import (docs/develop/audits/go_query_seam_20261008/
// lab_test_data_import_plan_v2.md and its v2.1 amendments).
//
// The export reads production through exactly three clients, each behind a
// guard that admits only reads and a request ledger written to the export
// directory: MySQL over one TCP connection whose session is READ ONLY and
// whose statements are rendered from the export's statement templates and
// admitted by SelectGuard only when they match one template's shape exactly
// (statements.go); Qdrant with GET /collections/<c>,
// POST .../points/scroll and POST .../points/count; MinIO with GET and HEAD
// object requests. The run fails when a ledger holds anything else.
//
// The import identifies the lab positively (LabTargets): every endpoint is a
// container IP resolved by the main session with docker inspect, the dialers
// refuse any other peer, MySQL must answer the lab database and hostname, and
// loopback, host-interface and production addresses are refused. Every write
// is journaled for resume and rollback. The manual runners (manual build tag)
// run through build.sh in the pinned builder image.
//
// DeleteTextVectors is the one later migration of the imported data (PB-3
// remedy B): it removes the text similarity vectors of the selected chunk rows
// without evidence text, re-reading and digest-checking every batch first.
package labdata
