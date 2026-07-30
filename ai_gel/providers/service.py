"""Configurable local/cloud OpenAI-compatible providers.
Secrets are environment-variable references only; API keys never enter PostgreSQL or browser cookies.
"""
from __future__ import annotations
import base64, json, os, uuid
from typing import Any
import httpx
from psycopg import connect
from psycopg.rows import dict_row

class ProviderService:
 def __init__(self,url=None): self.url=url or os.getenv('AI_GEL_DATABASE_URL')
 def db(self):
  if not self.url: raise RuntimeError('AI_GEL_DATABASE_URL is not configured')
  return connect(self.url,row_factory=dict_row)
 def list(self):
  with self.db() as c:return c.execute('SELECT id,name,kind,base_url,api_key_env,enabled,is_default,default_model,proxy_url,proxy_env,config,created_at FROM ai_providers ORDER BY is_default DESC,name').fetchall()
 def upsert(self,x:dict):
  i=x.get('id') or str(uuid.uuid4())
  with self.db() as c:
   if x.get('is_default'):c.execute('UPDATE ai_providers SET is_default=false')
   c.execute('''INSERT INTO ai_providers(id,name,kind,base_url,api_key_env,enabled,is_default,default_model,proxy_url,proxy_env,config) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
   ON CONFLICT(name) DO UPDATE SET kind=EXCLUDED.kind,base_url=EXCLUDED.base_url,api_key_env=EXCLUDED.api_key_env,enabled=EXCLUDED.enabled,is_default=EXCLUDED.is_default,default_model=EXCLUDED.default_model,proxy_url=EXCLUDED.proxy_url,proxy_env=EXCLUDED.proxy_env,config=EXCLUDED.config''',(i,x['name'],x['kind'],x['base_url'].rstrip('/'),x.get('api_key_env'),x.get('enabled',True),x.get('is_default',False),x.get('default_model'),x.get('proxy_url'),x.get('proxy_env'),json.dumps(x.get('config',{}))))
  return i
 def resolve(self,provider_id=None,model=None):
  with self.db() as c:
   row=c.execute('SELECT * FROM ai_providers WHERE id=%s AND enabled=true' if provider_id else 'SELECT * FROM ai_providers WHERE is_default=true AND enabled=true',(provider_id,) if provider_id else ()).fetchone()
  if not row: raise RuntimeError('No enabled provider selected/default configured')
  row['model']=model or row['default_model']
  if not row['model']:raise RuntimeError('No model selected/default configured')
  return row
 def _client(self,p,timeout):
  # proxy_env takes precedence and keeps proxy credentials out of DB; proxy_url is for non-secret corporate proxy URLs.
  proxy=os.getenv(p.get('proxy_env')) if p.get('proxy_env') else p.get('proxy_url')
  return httpx.Client(proxy=proxy,timeout=timeout)
 def models(self,provider_id):
  p=self.resolve(provider_id,'placeholder');
  with self._client(p,20) as client:r=client.get(p['base_url']+'/models',headers=self._headers(p));r.raise_for_status();return r.json().get('data',[])
 def embed(self,text:str,provider_id=None,model=None)->list[float]:
  p=self.resolve(provider_id,model);
  with self._client(p,60) as client:r=client.post(p['base_url']+'/embeddings',headers=self._headers(p),json={'model':p['model'],'input':text});r.raise_for_status();return r.json()['data'][0]['embedding']
 def chat(self,messages:list[dict],provider_id=None,model=None,images:list[bytes]|None=None,temperature=.2)->dict:
  p=self.resolve(provider_id,model); content=messages[-1]['content']
  if images:
   content=[{'type':'text','text':content}]+[{'type':'image_url','image_url':{'url':'data:image/png;base64,'+base64.b64encode(i).decode()}} for i in images]
   messages=[*messages[:-1],{'role':'user','content':content}]
  with self._client(p,180) as client:r=client.post(p['base_url']+'/chat/completions',headers=self._headers(p),json={'model':p['model'],'messages':messages,'temperature':temperature});r.raise_for_status();data=r.json()
  return {'provider':p['name'],'model':p['model'],'text':data['choices'][0]['message']['content'],'usage':data.get('usage',{})}
 def _headers(self,p):
  h={'Content-Type':'application/json'}; key=os.getenv(p['api_key_env']) if p.get('api_key_env') else None
  if key:h['Authorization']='Bearer '+key
  return h
