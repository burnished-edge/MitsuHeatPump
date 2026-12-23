#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== Running Thermal Glide Test Suite ==="
ruby "$SCRIPT_DIR/test_yaml.rb"
python3 "$SCRIPT_DIR/test_exporter.py"
node "$SCRIPT_DIR/test_auditor.mjs"
echo "=== All tests passed ==="
