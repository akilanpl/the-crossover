#!/bin/sh
# Deploy the operational-ledger stack. Requires AWS credentials, region
# ap-southeast-2 and verified cost safeguards. Never force-replaces.
#
# The CollectorFunction uses a SAM makefile build, so deployment MUST
# consume the generated build template (.aws-sam/build/template.yaml),
# whose CodeUri points at the built artifact containing handler.py and
# root-level crossover/. Deploying the source template would ship a ZIP
# without crossover/ and break every invocation.
set -eu
export AWS_REGION="${AWS_REGION:-ap-southeast-2}"
export AWS_PROFILE="${AWS_PROFILE:-crossover-dev}"
ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
STACK="${STACK_NAME:-the-crossover-operational-ledger-dev}"
REGION="$AWS_REGION"
SOURCE_TEMPLATE="$ROOT/infra/aws/operational-ledger/template.yaml"
BUILD_DIR="$ROOT/.aws-sam/build"
BUILD_TEMPLATE="$BUILD_DIR/template.yaml"
sh "$ROOT/infra/aws/operational-ledger/scripts/package.sh"
PYTHON_BIN="${PYTHON_BIN:-/usr/bin/python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "PYTHON_BIN not found: $PYTHON_BIN (override with PYTHON_BIN=/path/to/python3)" >&2
  exit 1
fi
if ! "$PYTHON_BIN" -c "import yaml" 2>/dev/null; then
  echo "PYTHON_BIN cannot import yaml: $PYTHON_BIN" >&2
  exit 1
fi
"$PYTHON_BIN" "$ROOT/infra/aws/operational-ledger/scripts/validate.py" "$SOURCE_TEMPLATE"
if ! command -v sam >/dev/null 2>&1; then
  echo "sam CLI is required: only sam build produces the makefile artifact; refusing to deploy the source template" >&2
  exit 1
fi
sam validate --template-file "$SOURCE_TEMPLATE" --region "$REGION"
sam build --template-file "$SOURCE_TEMPLATE"
if [ ! -f "$BUILD_TEMPLATE" ]; then
  echo "SAM build produced no template at $BUILD_TEMPLATE; refusing to deploy" >&2
  exit 1
fi
if [ ! -f "$BUILD_DIR/CollectorFunction/handler.py" ] || [ ! -d "$BUILD_DIR/CollectorFunction/crossover" ]; then
  echo "Built artifact lacks handler.py and root-level crossover/; refusing to deploy" >&2
  exit 1
fi
"$PYTHON_BIN" "$ROOT/infra/aws/operational-ledger/scripts/validate.py" "$BUILD_TEMPLATE"
sam validate --lint --template-file "$BUILD_TEMPLATE" --region "$REGION"
sam deploy --template-file "$BUILD_TEMPLATE" \
  --stack-name "$STACK" --region "$REGION" \
  --capabilities CAPABILITY_NAMED_IAM --no-fail-on-empty-changeset \
  --resolve-s3 \
  --confirm-changeset \
  --parameter-overrides Environment=dev
echo " deployed: $STACK ($REGION)"
