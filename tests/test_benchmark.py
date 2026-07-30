from importlib.util import spec_from_file_location,module_from_spec
spec=spec_from_file_location('cantilever','benchmarks/cantilever/check.py');m=module_from_spec(spec);spec.loader.exec_module(m)
def test_cantilever_analytic_oracle():
 r=m.cantilever(100,20,10,100,210000)
 assert round(r['tip_displacement_mm'],8)==round(0.095238095238,8)
 assert round(r['max_bending_stress_mpa'],6)==30.0
