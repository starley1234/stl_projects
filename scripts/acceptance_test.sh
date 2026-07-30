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

# --- built-in simulations (no external services required, internal solvers) ---
flow="$(curl -fsS --max-time 60 -X POST "$BASE_URL/v1/sim/flow" -H 'content-type: application/json' \
  --data '{"height_mm":10,"length_mm":500,"mean_velocity_m_s":0.02,"fluid":"water","solver":"internal"}')" \
  || fail "flow sim failed"
printf '%s' "$flow" | json 'import json,sys; x=json.load(sys.stdin); m=x["metrics"]; assert m["regime"]=="laminar"; assert abs(m["vmax_m_s"]-0.03)<1e-6,(m); assert abs(m["pressure_drop_Pa"]-1.2024)/1.2024<0.01,m; print("flow sim OK: Re",m["Re_Dh"],"Δp",m["pressure_drop_Pa"],"Pa")'

em="$(curl -fsS --max-time 120 -X POST "$BASE_URL/v1/sim/em" -H 'content-type: application/json' \
  --data '{"mode":"magnetostatics","domain_mm":[100,100],"grid":[81,81],"currents":[{"shape":"wire","x":50,"y":50,"i_a":10}],"probes":[{"x":60,"y":50}]}')" \
  || fail "EM sim failed"
printf '%s' "$em" | json 'import json,sys; x=json.load(sys.stdin); m=x["metrics"]; b=m["probes"][0]["B_mT"]; assert abs(b-0.2)/0.2<0.1,m; print("EM sim OK: B(10mm)",b,"mT, biot-savart err%",m.get("biot_savart_mean_err_pct"))'

# --- ontology (needs DB; skip gracefully otherwise) ---
db="$(printf '%s' "$health" | python3 -c 'import json,sys; print(json.load(sys.stdin)["database"])')"
if [ "$db" = "True" ]; then
  curl -fsS --max-time 300 -X POST "$BASE_URL/v1/ontology/seed" -H 'content-type: application/json' \
    --data '{"build_validate": false}' >/dev/null || fail "ontology seed failed"
  onto="$(curl -fsS --max-time 60 "$BASE_URL/v1/ontology/nodes?query=standoff")" || fail "ontology search failed"
  printf '%s' "$onto" | json 'import json,sys; x=json.load(sys.stdin); assert any(i["name"]=="standoff" for i in x["items"]),x; print("ontology OK:",len(x["items"]),"hits")' 
else
  echo "SKIP ontology (no database)"
fi

echo "PASS: AI-GEL acceptance test completed successfully"
