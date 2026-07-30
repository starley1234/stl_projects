"""Analytical oracle for the AI-GEL CalculiX cantilever benchmark."""
def cantilever(length_mm, width_mm, height_mm, force_n, young_mpa):
 i=width_mm*height_mm**3/12
 return {'tip_displacement_mm':force_n*length_mm**3/(3*young_mpa*i),'max_bending_stress_mpa':6*force_n*length_mm/(width_mm*height_mm**2)}
if __name__=='__main__':print(cantilever(100,20,10,100,210000))
