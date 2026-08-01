"""PostgreSQL SKIP LOCKED worker; run as a separate compose service."""
import json, os, time
from psycopg import connect
from ai_gel.core.engine import EngineeringEngine
from ai_gel.core.schemas import EngineeringJobRequest

def database_url() -> str:
    url = os.environ.get('AI_GEL_DATABASE_URL')
    if not url: raise RuntimeError('AI_GEL_DATABASE_URL is not configured; queue worker cannot start')
    return url

def next_job():
    with connect(database_url()) as c:
        r = c.execute("SELECT id,kind,payload FROM queued_jobs WHERE state='queued' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1").fetchone()
        if r:
            c.execute("UPDATE queued_jobs SET state='running',started_at=now() WHERE id=%s", (r[0],))
            return r

def finish(i, state, result=None, error=None):
    with connect(database_url()) as c:
        c.execute('UPDATE queued_jobs SET state=%s,result=%s,error=%s,finished_at=now() WHERE id=%s', (state, json.dumps(result), error, i))

def main():
    """Long-running SKIP LOCKED worker. Survives transient DB outages: a missing
    or unreachable database is logged and retried with backoff rather than
    killing the process (so it recovers once the DB comes up)."""
    backoff = 5
    while True:
        try:
            j = next_job()
        except Exception as e:
            print(f"AI-GEL worker: database unavailable ({e}); retrying in {backoff}s", flush=True)
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)
            continue
        backoff = 5
        if not j:
            time.sleep(1)
            continue
        try:
            if j[1] == 'cad':
                r = EngineeringEngine().execute(EngineeringJobRequest(**j[2]))
                finish(j[0], 'succeeded' if r.state.value == 'succeeded' else 'failed', r.model_dump(), r.message)
            elif j[1] == 'agent':
                from ai_gel.agent_loop import run_agent_session
                r = run_agent_session(j[2]['session_id'] if isinstance(j[2], dict) else json.loads(j[2])['session_id'])
                # awaiting_input is a clean park state, not a failure.
                finish(j[0], 'succeeded' if r.get('status') in ('done', 'stopped', 'awaiting_input') else 'failed', r, r.get('error'))
            elif j[1] == 'sim':
                from ai_gel.cae.sim_schemas import EmRequest, FlowRequest
                payload = j[2] if isinstance(j[2], dict) else json.loads(j[2])
                from ai_gel.core.runtime import ROOT
                import uuid as _uuid
                d = ROOT / ('sim_' + _uuid.uuid4().hex[:12]); d.mkdir(parents=True)
                sim_kind = payload.get('sim')
                if sim_kind == 'em':
                    from ai_gel.cae.fields import solve_em
                    r = solve_em(EmRequest(**payload['request']), d)
                elif sim_kind == 'thermal':
                    from ai_gel.cae.sim_schemas_ext import ThermalRequest
                    from ai_gel.cae.thermal import solve_thermal
                    r = solve_thermal(ThermalRequest(**payload['request']), d)
                elif sim_kind == 'coil':
                    from ai_gel.cae.sim_schemas_ext import CoilRequest
                    from ai_gel.cae.inductance import solve_coil
                    r = solve_coil(CoilRequest(**payload['request']), d)
                elif sim_kind == 'coax':
                    from ai_gel.cae.sim_schemas_ext import CoaxRequest
                    from ai_gel.cae.getdp import solve_coax
                    r = solve_coax(CoaxRequest(**payload['request']), d)
                elif sim_kind == 'flow3d':
                    from ai_gel.cae.sim_schemas_ext import Flow3DRequest
                    from ai_gel.cae.openfoam3d import solve_flow3d
                    r = solve_flow3d(Flow3DRequest(**payload['request']), d)
                else:
                    from ai_gel.cae.flow import solve_flow
                    r = solve_flow(FlowRequest(**payload['request']), d)
                finish(j[0], 'succeeded', r)
            else:
                finish(j[0], 'failed', error='Unsupported queued job kind')
        except Exception as e:
            finish(j[0], 'failed', error=str(e))

if __name__ == '__main__':
    main()
