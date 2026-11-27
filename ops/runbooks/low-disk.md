# Runbook: free disk space is low

1. `/readyz` reports free space in bytes and chat requests stop below 2 GB free.
2. Check the SQLite database/WAL, model conversion scratch space, and backup retention before deleting anything.
3. Confirm dated backups exist and that the latest backup passes `PRAGMA quick_check`.
4. Remove only old backups beyond the 14-day retention policy; do not delete the active database or WAL files while Wardline is running.
5. Restore at least 2 GB free, confirm `/readyz`, and inspect the event ledger before resuming traffic.
