"""PostgreSQL + pgvector engineering memory with semantic and graph retrieval."""
from __future__ import annotations
import hashlib, json, os, uuid
import httpx
from psycopg import connect
from psycopg.rows import dict_row

class EngineeringMemory:
    def __init__(self,url:str|None=None): self.url=url or os.getenv('AI_GEL_DATABASE_URL')
    def _db(self):
        if not self.url: raise RuntimeError('AI_GEL_DATABASE_URL is not configured')
        return connect(self.url,row_factory=dict_row)
    def embedding(self,text:str)->list[float]:
        # Preferred path: selected OpenAI-compatible provider (LM Studio or OpenRouter).
        # Set AI_GEL_EMBEDDING_PROVIDER_ID and AI_GEL_EMBEDDING_MODEL; keep 768 dimensions for current schema.
        provider_id=os.getenv('AI_GEL_EMBEDDING_PROVIDER_ID'); provider_model=os.getenv('AI_GEL_EMBEDDING_MODEL')
        if provider_id:
            from ai_gel.providers.service import ProviderService
            v=ProviderService().embed(text,provider_id,provider_model)
            if len(v)!=768: raise RuntimeError(f'Embedding dimension is {len(v)}, schema requires 768; migrate vector column/index for another model')
            return v
        url=os.getenv('AI_GEL_OLLAMA_URL'); model=os.getenv('AI_GEL_OLLAMA_EMBED_MODEL','nomic-embed-text')
        if url:
            r=httpx.post(url.rstrip('/')+'/api/embeddings',json={'model':model,'prompt':text},timeout=45);r.raise_for_status(); v=r.json()['embedding']
            if len(v)!=768: raise RuntimeError(f'Embedding model dimension is {len(v)}, schema requires 768; use nomic-embed-text or migrate schema')
            return v
        digest=hashlib.sha512(text.encode()).digest();return [(digest[i%64]/127.5)-1 for i in range(768)]
    @staticmethod
    def _vec(v): return '['+','.join(f'{x:.8g}' for x in v)+']'
    def add_project(self,name,brief,metadata=None):
        i=str(uuid.uuid4())
        with self._db() as c:c.execute('INSERT INTO projects(id,name,brief,metadata) VALUES(%s,%s,%s,%s)',(i,name,brief,json.dumps(metadata or {})))
        return i
    def add_node(self,project_id,node_type,name,description,properties=None):
        i=str(uuid.uuid4());e=self._vec(self.embedding(name+' '+description))
        with self._db() as c:c.execute('INSERT INTO engineering_nodes(id,project_id,node_type,name,description,properties,embedding) VALUES(%s,%s,%s,%s,%s,%s,%s::vector)',(i,project_id,node_type,name,description,json.dumps(properties or {}),e))
        return i
    def link(self,source_id,target_id,relation,properties=None):
        with self._db() as c:c.execute('INSERT INTO engineering_edges(id,source_id,target_id,relation,properties) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',(str(uuid.uuid4()),source_id,target_id,relation,json.dumps(properties or {})))
    def retrieve(self,query,limit=8,hop_depth=2):
        vec=self._vec(self.embedding(query))
        with self._db() as c:
            rows=c.execute('''WITH semantic AS (SELECT n.id,n.node_type,n.name,n.description,n.properties,n.project_id,1-(n.embedding <=> %s::vector) similarity FROM engineering_nodes n ORDER BY n.embedding <=> %s::vector LIMIT %s),
            graph AS (SELECT s.id root_id,e.target_id node_id,1 depth FROM semantic s JOIN engineering_edges e ON e.source_id=s.id UNION ALL SELECT g.root_id,e.target_id,g.depth+1 FROM graph g JOIN engineering_edges e ON e.source_id=g.node_id WHERE g.depth < %s)
            SELECT s.*,p.name AS project_name,COALESCE(json_agg(DISTINCT jsonb_build_object('id',g.node_id,'name',n2.name,'type',n2.node_type,'depth',g.depth)) FILTER (WHERE g.node_id IS NOT NULL),'[]') AS related
            FROM semantic s LEFT JOIN projects p ON p.id=s.project_id LEFT JOIN graph g ON g.root_id=s.id LEFT JOIN engineering_nodes n2 ON n2.id=g.node_id GROUP BY s.id,p.name ORDER BY similarity DESC''',(vec,vec,limit,hop_depth)).fetchall()
        return rows
    def log_decision(self,project_id:str,problem:str,decision:str,evidence:dict|None=None,change_set:dict|None=None,outcome:str|None=None,job_id:str|None=None)->str:
        i=str(uuid.uuid4())
        with self._db() as c:c.execute('INSERT INTO decision_log(id,project_id,job_id,problem,evidence,decision,change_set,outcome) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',(i,project_id,job_id,problem,json.dumps(evidence or {}),decision,json.dumps(change_set or {}),outcome))
        return i
    def rationale(self,project_id:str,limit:int=50)->list[dict]:
        with self._db() as c:return c.execute('SELECT * FROM decision_log WHERE project_id=%s ORDER BY created_at DESC LIMIT %s',(project_id,limit)).fetchall()
