#!/usr/bin/env bash
# run-checks.sh — wrapper for checks.py (read-only acceptance checks by default).
# Usage: scripts/run-checks.sh [--behavior] [--json PATH] [--md PATH] [--out-dir DIR]
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/checks.py" "$@"
