# Reasoning and caching

Wardline treats model reasoning as internal structured data. Native model “thinking” is not
enabled; Gemma 3n is invoked as a non-thinking model. The gateway still applies its normal
token reservations to completion usage. The final response safety check applies to the answer
that may reach the user, while private rationale is recorded only where the role policy says it
is needed.

## Role policy

`configs/reasoning.yaml` is loaded and validated during startup. Current role contracts are:

| Role | Contract |
| --- | --- |
| E2B and E4B guards | No rationale; maximum eight output tokens and one safety label. |
| Orchestrator | JSON `reason` field first, at most 500 characters; event text is length limited and PII/secret patterns are redacted. It is not returned as the user answer. |
| Coder | JSON `approach` before `code`, limited to 300 tokenizer-counted tokens. The approach is omitted from the tool result sent back to the orchestrator. |
| Analyst | Explicit `assumptions` list in the structured result. |
| Writer and search | No separate rationale field. |
| Judge | Rationale field precedes scores and is limited to 200 tokenizer-counted tokens. `JudgeRunner` rejects an over-limit rationale. |

The JSON response schemas preserve field order. These fields are not user-facing explanations by
default. The analyst's assumptions are an explicit deliverable, rather than hidden chain of
thought.

## Cache behavior

`configs/cache.yaml` controls capacity, TTLs, the global enable switch, and llama.cpp prompt
caching. All application caches are bounded in-memory LRU caches; they do not persist source
text to disk. Cache keys are SHA-256 digests over canonical inputs and include the user namespace.
Cache hit, miss, and eviction totals are available as `wardline_cache_*_total` metrics at
`/metrics`; token counts saved are exposed as `wardline_tokens_saved_total`.

| Cache | Key inputs | Stored values and exclusions |
| --- | --- | --- |
| Guard verdict | User, normalized text digest, selected adapter/model, strict mode, guard rules and model-manifest version | Only definitive safe/unsafe verdicts; unknowns and failures are never stored. |
| Token count | User, model, model-manifest version, text digest | Integer token count only. |
| LuminusRAG result | User, normalized rewritten query, filters, `top_k`, mode, corpus version and model-manifest version | Successful cited result only; refusals, low-confidence results, errors, and web fallback are excluded. |
| Judge | User, rubric version, judge revision, trace digest | Offline-eval score result only; requires `RunContext.metadata["offline_eval"] = true`. |

The cache TTLs are configurable in `configs/cache.yaml`. Guard cache identity includes a digest of
the guard configuration and models lock file. Search includes `WARDLINE_RAG_CORPUS_VERSION`
(default `1`) and the models lock digest; bump the corpus version when its contents change. Token
counts and judge scores are also namespaced by manifest/rubric/model revision. Restarting the
gateway clears application caches. Idempotency remains backed by the existing SQLite store and is
separate from these TTL caches.

The LLM client sends `cache_prompt: true` for adapter-free gateway calls when enabled. LoRA calls
are excluded by default because some llama.cpp builds have reused KV state across different
per-request LoRA settings. `llama_prompt_cache_with_lora` is an explicit opt-in for a pinned and
verified llama.cpp build whose per-adapter cache behavior passed a regression check; see the
upstream [LoRA prompt cache issue](https://github.com/ggml-org/llama.cpp/issues/30366). Keep stable
system instructions at the start of prompts so llama.cpp can reuse their prefix; the llama server
owns the actual KV/prefix cache. `ops/run-llama-pool.sh` reads `llama_cache_ram_mb` from
`configs/cache.yaml` and passes `--cache-ram`; `WARDLINE_LLAMA_CACHE_RAM_MB` overrides it. Restart
the model server after changing cache settings or replacing model/adapter files.

Live guard and inference evaluations disable application caching and send `cache_prompt: false`.
That keeps measured latency independent of cache hits; evaluate cache-on throughput separately
with representative serving traffic. Model-call events report llama.cpp's per-call
`timings.cache_n` as `cache_n`, plus cumulative Wardline token-cache hits and `tokens_saved` as
separate fields.
