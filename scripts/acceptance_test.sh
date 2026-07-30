#!/usr/bin/env bash
# AI-GEL post-deployment acceptance test. Run from repository root.
set -Eeuo pipefail
BASE_URL="${AI_GEL_TEST_URL:-http://localhost:8083}"
fail(){ echo "FAIL: $*" >&2; exit 1; }
json(){ python3 -c "$1"; }
echo "== AI-GEL acceptance test: $BASE_URL =="

health="$(curl -fsS --max-time 15 "$BASE_URL/health")" || fail "health endpoint unavailable"
printf '%s' "$health" | json 'import json,sys; x=json.load(sys.stdin); assert x["status"]=="ok"; assert x["tools"]["openscad"] is True; print("health OK:",x["tools"])'

curl -fsS --max-time 15 "$BASE_URL/" | grep -q 'AI-GEL' || fail "web page did not load"
echo "web page OK"

providers="$(curl -fsS --max-time 15 "$BASE_URL/v1/providers" || true)"
printf '%s' "$providers" | python3 -c 'import json,sys; x=json.load(sys.stdin); print("providers:",len(x.get("items",[])))' || echo "WARN: provider API requires configured database/auth"

payload='{"name":"acceptance-cube","engine":"openscad","source":"difference(){cube([20,20,10]);translate([10,10,-1])cylinder(h=12,d=4,$fn=24);}","analyses":["geometry"]}'
job="$(curl -fsS --max-time 180 -X POST "$BASE_URL/v1/jobs" -H 'content-type: application/json' --data "$payload")" || fail "OpenSCAD job request failed"
echo "$job" | json 'import json,sys; x=json.load(sys.stdin); assert x["state"]=="succeeded",x; assert x["metrics"]["watertight"] is True,x; print("CAD job OK:",x["id"],x["metrics"]["volume_mm3"],"mm3")'
job_id="$(printf '%s' "$job" | python3 -c 'import json,sys;print(json.load(sys.stdin)["id"])')"

curl -fsS --max-time 30 "$BASE_URL/v1/artifacts/$job_id/model.stl" -o /tmp/ai-gel-acceptance.stl || fail "STL artifact unavailable"
test -s /tmp/ai-gel-acceptance.stl || fail "STL artifact is empty"
echo "STL artifact OK"

curl -fsS --max-time 30 "$BASE_URL/v1/artifacts/$job_id/report.pdf" -o /tmp/ai-gel-acceptance.pdf || fail "PDF artifact unavailable"
test -s /tmp/ai-gel-acceptance.pdf || fail "PDF artifact is empty"
echo "PDF report OK"

echo "PASS: AI-GEL acceptance test completed successfully"
