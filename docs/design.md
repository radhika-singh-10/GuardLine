# Wardline implementation status

Wardline follows the design's one-way dependency rule: framework-independent values and ports live in `core`; use-case behavior lives in `gateway`, `guard`, and `security`; external HTTP and SQLite code lives in `adapters`; FastAPI wiring lives in `api`.

## Implemented foundation

- OpenAI-compatible chat completions route, health and model discovery.
- Local API-key authentication, run and role headers, supported-role allowlist.
- Role routing, guard size routing, per-role output caps, and model-tokenizer calls through llama.cpp `/tokenize`.
- SQLite token reservations using transactions, per-request/run/day limits, settlement, and append-only JSON event records.
- Input normalization, length cap, common injection phrase flags, obvious PII/secret redaction, model guard labels, final-output screening, and fail-closed guard errors.
- YAML configuration and composition root.

## Implemented agent workflow

- The orchestrator uses schema constrained plan steps, supports tool, clarification, and final answer actions, blocks repeated calls, retries failed tools once, and enforces a configured step cap.
- Coder, requirements analyst, and writer are single turn structured agents. They return draft content only; generated code and messages are not executed or sent.
- Search delegates to a separately deployed LuminusRAG endpoint and returns citations, confidence, and refusal state. Missing or low confidence evidence yields a clarification request.
- Tool results pass the gateway guard before they return to the orchestrator. Model requests use the shared budgets, role router, guard, and event store.
- `wardline-eval` scores JSONL traces deterministically. `JudgeRunner` provides optional structured rubric scoring through the judge pool.

Phase 0 hardware measurements still determine the E2B/E4B threshold, pool threads, quantization, and latency gates; those values require model artifacts and the target Mac. Async guard opinions, review queue, telemetry export, alert delivery, and production release gates remain follow-up work.


## Updated production design

The revised design brief is stored at `docs/reference/Wardline_Design_Doc.docx`; the previous revision is archived. This implementation adds the initial production controls: startup API-key requirement, a salted in-memory credential digest, message and body limits, a hashed model/adapter manifest checked at startup, `/healthz`, `/readyz`, basic `/metrics`, SQLite WAL and busy timeout, per-pool circuit breakers and bounded generation queues, E2B-to-E4B fallback, idempotency response persistence, launchd templates, a backup script, CI lint/security workflow, and threat/runbook documents.

The new production gate is not claimed as passed. LuminusRAG service deployment and contract compatibility must be verified in the target environment. Telemetry export, alert delivery, a persistent single-writer queue, run-state recovery, migrations, release SBOM/signing, soak/fault drills, and target Mac measurements remain follow-up work.
