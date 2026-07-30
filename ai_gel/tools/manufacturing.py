from pathlib import Path
from ai_gel.core.runtime import find_tool,run

def slice_cura(stl:Path,profile:Path,output:Path,timeout=1800):
 cura=find_tool('CuraEngine')
 if not cura:raise RuntimeError('CuraEngine unavailable; install it or configure AI_GEL_CURAENGINE_BIN')
 if not profile.is_file():raise ValueError('Cura profile not found')
 p=run([cura,'slice','-j',str(profile),'-l',str(stl),'-o',str(output)],stl.parent,timeout)
 if p.returncode:raise RuntimeError('CuraEngine failed: '+p.stderr[-3000:])
 return {'gcode':output.name,'status':'completed','log':p.stderr[-1000:]}
