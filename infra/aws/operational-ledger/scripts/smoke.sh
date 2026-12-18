#!/bin/sh
# Post-deploy smoke test. Requires deployed stack + AWS access.
# Never calls RailRadar; uses only the synthetic replay fixture.
set -eu
export AWS_REGION="${AWS_REGION:-ap-southeast-2}"
export AWS_PROFILE="${AWS_PROFILE:-crossover-dev}"
STACK="${STACK_NAME:-the-crossover-operational-ledger-dev}"
REGION="$AWS_REGION"
FN="the-crossover-operational-ledger-dev-collector"
OBS_TABLE="the-crossover-operational-ledger-dev-observations"

require_success() { # $1=output-file $2=label $3=status-line
  code=$(printf '%s' "$3" | awk '{print $1}'); ferr=$(printf '%s' "$3" | awk '{print $2}')
  if [ "$code" != "200" ] || { [ -n "$ferr" ] && [ "$ferr" != "None" ]; }; then
    echo "FAIL: $2 invocation error (status=$code function_error=$ferr)"
    cat "$1"; echo; exit 1
  fi
  if grep -q '"errorType"\|"errorMessage"' "$1"; then
    echo "FAIL: $2 Lambda response body contains an error (StatusCode 200 is not success)"
    cat "$1"; echo; exit 1
  fi
  echo "OK: $2 (status=200, no FunctionError, no error body)"
}

echo "== stack =="; aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query 'Stacks[0].StackStatus' --output text
echo "== schedule =="; aws scheduler get-schedule --name "$FN-sweeper" --region "$REGION" \
  --query '{State:State, Expression:ScheduleExpression}' 2>/dev/null || \
  aws scheduler get-schedule --name "the-crossover-operational-ledger-dev-sweeper" --region "$REGION" \
  --query '{State:State, Expression:ScheduleExpression}'
echo "== lambda config =="; aws lambda get-function-configuration --function-name "$FN" --region "$REGION" \
  --query '{Runtime:Runtime, Memory:MemorySize, Timeout:Timeout, Reserved:ReservedConcurrentExecutions, Env:Environment.Variables}'
echo "== replay invoke 1 =="; out=$(aws lambda invoke --function-name "$FN" --region "$REGION" \
  --cli-binary-format raw-in-base64-out \
  --payload '{"action":"replay","fixture_id":"smoke-train-basic"}' /tmp/replay1.json --output text --query '[StatusCode,FunctionError]')
require_success /tmp/replay1.json "replay invoke 1" "$out"
grep -q '"ok": true' /tmp/replay1.json || { echo "FAIL: replay 1 not ok"; cat /tmp/replay1.json; exit 1; }
count=$(aws dynamodb query --table-name "$OBS_TABLE" --region "$REGION" \
  --index-name RunIndex --key-condition-expression "gsi1pk = :r" \
  --expression-attribute-values '{":r":{"S":"TRAIN#RAILRADAR|SYN|90001|2026-12-17"}}' \
  --query 'Count' --output text)
[ "$count" = "1" ] || { echo "FAIL: expected exactly 1 observation after replay 1, got $count"; exit 1; }
echo "OK: exactly 1 SIMULATED observation after replay 1"
echo "== observation by run =="; aws dynamodb query --table-name "$OBS_TABLE" --region "$REGION" \
  --index-name RunIndex --key-condition-expression "gsi1pk = :r" \
  --expression-attribute-values '{":r":{"S":"TRAIN#RAILRADAR|SYN|90001|2026-12-17"}}' \
  --query 'Count'
echo "== replay invoke 2 (idempotency) =="; out=$(aws lambda invoke --function-name "$FN" --region "$REGION" \
  --cli-binary-format raw-in-base64-out \
  --payload '{"action":"replay","fixture_id":"smoke-train-basic"}' /tmp/replay2.json --output text --query '[StatusCode,FunctionError]')
require_success /tmp/replay2.json "replay invoke 2 (idempotency)" "$out"
grep -q '"ok": true' /tmp/replay2.json || { echo "FAIL: replay 2 not ok"; cat /tmp/replay2.json; exit 1; }
grep -q '"duplicate": *true' /tmp/replay2.json || { echo "FAIL: replay 2 not reported duplicate"; cat /tmp/replay2.json; exit 1; }
count=$(aws dynamodb query --table-name "$OBS_TABLE" --region "$REGION" \
  --index-name RunIndex --key-condition-expression "gsi1pk = :r" \
  --expression-attribute-values '{":r":{"S":"TRAIN#RAILRADAR|SYN|90001|2026-12-17"}}' \
  --query 'Count' --output text)
[ "$count" = "1" ] || { echo "FAIL: expected count to stay at 1 after replay 2, got $count"; exit 1; }
echo "OK: count remains exactly 1 after idempotent replay 2"
echo "== sweeper =="; out=$(aws lambda invoke --function-name "$FN" --region "$REGION" \
  --cli-binary-format raw-in-base64-out \
  --payload '{"action":"sweep"}' /tmp/sweep.json --output text --query '[StatusCode,FunctionError]')
require_success /tmp/sweep.json "sweeper" "$out"
grep -q '"ok": true' /tmp/sweep.json || { echo "FAIL: sweeper not ok"; cat /tmp/sweep.json; exit 1; }
grep -q '"provider_calls": 0' /tmp/sweep.json || { echo "FAIL: sweeper made provider calls"; cat /tmp/sweep.json; exit 1; }
echo "OK: sweeper healthy with zero provider calls"
echo "== live blocked =="; out=$(aws lambda invoke --function-name "$FN" --region "$REGION" \
  --cli-binary-format raw-in-base64-out \
  --payload '{"action":"live"}' /tmp/live.json --output text --query '[StatusCode,FunctionError]')
require_success /tmp/live.json "live invocation (Lambda healthy)" "$out"
grep -q '"ok": false' /tmp/live.json || { echo "FAIL: live action was not blocked"; cat /tmp/live.json; exit 1; }
echo "OK: live action refused with ok:false"
