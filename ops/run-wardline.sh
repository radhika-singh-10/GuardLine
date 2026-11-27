#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
WARDLINE_API_KEY=$(security find-generic-password -s wardline-api-key -w)
export WARDLINE_API_KEY
export WARDLINE_GUARD_E2B_URL=${WARDLINE_GUARD_E2B_URL:-http://127.0.0.1:8081}
export WARDLINE_MAIN_E4B_URL=${WARDLINE_MAIN_E4B_URL:-http://127.0.0.1:8082}
export WARDLINE_JUDGE_URL=${WARDLINE_JUDGE_URL:-http://127.0.0.1:8083}
export WARDLINE_DB=${WARDLINE_DB:-$PROJECT_DIR/var/wardline.sqlite3}
cd "$PROJECT_DIR"
exec "$PROJECT_DIR/.venv/bin/wardline"
