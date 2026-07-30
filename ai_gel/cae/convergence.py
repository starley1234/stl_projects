"""Mesh-convergence control: records a sequence of scalar results and checks relative stabilization."""
def assess(samples:list[dict],metric:str,tolerance:float=.05):
 vals=[x.get(metric) for x in samples if isinstance(x.get(metric),(float,int))]
 if len(vals)<3:return {'converged':False,'reason':'At least three mesh levels required','values':vals}
 change=abs(vals[-1]-vals[-2])/max(abs(vals[-1]),1e-12)
 return {'converged':change<=tolerance,'relative_change':change,'tolerance':tolerance,'values':vals,'metric':metric}
