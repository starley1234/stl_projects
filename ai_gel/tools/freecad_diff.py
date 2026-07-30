"""Canonical FreeCAD manifest for reviewable Git diffs; runs with FreeCADCmd Python."""
from pathlib import Path
import json

def canonical_manifest(fcstd:Path)->dict:
 try:
  import FreeCAD
 except ImportError:raise RuntimeError('Run this tool under FreeCADCmd Python')
 d=FreeCAD.open(str(fcstd));out=[]
 for o in d.Objects:
  props={}
  for p in o.PropertiesList:
   if p in ('Shape','Label2'):continue
   try:
    v=getattr(o,p);json.dumps(v,default=str);props[p]=v
   except Exception:props[p]=str(getattr(o,p,None))
  out.append({'name':o.Name,'label':o.Label,'type':o.TypeId,'properties':props})
 return {'file':fcstd.name,'objects':sorted(out,key=lambda x:x['name'])}
