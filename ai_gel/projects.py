from fastapi import HTTPException, Request
from psycopg import connect
import os

def db():
 url=os.getenv('AI_GEL_DATABASE_URL')
 if not url: raise HTTPException(503,'AI_GEL_DATABASE_URL is not configured')
 return connect(url)
def assert_project_access(request:Request, project_id:str, write:bool=False):
 # Auth-disabled local development remains intentionally frictionless. Production uses owner/admin checks.
 if os.getenv('AI_GEL_AUTH_REQUIRED','false').lower()!='true':return
 role=getattr(request.state,'role',None);token=getattr(request.state,'token_id',None)
 with db() as c:r=c.execute('SELECT owner_token_id FROM projects WHERE id=%s',(project_id,)).fetchone()
 if not r:raise HTTPException(404,'Project not found')
 if role!='admin' and str(r[0])!=str(token):raise HTTPException(403,'Project ownership required')
