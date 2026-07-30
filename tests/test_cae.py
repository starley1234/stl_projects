import numpy as np
from ai_gel.cae.calculix import StaticFeaAdapter
from ai_gel.cae.schemas import FixedSupport, ForceLoad

def test_plane_node_selection():
    points=np.array([[0,0,0],[1,0,0],[1,1,2],[0,1,2]],float)
    assert StaticFeaAdapter._select_nodes(points,[FixedSupport(name='b',axis='z',value_mm=0)]) == [1,2]
    loads=StaticFeaAdapter._select_load_nodes(points,[ForceLoad(name='f',axis='z',value_mm=2,force_n=-10)])
    assert loads[0][1] == [3,4]

def test_von_mises_parser(tmp_path):
    f=tmp_path/'x.dat';f.write_text(' stresses\n 1 1 100 0 0 0 0 0\n')
    req=type('R',(),{'material':type('M',(),{'yield_strength_mpa':200})(),'safety_factor_target':1.5})()
    r=StaticFeaAdapter._parse_dat(f,req)
    assert r['max_von_mises_mpa']==100 and r['safety_factor']==2
