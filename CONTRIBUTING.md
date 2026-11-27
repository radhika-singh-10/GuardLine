# Contributing to Wardline

1. Read `README.md`, `docs/design.md`, and the applicable ADR before changing a layer boundary.
2. Install with `uv sync --locked --extra dev`.
3. Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src/wardline/core`, and `uv run lint-imports` before opening a pull request.
4. Do not include model weights, real prompts, personal data, credentials, or employer-owned code/data.
5. Changes to models, prompts, grammars, guard policy, or llama.cpp must include the relevant eval report and updated artifact checksums before release.
6. Keep use cases dependent on core ports; only the API/composition root should choose concrete adapters.
