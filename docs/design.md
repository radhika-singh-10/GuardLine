# Wardline implementation status

Wardline follows the design's one-way dependency rule: framework-independent values and ports live in `core`; use-case behavior lives in `gateway`, `guard`, and `security`; external HTTP and SQLite code lives in `adapters`; FastAPI wiring lives in `api`.

## Implemented foundation

- OpenAI-compatible chat completions route, health and model discovery.
- Local API-key authentication, run and role headers, supported-role allowlist.
- Role routing, guard size routing, per-role output caps, and model-tokenizer calls through llama.cpp `/tokenize`.
- SQLite token reservations using transactions, per-request/run/day limits, settlement, and append-only JSON event records.
- Input normalization, length cap, common injection phrase flags, obvious PII/secret redaction, model guard labels, final-output screening, and fail-closed guard errors.
- YAML configuration and composition root.

## Deliberately staged follow-up

The design's Phase 0 hardware measurements determine the E2B/E4B threshold, pool threads, quantization and latency gates; those values cannot be truthfully supplied without model artifacts and the target Mac. The orchestrator, tool agents and their evals, RAG wrapper, asynchronous guard opinions, scorecards, judge and review workflow remain the next roadmap slices. The gateway API is the extension point for those features.


## Updated production design

The revised design brief is stored at `docs/reference/Wardline_Design_Doc.docx`; the previous revision is archived. This implementation adds the initial production controls: startup API-key requirement, a salted in-memory credential digest, message and body limits, a hashed model/adapter manifest checked at startup, `/healthz`, `/readyz`, basic `/metrics`, SQLite WAL and busy timeout, per-pool circuit breakers and bounded generation queues, E2B-to-E4B fallback, idempotency response persistence, launchd templates, a backup script, CI lint/security workflow, and threat/runbook documents.

The new production gate is not claimed as passed. LuminusRAG and orchestration paths are absent; telemetry export, alert delivery, a persistent single-writer queue, run-state recovery, migrations, release SBOM/signing, soak/fault drills, and target Mac measurements remain follow-up work.
