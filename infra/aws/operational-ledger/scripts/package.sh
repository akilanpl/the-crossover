#!/bin/sh
# Package the collector Lambda from an explicit source allowlist.
# Includes: crossover/*.py (domain core, stdlib only) + collector handler.
# Excludes: tests, fixtures, tools, local-data (Hugging Face dataset),
# secrets, docs. Fails closed on forbidden content or files.
set -eu
ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
BUILD="$ROOT/infra/aws/operational-ledger/build"
rm -rf "$BUILD"
mkdir -p "$BUILD/collector/crossover"
cp "$ROOT"/crossover/*.py "$BUILD/collector/crossover/"
rm -rf "$BUILD/collector/crossover/__pycache__"
cp "$ROOT/infra/aws/operational-ledger/collector/handler.py" "$BUILD/collector/"

echo "--- staged files ---"
find "$BUILD/collector" -type f | sort
echo "--- forbidden content check ---"
if grep -rniE "AKIA[0-9A-Z]{16}|-----BEGIN .*PRIVATE KEY|ghp_[A-Za-z0-9]{20,}" "$BUILD/collector"; then
  echo "FORBIDDEN CONTENT IN PACKAGE"; exit 1
fi
if find "$BUILD/collector" \( -iname "*.parquet" -o -iname ".env" -o -iname "*secret*" -o -iname "*credential*" \) | grep . ; then
  echo "FORBIDDEN FILES IN PACKAGE"; exit 1
fi
(cd "$BUILD/collector" && zip -qr ../collector.zip .)
echo "OK: $(du -h "$BUILD/collector.zip" | cut -f1) -> $BUILD/collector.zip"
