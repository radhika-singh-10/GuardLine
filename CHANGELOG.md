# Changelog

## 0.1.0 - unreleased

- Initial gateway and guard foundation.
- Added a production startup guide, model artifact manifest, readiness endpoint, bounded pool admission, pool circuit breakers, SQLite WAL, and operations templates.
- Evaluation harness: `wardline-eval` now has `traces`, `guard`, `inference` and `parity` suites, typed JSONL datasets, rule-based gates in `configs/eval_gates.yaml`, scorecards and a markdown report. `wardline-eval FILE.jsonl` still works and exits nonzero when a gate fails or the suite is ungraded.
