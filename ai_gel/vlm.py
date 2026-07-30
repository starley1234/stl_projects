from __future__ import annotations
import json
from pathlib import Path
from ai_gel.providers.service import ProviderService

def audit_render(image:Path,requirements:str,provider_id:str|None=None,model:str|None=None)->dict:
 prompt=('You are an engineering visual-audit assistant. Inspect this CAD render against requirements. '
 'Return JSON only: {"pass": boolean, "observations": [string], "risks": [string], "confidence": 0..1}. '
 'Visual review cannot claim dimensional or simulation validation. Requirements: '+requirements)
 try:
  r=ProviderService().chat([{'role':'user','content':prompt}],provider_id,model,[image.read_bytes()])
  try: return {'status':'completed','audit':json.loads(r['text']),**{k:r[k] for k in ('provider','model','usage')}}
  except json.JSONDecodeError:return {'status':'completed_unstructured','audit':r['text'],**{k:r[k] for k in ('provider','model','usage')}}
 except Exception as e:return {'status':'not_run','reason':str(e)}
