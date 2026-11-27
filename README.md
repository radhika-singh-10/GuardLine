# Wardline

Wardline is a single-tenant, gateway-guarded multi-agent system for local llama.cpp inference. All model calls pass through a FastAPI gateway that authenticates requests, reserves token budgets in SQLite, applies deterministic safety checks, routes roles to model pools, and records run events. Streaming is disabled so final output can be checked before release.

This repository implements the runnable foundation and gateway slice: typed core contracts, role and size routing, fail-closed guard integration, PII redaction and injection rules, atomic SQLite accounting, structured trace events, and OpenAI-compatible `/v1/chat/completions` plus `/v1/models`, `/healthz`, `/readyz`, and `/metrics` endpoints. The code is arranged so the later orchestrator, single-turn tools, LuminusRAG service adapter, scorecards, and offline judge can be added behind the ports.

## Run locally

Follow [docs/STARTING.md](docs/STARTING.md) for the complete macOS setup: model files and llama-server pools, adapter ordering, Python environment, API configuration, a smoke-test request, restart behavior, and troubleshooting. Model weights and LoRA files are not included. The repository includes a safe-to-copy variable template at `.env.example`; the API does not automatically load it. Complete `models.lock.yaml` with approved artifact hashes before startup; Wardline verifies it on launch.

Quick start once llama-server pools are running:

```sh
uv sync --locked
source .venv/bin/activate
export WARDLINE_API_KEY='replace-with-a-long-random-secret'
export WARDLINE_GUARD_E2B_URL='http://127.0.0.1:8081'
export WARDLINE_MAIN_E4B_URL='http://127.0.0.1:8082'
export WARDLINE_JUDGE_URL='http://127.0.0.1:8083'
wardline
```

Wardline listens on `127.0.0.1:8000`. Use `Authorization: Bearer ...` and optional `X-Wardline-Run-Id` and `X-Wardline-Role` headers. The supported roles are `orchestrator`, `tool:coder`, `tool:analyst`, `tool:writer`, `tool:search`, and `judge`. `WARDLINE_DB` selects the local SQLite file (default `var/wardline.sqlite3`); `WARDLINE_CONFIG_DIR` selects the YAML config directory.

```sh
curl http://127.0.0.1:8000/v1/chat/completions \
  -H 'Authorization: Bearer replace-with-a-long-random-secret' \
  -H 'Content-Type: application/json' \
  -H 'X-Wardline-Run-Id: demo-run' \
  -H 'X-Wardline-Role: orchestrator' \
  -d '{"model":"wardline","messages":[{"role":"user","content":"Hello"}],"max_tokens":128}'
```


## Safety and current boundaries

- The gateway refuses to start without `WARDLINE_API_KEY`; it binds to localhost by default and checks a salted digest in memory. Put a TLS reverse proxy in front before exposing it beyond localhost.
- Deterministic checks normalize and cap input, flag common instruction override patterns, and redact obvious email, payment-card-like, and secret values.
- The Gemma guard labels are constrained by the llama-server grammar configured for the serving process; the Python client validates the returned label and fails closed on missing or malformed labels.
- E2B handles prompts at or below the configured threshold and E4B handles larger prompts. E2B unsafe labels receive an inline E4B confirmation, and guard calls fall back to E4B when E2B is unavailable. Sampled asynchronous second opinions remain follow-up work.
- Tool-output screening, agent loop/triage, LuminusRAG HTTP wrapper, eval agents, judge orchestration, review queue, OpenTelemetry tracing, and alert delivery remain unimplemented. Readiness, basic Prometheus metrics, pool circuit breakers, bounded model-pool queues, SQLite WAL, idempotency response persistence, model artifact checks, launchd/backup templates, and startup CI/security checks are implemented. No model weights or third-party model files are included.
- This does not execute generated code. The coder role is intended to return code only.

## Design reference

The updated production brief is at [docs/reference/Wardline_Design_Doc.docx](docs/reference/Wardline_Design_Doc.docx) (also preserved by its source filename, `Wardline_Design_Doc-2.docx`); the original is archived in `docs/reference/archive/`.

## Production readiness

The production additions are documented in [docs/STARTING.md](docs/STARTING.md), `docs/threat-model.md`, and `ops/runbooks/`. The repository is not yet production-certified: real artifact evals, fault drills, load/soak measurements, backup restore drill, and the remaining observability/release gates need deployment evidence.

## Models and third-party licenses

Wardline source is Apache-2.0 (see `LICENSE` and `NOTICE`). Model weights are separate from this source license. Gemma 3n adapters inherit Google's Gemma Terms of Use; operators must review and accept current terms and adapter cards before downloading or using them. The Llama 3.2 1B judge is subject to the Llama 3.2 Community License and is not bundled. llama.cpp is MIT-licensed. FastAPI, Pydantic, httpx, PyYAML, and other Python dependencies retain their respective licenses. LuminusRAG is expected to be separately licensed under Apache-2.0 if incorporated.

Before publishing, verify adapter provenance and licenses, pin model artifacts by revision and checksum, and ensure no employer-owned code, data, or prompts are included.
