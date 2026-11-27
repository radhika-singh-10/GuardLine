# Runbook: restore SQLite from backup

1. Stop the gateway so it cannot write during restore.
2. Preserve the damaged database and WAL files for diagnosis.
3. Copy the selected dated backup to the configured `WARDLINE_DB` path.
4. Run `sqlite3 "$WARDLINE_DB" 'PRAGMA quick_check;'` and require `ok`.
5. Start Wardline and verify `/readyz`, then inspect recent run events before resuming traffic.
