"""Explicit adapters for external solvers. No fake physics: they validate executable/config then launch a declared case."""
from ai_gel.core.runtime import find_tool,run
from pathlib import Path
class ExternalSolver:
 def __init__(self,name,command):self.name=name;self.command=command
 def run_case(self,case_dir:Path,timeout=3600):
  binary=find_tool(self.command)
  if not binary:raise RuntimeError(f'{self.name} unavailable: configure/install {self.command}')
  p=run([binary],case_dir,timeout)
  if p.returncode:raise RuntimeError(f'{self.name} failed: '+p.stderr[-3000:])
  return {'solver':self.name,'status':'completed','stdout':p.stdout[-1000:]}
class OpenFoamAdapter(ExternalSolver):
 def __init__(self):super().__init__('OpenFOAM','simpleFoam')
class ElmerAdapter(ExternalSolver):
 def __init__(self):super().__init__('ElmerFEM','ElmerSolver')
class GetDPAdapter(ExternalSolver):
 def __init__(self):super().__init__('GetDP','getdp')
