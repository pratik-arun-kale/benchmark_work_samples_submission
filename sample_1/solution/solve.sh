#!/bin/bash
# Reference solution: replaces the storage and transfer modules; nothing else changes.
set -euo pipefail

SOLUTION_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cp "$SOLUTION_DIR/files/ledger/db.py" /app/ledger/db.py
cp "$SOLUTION_DIR/files/ledger/transfers.py" /app/ledger/transfers.py
