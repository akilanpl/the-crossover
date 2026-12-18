#!/bin/sh
# Teardown. Successfully deployed data tables use RetainExceptOnCreate
# (UpdateReplacePolicy Retain) so they survive stack deletion;
# delete them explicitly only if the owner approves data removal.
set -eu
export AWS_REGION="${AWS_REGION:-ap-southeast-2}"
export AWS_PROFILE="${AWS_PROFILE:-crossover-dev}"
STACK="${STACK_NAME:-the-crossover-operational-ledger-dev}"
REGION="$AWS_REGION"
aws cloudformation delete-stack --stack-name "$STACK" --region "$REGION"
echo "delete initiated for $STACK ($REGION)"
echo "Retained tables (delete manually only with owner approval):"
echo "  the-crossover-operational-ledger-dev-train-runs"
echo "  the-crossover-operational-ledger-dev-observations"
echo "  the-crossover-operational-ledger-dev-quota"
