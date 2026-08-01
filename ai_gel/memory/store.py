"""PostgreSQL + pgvector engineering memory with semantic and graph retrieval."""
from __future__ import annotations
import json, os, uuid
import httpx
from psycopg import connect
from psycopg.rows import dict_row
from ai_gel.memory.embedding import fallback_embedding

class EngineeringMemory:
    def __init__(self,url:str|None=None): self.url=url or os.getenv('AI_GEL_DATABASE_URL')
    def _db(self):
        if not self.url: raise RuntimeError('AI_GEL_DATABASE_URL is not configured')
        return connect(self.url,row_factory=dict_row)
    def embedding(self,text:str)->list[float]:
        # Resolution order (providers come from .env, no DB registry):
        # 1) embedding connection from config/env (EMBEDDING_URL+MODEL+KEY)
        # 2) local Ollama (AI_GEL_OLLAMA_URL)
        # 3) model-free hashed bag-of-n-grams (development fallback)
        from ai_gel import config
        cfg=config.embedding()
        dims=int(cfg.get('dimensions',768))
        if cfg.get('base_url') and cfg.get('model'):
            return self._check(self._openai_embed(cfg['base_url'],cfg['model'],config.api_key_for(cfg),text),dims)
        url=os.getenv('AI_GEL_OLLAMA_URL'); model=os.getenv('AI_GEL_OLLAMA_EMBED_MODEL','nomic-embed-text')
        if url:
            r=httpx.post(url.rstrip('/')+'/api/embeddings',json={'model':model,'prompt':text},timeout=45);r.raise_for_status(); v=r.json()['embedding']
            return self._check(v,dims)
        return fallback_embedding(text,dims)
    @staticmethod
    def _openai_embed(base_url:str,model:str,api_key:str|None,text:str,timeout:int=45)->list[float]:
        h={'Content-Type':'application/json'}
        if api_key:h['Authorization']='Bearer '+api_key
        try:
            r=httpx.post(base_url.rstrip('/')+'/embeddings',json={'model':model,'input':text},headers=h,timeout=timeout)
        except Exception as e:
            raise RuntimeError(f'embedding endpoint {base_url.rstrip("/")}/embeddings unreachable: {e}') from None
        if r.status_code>=400:
            raise RuntimeError(f'embedding endpoint {base_url.rstrip("/")}/embeddings returned HTTP {r.status_code}: {r.text[:200]}')
        body=r.json()
        try:
            return body['data'][0]['embedding']
        except (KeyError, IndexError, TypeError):
            raise RuntimeError(
                f'embedding endpoint {base_url.rstrip("/")}/embeddings did not return OpenAI-style embeddings '
                f'(model={model!r} loaded & is an embedding model? response: {str(body)[:240]})')
    @staticmethod
    def _check(v:list[float],dims:int)->list[float]:
        if len(v)!=dims: raise RuntimeError(f'Embedding dimension is {len(v)}, schema requires {dims}; check embedding.dimensions in config or migrate the vector column/index')
        return v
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
    def retrieve(self,query,limit=8,hop_depth=2,project_id=None,rerank:bool|None=None):
        vec=self._vec(self.embedding(query))
        # Ranking: 75% cosine similarity + 25% Postgres full-text rank ('simple'
        # config — language-neutral token matching for RU/EN). Graph expansion
        # walks edges in BOTH directions: a supplier/material linked INTO a part
        # is as relevant as parts the part points to.
        # Stage 2 (optional, config rag.rerank): an over-fetch of candidates is
        # deterministically re-scored in python (memory/rerank.py) using
        # coverage/graph/recency features — inspectable, no extra model.
        from ai_gel import config as _cfg
        rcfg=_cfg.rag()
        do_rerank = rcfg.get('rerank',True) if rerank is None else bool(rerank)
        cand_limit = limit*max(1,int(rcfg.get('candidate_multiplier',3))) if do_rerank else limit
        with self._db() as c:
            rows=c.execute('''WITH RECURSIVE semantic AS (SELECT n.id,n.node_type,n.name,n.description,n.properties,n.project_id,n.created_at,
            1-(n.embedding <=> %s::vector) AS vsm,
            COALESCE(ts_rank(to_tsvector('simple',n.name||' '||n.description),plainto_tsquery('simple',%s)),0) AS kw
            FROM engineering_nodes n WHERE (%s::uuid IS NULL OR n.project_id=%s::uuid)),
            ranked AS (SELECT *,0.75*vsm+0.25*LEAST(kw,1) score FROM semantic ORDER BY score DESC LIMIT %s),
            adj AS (SELECT source_id a,target_id b FROM engineering_edges UNION ALL SELECT target_id,source_id FROM engineering_edges),
            graph AS (SELECT r.id root_id,x.b node_id,1 depth FROM ranked r JOIN adj x ON x.a=r.id
                      UNION ALL SELECT g.root_id,x.b,g.depth+1 FROM graph g JOIN adj x ON x.a=g.node_id WHERE g.depth<%s),
            related AS (SELECT g.root_id,json_agg(DISTINCT jsonb_build_object('id',n2.id,'name',n2.name,'type',n2.node_type,'depth',g.depth)) items FROM graph g JOIN engineering_nodes n2 ON n2.id=g.node_id GROUP BY g.root_id)
            SELECT r.id,r.node_type,r.name,r.description,r.properties,r.project_id,r.created_at,r.score similarity,r.vsm vector_similarity,r.kw keyword_score,p.name AS project_name,COALESCE(rel.items,'[]') AS related
            FROM ranked r LEFT JOIN projects p ON p.id=r.project_id LEFT JOIN related rel ON rel.root_id=r.id ORDER BY similarity DESC''',(vec,query,project_id,project_id,cand_limit,hop_depth)).fetchall()
        if do_rerank:
            from ai_gel.memory.rerank import rerank as _rr
            rows,meta=_rr(query,rows,limit,rcfg.get('rerank_weights'))
        else:
            meta={'stage1_formula':'0.75*cosine + 0.25*fulltext','rerank':'disabled','candidates':len(rows)}
        for r in rows:r['rerank_meta']=meta
        return rows
    def log_decision(self,project_id:str,problem:str,decision:str,evidence:dict|None=None,change_set:dict|None=None,outcome:str|None=None,job_id:str|None=None)->str:
        i=str(uuid.uuid4())
        with self._db() as c:c.execute('INSERT INTO decision_log(id,project_id,job_id,problem,evidence,decision,change_set,outcome) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',(i,project_id,job_id,problem,json.dumps(evidence or {}),decision,json.dumps(change_set or {}),outcome))
        return i
    def rationale(self,project_id:str,limit:int=50)->list[dict]:
        with self._db() as c:return c.execute('SELECT * FROM decision_log WHERE project_id=%s ORDER BY created_at DESC LIMIT %s',(project_id,limit)).fetchall()

def embedding_status() -> dict:
    """Diagnostics surfaced in /health and /v1/memory/embeddings/status — the
    answer to "RAG не подключается": which backend is effective and why."""
    from ai_gel import config
    cfg = config.embedding()
    dims = int(cfg.get('dimensions', 768))
    if cfg.get('base_url') and cfg.get('model'):
        backend, detail = "config", f"{cfg['base_url'].rstrip('/')}/embeddings model={cfg['model']} key={'set' if config.api_key_for(cfg) else 'none'}"
    elif os.getenv('AI_GEL_OLLAMA_URL'):
        backend, detail = "ollama", f"{os.getenv('AI_GEL_OLLAMA_URL')} model={os.getenv('AI_GEL_OLLAMA_EMBED_MODEL','nomic-embed-text')}"
    else:
        backend, detail = "fallback", "hashed bag-of-n-grams (development); set EMBEDDING_URL/MODEL in .env for semantic RAG"
    return {"backend": backend, "detail": detail, "dimensions": dims}


# Tables carrying a pgvector ``embedding`` column that must match the configured
# EMBEDDING_DIMENSIONS. The unified .env lets you pick e.g. 1024; this keeps the
# DB schema in sync without manual SQL.
_VECTOR_TABLES = (("engineering_nodes", "embedding"), ("ontology_nodes", "embedding"))


def ensure_vector_dimensions(dims: int) -> dict:
    """Reconcile vector column dimension with the configured value.

    Idempotent: when the live column already matches, does nothing. On mismatch
    it nulls embeddings, drops the HNSW index, retypes the column and rebuilds
    the index. Existing vectors are discarded (re-ingest after a resize).
    """
    dims = max(1, int(dims))
    url = os.getenv("AI_GEL_DATABASE_URL")
    if not url:
        return {"applied": False, "reason": "database not configured"}
    changed: list[str] = []
    with connect(url, row_factory=dict_row) as c:
        for table, col in _VECTOR_TABLES:
            c.execute("""SELECT format_type(a.atttypid, a.atttypmod) AS t
                         FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
                         WHERE c.relname=%s AND a.attname=%s""", (table, col))
            row = c.fetchone()
            if not row:
                continue                       # table/column not created yet
            if row["t"] == f"vector({dims})":
                continue
            for idx in (f"{table}_embedding_idx", f"ontology_nodes_embedding_idx"):
                c.execute(f"DROP INDEX IF EXISTS {idx}")
            c.execute(f"UPDATE {table} SET {col}=NULL")
            c.execute(f"ALTER TABLE {table} ALTER COLUMN {col} TYPE vector({dims})")
            c.execute(f"CREATE INDEX IF NOT EXISTS {table}_embedding_idx "
                      f"ON {table} USING hnsw ({col} vector_cosine_ops)")
            changed.append(f"{table}.{col}→vector({dims})")
    return {"applied": bool(changed), "changed": changed, "dimensions": dims}
