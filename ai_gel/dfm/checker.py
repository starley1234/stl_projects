from __future__ import annotations
from pathlib import Path
import trimesh

def check(path:Path,process:str,nozzle_mm:float=.4,tool_radius_mm:float=3.0)->dict:
 m=trimesh.load_mesh(path,force='mesh'); normals=m.face_normals; vertical=abs(normals[:,2])
 out={'process':process,'watertight':bool(m.is_watertight),'volume_cm3':round(abs(float(m.volume))/1000,3),'issues':[]}
 if process=='fdm':
  # Down-facing faces over 45° from vertical normally need supports; geometry-only heuristic.
  overhang=((normals[:,2]<0)&(vertical<0.707)).sum();out['overhang_faces']=int(overhang)
  if overhang:out['issues'].append({'severity':'warning','rule':'overhang','message':'Down-facing overhangs above 45° detected; orient part or add supports.'})
  thin=(m.extents.min()<2*nozzle_mm)
  if thin:out['issues'].append({'severity':'warning','rule':'minimum_feature','message':'One bounding extent is below two nozzle widths.'})
 if process=='cnc': out['issues'].append({'severity':'info','rule':'tool_radius','message':f'Automatic concave-corner analysis needs cutter/toolpath definition; assumed tool radius {tool_radius_mm} mm.'})
 if process=='molding': out['issues'].append({'severity':'info','rule':'draft','message':'Draft-angle analysis requires a declared pull direction; provide it before release.'})
 return out

def estimate(path:Path,material_density_g_cm3:float=1.24,fill:float=.2,print_speed_mm3_s:float=8,cost_per_kg:float=25)->dict:
 m=trimesh.load_mesh(path,force='mesh'); solid=abs(float(m.volume)); material=solid*(0.15+0.85*fill)/1000*material_density_g_cm3
 return {'material_g':round(material,2),'material_cost':round(material/1000*cost_per_kg,2),'rough_print_hours':round((solid*(0.15+0.85*fill)/print_speed_mm3_s)/3600,2),'assumptions':'Approximation: shell fraction 15%, requested infill and volumetric flow; verify in slicer.'}
