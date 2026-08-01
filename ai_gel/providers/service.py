"""LLM/VLM/embedding providers — sourced directly from the unified ``.env``.

There is **no database provider registry**: providers come exclusively from
``ai_gel.config.providers()`` (i.e. ``LOCAL_LLM_*`` / ``OPENROUTER_*`` in
``.env``, optionally overridden by a YAML file). This removes an entire class of
"LLM/VLM unavailable" failures caused by a missing/stale DB row, an unreachable
database, or a host-name mismatch in DATABASE_URL.

API keys never leave the process: a plain ``api_key`` in config is injected into
the environment under a synthetic name and referenced by ``api_key_env``.
"""
from __future__ import annotations
import base64, os, uuid
import httpx


def _config_provider_rows() -> list[dict]:
    """Config (.env/YAML) providers as provider-row dicts.

    A plain ``api_key`` is injected into the process environment under a
    synthetic name so ``_headers`` (which reads ``api_key_env``) finds it.
    """
    from ai_gel import config
    rows: list[dict] = []
    for p in config.providers():
        api_key_env = p.get("api_key_env")
        if p.get("api_key"):
            api_key_env = api_key_env or f"AI_GEL_KEY_{p['name'].upper().replace('-', '_')}"
            if not os.getenv(api_key_env):
                os.environ[api_key_env] = str(p["api_key"])
        rows.append({
            "id": p["name"], "name": p["name"], "kind": p.get("kind", "openai_compatible"),
            "base_url": p["base_url"], "api_key_env": api_key_env,
            "enabled": bool(p.get("enabled", True)), "is_default": bool(p.get("is_default", False)),
            "default_model": p.get("default_model"), "proxy_url": p.get("proxy_url"),
            "proxy_env": p.get("proxy_env"), "config": {}, "created_at": None,
        })
    return rows


class ProviderService:
 """OpenAI-compatible provider access. Providers are read from .env (config)."""

 def __init__(self, url=None):
  # `url` kept for call-site compatibility; the DB registry is no longer used.
  self.url = None

 def list(self):
  """All configured providers (from .env)."""
  return _config_provider_rows()

 def upsert(self, x: dict):
  """No-op kept for API compatibility. Providers are managed in ``.env`` —
  runtime registration is ignored so the source of truth stays the config file."""
  return x.get("id") or x.get("name")

 def resolve(self, provider_id=None, model=None):
  """Resolve the active provider from .env. ``provider_id`` matches by name/id."""
  row = self._config_resolve(provider_id)
  if not row:
   raise RuntimeError('No LLM provider configured. Set LOCAL_LLM_URL/MODEL or OPENROUTER_LLM_URL/MODEL in .env.')
  row = dict(row)
  row['model'] = model or row.get('default_model')
  if not row['model']:
   raise RuntimeError('No model selected/default configured')
  return row

 def _config_resolve(self, provider_id=None):
  rows = _config_provider_rows()
  if not rows:
   return None
  if provider_id:
   for r in rows:
    if r['name'] == provider_id or str(r.get('id')) == str(provider_id):
     return r
  for r in rows:
   if r.get('is_default'):
    return r
  return rows[0]

 def _client(self, p, timeout):
  # proxy_env takes precedence and keeps proxy credentials out of config; proxy_url is for non-secret corporate proxy URLs.
  proxy = os.getenv(p.get('proxy_env')) if p.get('proxy_env') else p.get('proxy_url')
  return httpx.Client(proxy=proxy, timeout=timeout)

 def models(self, provider_id):
  p = self.resolve(provider_id, 'placeholder')
  with self._client(p, 20) as client:
   r = client.get(p['base_url'] + '/models', headers=self._headers(p)); r.raise_for_status()
   return r.json().get('data', [])

 def embed(self, text: str, provider_id=None, model=None) -> list[float]:
  p = self.resolve(provider_id, model)
  with self._client(p, 60) as client:
   r = client.post(p['base_url'] + '/embeddings', headers=self._headers(p), json={'model': p['model'], 'input': text})
   if r.status_code >= 400:
    raise RuntimeError(f'embedding endpoint {p["base_url"]}/embeddings returned HTTP {r.status_code}: {r.text[:200]}')
   body = r.json()
   try:
    return body['data'][0]['embedding']
   except (KeyError, IndexError, TypeError):
    raise RuntimeError(f'{p["base_url"]}/embeddings did not return OpenAI-style embeddings (model={p["model"]!r}? response: {str(body)[:240]})')

 def chat(self, messages: list[dict], provider_id=None, model=None, images: list[bytes] | None = None, temperature=.2) -> dict:
  p = self.resolve(provider_id, model); content = messages[-1]['content']
  if images:
   content = [{'type': 'text', 'text': content}] + [{'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + base64.b64encode(i).decode()}} for i in images]
   messages = [*messages[:-1], {'role': 'user', 'content': content}]
  with self._client(p, 180) as client:
   r = client.post(p['base_url'] + '/chat/completions', headers=self._headers(p), json={'model': p['model'], 'messages': messages, 'temperature': temperature})
   r.raise_for_status()
   data = r.json()
  return {'provider': p['name'], 'model': p['model'], 'text': data['choices'][0]['message']['content'], 'usage': data.get('usage', {})}

 def _headers(self, p):
  h = {'Content-Type': 'application/json'}
  key = os.getenv(p['api_key_env']) if p.get('api_key_env') else None
  if not key and p.get('api_key'):
   key = p['api_key']           # plain key (config path)
  if key:
   h['Authorization'] = 'Bearer ' + key
  return h
