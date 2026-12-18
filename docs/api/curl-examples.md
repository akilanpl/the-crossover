# API smoke examples (run after deployment fills in API_URL/TOKEN)

```bash
API_URL=https://<apiId>.execute-api.ap-southeast-2.amazonaws.com
TOKEN=$(aws cognito-idp initiate-auth --client-id <clientId> \
  --auth-flow USER_PASSWORD_AUTH \
  --auth-parameters USERNAME=<demo-user>,PASSWORD=<demo-password> \
  --query AuthenticationResult.IdToken --output text \
  --profile crossover-dev --region ap-southeast-2)

curl -s $API_URL/health | head -c 300; echo

curl -s -X POST $API_URL/v1/journeys \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d @- <<'JSON' | head -c 800; echo
{"journey_id":"DEMO-J1","train1_run_key":"DEMO-R1","train2_run_key":"DEMO-R2",
 "transfer_station_code":"KPD","train1_number":"12243","train2_number":"12639",
 "train1_scheduled_arrival":"2026-12-17T03:13:00+00:00",
 "train2_scheduled_departure":"2026-12-17T04:05:00+00:00",
 "train1_schedule":{"service_date":"2026-12-17","entries":[
   {"station_code":"MAS","sequence":1},{"station_code":"KPD","sequence":2}]},
 "train2_schedule":{"service_date":"2026-12-17","entries":[
   {"station_code":"KPD","sequence":1},{"station_code":"SBC","sequence":2}]}}
JSON

curl -s $API_URL/v1/journeys/DEMO-J1 \
  -H "Authorization: Bearer $TOKEN" | head -c 800; echo
```

A token for one user must receive 404 for another user's journey id.
