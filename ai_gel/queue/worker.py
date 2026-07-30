"""PostgreSQL SKIP LOCKED worker; run as a separate compose service."""
import json, os, time
from psycopg import connect
from ai_gel.core.engine import EngineeringEngine
from ai_gel.core.schemas import EngineeringJobRequest
URL=os.environ.get('AI_GEL_DATABASE_URL')
def next_job():
 with connect(URL) as c:
  r=c.execute("SELECT id,kind,payload FROM queued_jobs WHERE state='queued' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1").fetchone()
  if r:c.execute("UPDATE queued_jobs SET state='running',started_at=now() WHERE id=%s",(r[0],));return r
def finish(i,state,result=None,error=None):
 with connect(URL) as c:c.execute('UPDATE queued_jobs SET state=%s,result=%s,error=%s,finished_at=now() WHERE id=%s',(state,json.dumps(result),error,i))
def main():
 while True:
  j=next_job()
  if not j:time.sleep(1);continue
  try:
   if j[1]=='cad': r=EngineeringEngine().execute(EngineeringJobRequest(**j[2]));finish(j[0],'succeeded' if r.state.value=='succeeded' else 'failed',r.model_dump(),r.message)
   else:finish(j[0],'failed',error='Unsupported queued job kind')
  except Exception as e:finish(j[0],'failed',error=str(e))
if __name__=='__main__':main()
