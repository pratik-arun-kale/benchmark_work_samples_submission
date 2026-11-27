#!/bin/bash

# Copied to /tests/test.sh and run by the verifier. pytest is installed in the image.

mkdir -p /logs/verifier
cd /app

LEDGER_APP_DIR=/app python -m pytest /tests/test_ledger.py -rA -p no:cacheprovider

if [ $? -eq 0 ]; then
  echo 1 > /logs/verifier/reward.txt
else
  echo 0 > /logs/verifier/reward.txt
fi
