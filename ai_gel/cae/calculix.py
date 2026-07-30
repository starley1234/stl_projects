"""Gmsh → CalculiX static linear-elastic pipeline.
All geometry is in mm, force in N, elastic modulus in MPa (= N/mm²).
"""
from __future__ import annotations
import json, re
from pathlib import Path
import meshio
from ai_gel.core.runtime import find_tool, run
from ai_gel.cae.schemas import StaticAnalysisRequest

class StaticFeaAdapter:
    def _tool(self, name: str) -> str:
        v=find_tool(name)
        if not v: raise RuntimeError(f"{name} is unavailable; install it or configure AI_GEL_{name.upper()}_BIN")
        return v
    def execute(self, request: StaticAnalysisRequest, job_dir: Path) -> dict:
        stl=Path(request.stl_path)
        if not stl.is_absolute(): stl=(job_dir/stl).resolve()
        if not stl.is_file(): raise ValueError(f"STL not found: {stl}")
        gmsh=self._tool('gmsh'); ccx=self._tool('ccx')
        geo=job_dir/'fea.geo'; msh=job_dir/'fea.msh'; inp=job_dir/'static.inp'
        # Surface mesh is re-tetrahedralized into a volume mesh. OCC/import must be closed.
        geo.write_text(f'''Merge "{stl.as_posix()}";
CreateTopology;
Surface Loop(1) = {{1}};
Volume(1) = {{1}};
Mesh.CharacteristicLengthMin = {request.mesh_size_mm};
Mesh.CharacteristicLengthMax = {request.mesh_size_mm};
# 3D algorithm 1 = Delaunay. Algorithm 4 (Frontal, Netgen) is unavailable in
# Debian/Ubuntu gmsh builds, so it must not be the default here.
Mesh.Algorithm3D = 1;
Mesh 3;
Save "{msh.as_posix()}";
''')
        p=run([gmsh, str(geo), '-3', '-format', 'msh2', '-o', str(msh)],job_dir,timeout=600)
        if p.returncode: raise RuntimeError('Gmsh failed:\n'+p.stderr[-4000:])
        mesh=meshio.read(msh)
        points=mesh.points[:, :3]
        tets=next((c.data for c in mesh.cells if c.type in ('tetra','tetra10')),None)
        if tets is None or not len(tets): raise RuntimeError('Gmsh produced no tetrahedral volume elements')
        fixed=self._select_nodes(points, request.fixed_supports)
        loads=self._select_load_nodes(points, request.forces)
        if not fixed: raise ValueError('No nodes selected for fixed supports; check axis/value/tolerance')
        if not loads: raise ValueError('No nodes selected for loads; check axis/value/tolerance')
        self._write_inp(inp, points, tets, request, fixed, loads)
        p=run([ccx, '-i', str(inp.with_suffix(''))],job_dir,timeout=900)
        if p.returncode: raise RuntimeError('CalculiX failed:\n'+(p.stdout+p.stderr)[-5000:])
        frd=job_dir/'static.frd'; dat=job_dir/'static.dat'
        result=self._parse_dat(dat, request)
        result.update({'mesh_nodes':int(len(points)),'mesh_elements':int(len(tets)),'input':inp.name,'mesh':msh.name,'result_field':frd.name if frd.exists() else ''})
        (job_dir/'fea_result.json').write_text(json.dumps(result,indent=2),encoding='utf8')
        return result
    @staticmethod
    def _select_nodes(points, specs):
        out=set(); idx={'x':0,'y':1,'z':2}
        for s in specs: out.update((i+1 for i,p in enumerate(points) if abs(p[idx[s.axis]]-s.value_mm)<=s.tolerance_mm))
        return sorted(out)
    @staticmethod
    def _select_load_nodes(points, specs):
        idx={'x':0,'y':1,'z':2}; out=[]
        for s in specs:
            nodes=[i+1 for i,p in enumerate(points) if abs(p[idx[s.axis]]-s.value_mm)<=s.tolerance_mm]
            if not nodes: continue
            out.append((s,nodes))
        return out
    @staticmethod
    def _chunked(ids, size=16):
        # CalculiX keyword files are line-oriented; single lines over ~256 chars are
        # rejected, so long id lists are split into short continuation lines.
        return [', '.join(map(str, ids[i:i+size])) for i in range(0, len(ids), size)]
    def _write_inp(self,path,points,tets,r,fixed,loads):
        axis={'x':1,'y':2,'z':3}; m=r.material
        lines=['*HEADING','AI-GEL static FEA; units mm, N, MPa','*NODE']
        lines += [f'{i+1}, {p[0]:.9g}, {p[1]:.9g}, {p[2]:.9g}' for i,p in enumerate(points)]
        lines += ['*ELEMENT, TYPE=C3D4']
        lines += [f'{i+1}, '+', '.join(str(int(n)+1) for n in e[:4]) for i,e in enumerate(tets)]
        lines += ['*MATERIAL, NAME=MAT','*ELASTIC',f'{m.young_modulus_mpa}, {m.poisson_ratio}','*SOLID SECTION, ELSET=EALL, MATERIAL=MAT','*ELSET, ELSET=EALL']
        lines += self._chunked([i+1 for i in range(len(tets))])
        lines += ['*NSET, NSET=FIXED']
        lines += self._chunked(fixed)
        lines += ['*BOUNDARY','FIXED, 1, 3']
        for k,(load,nodes) in enumerate(loads):
            lines += [f'*NSET, NSET=LOAD{k}']
            lines += self._chunked(nodes)
            lines += ['*CLOAD',f'LOAD{k}, {axis[load.axis]}, {load.force_n/len(nodes):.10g}']
        lines += ['*STEP','*STATIC','*NODE FILE','U','*EL FILE','S','*NODE PRINT, NSET=FIXED','U','*EL PRINT, ELSET=EALL','S','*END STEP']
        path.write_text('\n'.join(lines)+'\n')
    @staticmethod
    def _parse_dat(path,r):
        text=path.read_text(errors='replace') if path.exists() else ''
        # EL PRINT, S emits: element, integration-point, S11, S22, S33, S12, S13, S23.
        # Calculate von Mises from every complete integration-point row, rather than using
        # a misleading maximum component stress.
        vm=[]; in_stress=False
        for line in text.splitlines():
            if 'stresses' in line.lower(): in_stress=True; continue
            if in_stress:
                vals=re.findall(r'[-+]?\d*\.?\d+(?:[Ee][-+]?\d+)?',line)
                if len(vals) >= 8:
                    s11,s22,s33,s12,s13,s23=map(float,vals[-6:])
                    vm.append((0.5*((s11-s22)**2+(s22-s33)**2+(s33-s11)**2)+3*(s12*s12+s13*s13+s23*s23))**0.5)
        maximum=max(vm,default=0.0)
        out={'solver':'CalculiX','status':'completed','max_von_mises_mpa':maximum,
             'stress_parse_note':'Computed from CalculiX EL PRINT stress tensor values; inspect static.frd in ParaView for field contours'}
        if r.material.yield_strength_mpa:
            out['safety_factor']=r.material.yield_strength_mpa/maximum if maximum else float('inf')
            out['meets_safety_target']=out['safety_factor'] >= r.safety_factor_target
        return out
