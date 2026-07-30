"""Optional bearer-token gate with coarse role policy.
Production deployment enables it through AI_GEL_AUTH_REQUIRED=true.
"""
import hashlib, os
from fastapi import Request
from fastapi.responses import JSONResponse
from psycopg import connect
PUBLIC={'/','/docs','/openapi.json','/redoc','/health'}
ADMIN_PREFIXES=('/v1/providers',)
def digest(token):return hashlib.sha256(token.encode()).hexdigest()
async def gate(request:Request,call_next):
 if os.getenv('AI_GEL_AUTH_REQUIRED','false').lower()!='true' or request.url.path in PUBLIC:return await call_next(request)
 h=request.headers.get('authorization',''); token=h.removeprefix('Bearer ').strip()
 if not token:return JSONResponse({'detail':'Bearer token required'},401)
 # Bootstrap break-glass admin: without it, enabling auth with an empty
 # api_tokens table would permanently lock every user out.
 bootstrap=os.getenv('AI_GEL_BOOTSTRAP_ADMIN_TOKEN')
 if bootstrap and token==bootstrap:
  request.state.role='admin'; request.state.token_id=None
  return await call_next(request)
 url=os.getenv('AI_GEL_DATABASE_URL')
 if not url:return JSONResponse({'detail':'Auth database unavailable'},503)
 with connect(url) as c:
  r=c.execute('SELECT id,role FROM api_tokens WHERE token_hash=%s AND enabled=true',(digest(token),)).fetchone()
  if r:c.execute('UPDATE api_tokens SET last_used_at=now() WHERE token_hash=%s',(digest(token),))
 if not r:return JSONResponse({'detail':'Invalid token'},401)
 token_id,role=r; request.state.role=role;request.state.token_id=str(token_id)
 if request.url.path.startswith(ADMIN_PREFIXES) and role!='admin':return JSONResponse({'detail':'Admin role required'},403)
 if request.method not in ('GET','HEAD','OPTIONS') and role=='viewer':return JSONResponse({'detail':'Engineer role required'},403)
 return await call_next(request)
