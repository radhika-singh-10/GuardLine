#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu

DB_PATH=${WARDLINE_DB:-var/wardline.sqlite3}
BACKUP_DIR=${WARDLINE_BACKUP_DIR:-var/backups}
mkdir -p "$BACKUP_DIR"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
DEST="$BACKUP_DIR/wardline-$STAMP.sqlite3"
sqlite3 "$DB_PATH" ".backup '$DEST'"
find "$BACKUP_DIR" -type f -name 'wardline-*.sqlite3' -mtime +14 -delete
printf 'Backup created: %s\n' "$DEST"
