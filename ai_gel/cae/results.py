"""CAE result artifact utilities.
Exports the volume mesh to VTK for ParaView/browser pipelines. Field conversion is deliberately
separate: a VTK file without parsed FRD fields is labelled geometry-only, never a stress contour.
"""
from pathlib import Path
import json, meshio

def mesh_to_vtk(job_dir:Path)->dict:
 candidates=list(job_dir.glob('*.msh'))
 if not candidates:raise FileNotFoundError('No Gmsh .msh artifact in job directory')
 mesh=meshio.read(candidates[0]); out=job_dir/'mesh_geometry.vtk';meshio.write(out,mesh,file_format='vtk')
 manifest={'vtk':out.name,'source':candidates[0].name,'kind':'geometry_only','note':'No scalar field is attached. Convert/validate CalculiX FRD displacement/stress data before contour visualisation.'}
 (job_dir/'vtk_manifest.json').write_text(json.dumps(manifest,indent=2));return manifest
