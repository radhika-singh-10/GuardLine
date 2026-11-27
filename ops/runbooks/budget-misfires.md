# Runbook: budget reservations appear incorrect

1. Preserve the SQLite database before changing budgets.
2. Check `configs/budgets.yaml`, run IDs, and settled usage events; reservations are conservative until a model response settles them.
3. Check SQLite health, WAL size, free disk, and whether a process was stopped during generation.
4. Do not manually edit live reservation rows. Restore from a known-good backup or create a reviewed migration.
5. Reproduce the issue with a small local request and confirm `/metrics` status counters plus the event ledger.
