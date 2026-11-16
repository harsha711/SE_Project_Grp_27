#!/usr/bin/env bash
# Runs every test in this folder. No cluster is needed: each test uses a fake kubectl.
# Usage: scripts/release/tests/run.sh
here="$(cd "$(dirname "$0")" && pwd)"
status=0
for test in "$here"/*.test.sh; do
  bash "$test" || status=1
done
exit "$status"
