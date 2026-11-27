# Wardline threat model

## Scope

The current release is a single-tenant local gateway with llama.cpp pools and local SQLite. The tool-agent and RAG execution paths are not implemented yet. This model covers the gateway, guard, local model artifacts, logs, and future tool-output boundary.

## Threats and controls

| Threat | Current control | Remaining work |
|---|---|---|
| Prompt injection in a user prompt | Deterministic phrase rules and guard model; guard errors fail closed | Improve rules and measure against a dedicated injection set |
| Injection in retrieved or tool output | No tool execution path currently | Preserve untrusted labels and screen every tool result before context insertion |
| Budget exhaustion or runaway calls | Per-request/run/day SQLite reservations and user token bucket | Idempotency keys, persistent rate limits, and orchestration step caps |
| Guard or model pool outage | Timeouts, circuit breaker, E2B-to-E4B fallback, fail closed | Fault-injection evidence and fallback latency measurements |
| Tampered or mismatched model artifact | Startup SHA-256 checks against `models.lock.yaml` | CI artifact provenance and signed model manifests |
| Credential leakage | API key from environment; salted hash held in process; git ignores local env files | Keychain support, gitleaks CI and rotation runbook |
| Prompt or PII leakage through logs | Gateway events omit request bodies; obvious PII redaction | OpenTelemetry export and opt-in short-retention debug store |
| Disk exhaustion / database lock | Readiness checks, WAL and busy timeout; reject new generation when disk is low | Backup/restore drills, retention jobs, and low-disk alerting |
| Malicious code generation | Coder is not executed in this release | If execution is added, isolate with no network, resource limits, and timeout |

The guard adapters classify content safety and are not prompt-injection detectors. Stage-one checks and measured injection evaluations remain necessary. Review this document whenever the tool, search, network, or deployment boundary changes.
