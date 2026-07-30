#!/usr/bin/env bash
# Local deployment diagnostic; does not change infrastructure.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
warn=0
ok(){ printf ' OK   %s\n' "$*"; }
bad(){ printf ' FAIL %s\n' "$*" >&2; warn=1; }

command -v docker >/dev/null && ok "docker found" || { bad "docker not found"; exit 1; }
docker compose version >/dev/null 2>&1 && ok "docker compose found" || { bad "docker compose plugin unavailable"; exit 1; }
test -f .env && ok ".env exists" || bad "copy .env.example to .env"
docker compose config -q && ok "compose YAML valid" || bad "compose YAML/config invalid"

health="$(curl -fsS --max-time 10 "http://localhost:${AI_GEL_PORT:-8083}/health" 2>/dev/null || true)"
if test -n "$health"; then
 python3 - "$health" <<'PY'
import json,sys
x=json.loads(sys.argv[1]); print(' OK   API health:',x['status']); print('      tools:',x['tools'])
PY
else
 bad "API is not reachable on localhost:${AI_GEL_PORT:-8083}; run docker compose up -d"
fi
exit "$warn"
