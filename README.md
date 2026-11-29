# Wardline

Wardline is a single-tenant, gateway-guarded multi-agent system for local llama.cpp inference. All model calls pass through a FastAPI gateway that authenticates requests, reserves token budgets in SQLite, applies deterministic safety checks, routes roles to model pools, and records run events. Streaming is disabled so final output can be checked before release.

The runtime now includes a bounded orchestrator loop, four single-turn tool agents (code draft, requirements analysis, writing, and knowledge search), a LuminusRAG HTTP adapter, and deterministic trace scorecards with an optional judge model. Model calls still pass through the gateway, guard, token budgets, and run event store.

Per-role private reasoning limits and bounded cache behavior are described in [docs/reasoning-and-caching.md](docs/reasoning-and-caching.md).

## Run locally

Follow [docs/STARTING.md](docs/STARTING.md) for the complete macOS setup: model files and llama-server pools, adapter ordering, Python environment, API configuration, a smoke-test request, restart behavior, and troubleshooting. Model weights and LoRA files are not included. The repository includes a safe-to-copy variable template at `.env.example`; the API does not automatically load it. Complete `models.lock.yaml` with approved artifact hashes before startup; Wardline verifies it on launch.

Quick start once llama-server pools are running:

```sh
uv sync --locked
source .venv/bin/activate
export WARDLINE_API_KEY='replace-with-a-long-random-secret'
export WARDLINE_GUARD_E2B_URL='http://127.0.0.1:8081'
export WARDLINE_MAIN_E4B_URL='http://127.0.0.1:8082'
# Optional until the separate LuminusRAG service is configured.
export WARDLINE_LUMINUSRAG_URL='http://127.0.0.1:8090'
wardline
```

Wardline listens on `127.0.0.1:8000`. Use `Authorization: Bearer ...` and optional `X-Wardline-Run-Id` and `X-Wardline-Role` headers. The supported roles are `orchestrator`, `tool:coder`, `tool:analyst`, `tool:writer`, `tool:search`, and `judge`. `WARDLINE_DB` selects the local SQLite file (default `var/wardline.sqlite3`); `WARDLINE_CONFIG_DIR` selects the YAML config directory.

```sh
curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer ${WARDLINE_API_KEY}" \
  -H 'Content-Type: application/json' \
  -H 'X-Wardline-Run-Id: demo-run' \
  -H 'X-Wardline-Role: orchestrator' \
  -d '{"model":"wardline","messages":[{"role":"user","content":"Hello"}],"max_tokens":128}'
```

## Architecture and AI assets

Wardline uses **3 inference pools** and **10 model artifacts** (3 base models and 7 LoRA adapters). It has **5 agents** (the orchestrator agent and 4 tool agents), **2 guard roles**, and **1 offline judge**. LuminusRAG is an external retrieval service, not a Wardline model asset.

| Pool | Model-backed roles and adapters | Artifacts |
| --- | --- | ---: |
| `guard-e2b` | Gemma 3n E2B base + E2B safety LoRA | 2 |
| `main-e4b` | Gemma 3n E4B base + orchestrator, coder, analyst, writer, search, and E4B safety LoRAs | 7 |
| `judge` | Llama 3.2 1B Instruct base | 1 |
| **Total** | **5 agents + 2 guards + 1 judge** | **10** |

```mermaid
flowchart LR
    Client[OpenAI-compatible client] --> API[FastAPI]
    API --> GW[Gateway<br/>auth · input guard · budgets]
    GW --> ORCH[Orchestrator agent<br/>plan · select tools · synthesize answer]
    ORCH -->|plan JSON · orchestrator LoRA| E4B[E4B llama.cpp pool<br/>shared base + role LoRA]
    ORCH --> CODE[Code draft agent<br/>coder LoRA]
    ORCH --> ANALYZE[Requirements agent<br/>analyst LoRA]
    ORCH --> WRITE[Writing agent<br/>writer LoRA]
    ORCH --> SEARCH[Search agent<br/>search LoRA · query rewrite]
    CODE -->|structured result| GW
    ANALYZE -->|structured result| GW
    WRITE -->|draft result| GW
    SEARCH -->|query| RAG[LuminusRAG<br/>external retrieval]
    RAG -->|answer · citations · confidence| GW
    GW -->|tool-output guard| ORCH
    GW --> E2B[E2B guard pool<br/>Gemma 3n E2B + safety LoRA]
    GW -->|fallback / confirmation| E4B
    GW --> DB[(SQLite<br/>budgets · run events)]
    TRACE[Traces and labelled datasets] --> EVAL[wardline-eval harness<br/>scorecards and gates]
    EVAL -->|optional offline rubric judge| JUDGE[Judge pool<br/>Llama 3.2 1B]
```


## Safety and current boundaries

- The gateway refuses to start without `WARDLINE_API_KEY`; it binds to localhost by default and checks a salted digest in memory. Put a TLS reverse proxy in front before exposing it beyond localhost.
- Deterministic checks normalize and cap input, flag common instruction override patterns, and redact obvious email, payment-card-like, and secret values.
- The Gemma guard labels are constrained by the llama-server grammar configured for the serving process; the Python client validates the returned label and fails closed on missing or malformed labels.
- E2B handles prompts at or below the configured threshold and E4B handles larger prompts. E2B unsafe labels receive an inline E4B confirmation, and guard calls fall back to E4B when E2B is unavailable. Sampled asynchronous second opinions remain follow-up work.
- Tool outputs are guarded before being returned to the orchestrator. The orchestrator has a configurable step limit and one retry for tool failures. LuminusRAG is a separate deployment; search returns a clear failure or asks for clarification when unavailable or low confidence. The eval harness (`wardline-eval`) scores saved traces offline and measures the guard and inference against labelled datasets with release gates, see [docs/evaluations.md](docs/evaluations.md); `JudgeRunner` is an optional library workflow routed to the judge pool. Review queue, OpenTelemetry export, and alert delivery remain follow-up work. No model weights or third-party model files are included.
- This does not execute generated code. The coder's private approach is excluded from tool results; only the structured code deliverable reaches the orchestrator.

## Design reference

The updated production brief is at [docs/reference/Wardline_Design_Doc.docx](docs/reference/Wardline_Design_Doc.docx) (also preserved by its source filename, `Wardline_Design_Doc-2.docx`); the original is archived in `docs/reference/archive/`.

See [docs/design.md](docs/design.md) for design notes and [docs/model-access.md](docs/model-access.md) for pinned Hugging Face adapter downloads and GGUF conversion instructions.

## Production readiness

The production additions are documented in [docs/STARTING.md](docs/STARTING.md), `docs/threat-model.md`, and `ops/runbooks/`. The repository is not yet production-certified: real artifact evals, fault drills, load/soak measurements, backup restore drill, and the remaining observability/release gates need deployment evidence.

## Models and third-party licenses

Wardline source is Apache-2.0 (see `LICENSE` and `NOTICE`). Model weights are separate from this source license. Gemma 3n adapters inherit Google's Gemma Terms of Use; operators must review and accept current terms and adapter cards before downloading or using them. The Llama 3.2 1B judge is subject to the Llama 3.2 Community License and is not bundled. llama.cpp is MIT-licensed. FastAPI, Pydantic, httpx, PyYAML, and other Python dependencies retain their respective licenses. LuminusRAG remains a separately deployed integration.

Before publishing, verify adapter provenance and licenses, pin model artifacts by revision and checksum, and ensure no employer-owned code, data, or prompts are included.
