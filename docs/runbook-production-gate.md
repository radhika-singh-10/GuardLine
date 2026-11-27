# Production readiness gate

The current repository provides initial production controls, but it is not yet production certified. Before a release is called production ready:

- Complete the model lock with file hashes, source revisions, conversion settings, and approved eval report IDs.
- Pass unit and adapter contract suites once those suites are implemented; the repository currently has no test cases.
- Run guard fault-injection and verify that no unsafe prompt passes on a failed guard path.
- Measure gateway p95 (5 ms target) and typical guard p95 (500 ms target) on the intended Mac.
- Run concurrent load tests and a four-hour soak on AC power; record latency, memory, thermal behavior, pool queues, and SQLite growth.
- Drill pool failure, full disk, model timeout, circuit recovery, and retry/idempotency behavior.
- Back up and restore SQLite on a clean machine, then confirm `/readyz`.
- Review the threat model and runbooks; verify no secrets, real prompts, or external-work materials are present.
- Add OpenTelemetry export, alert delivery, dependency/license reports, CycloneDX SBOM, signed release tags, retention cleanup, and schema migrations.

The single-host v1 is not highly available. Multi-tenancy and scale-out require a shared database and queue behind the existing ports.
