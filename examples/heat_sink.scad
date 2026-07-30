// Parametric model submitted through POST /v1/jobs
base = 60; depth = 40; base_t = 4;
fin_t = 2; fin_h = 25; fin_count = 12;
difference() {
  union() {
    cube([base, depth, base_t]);
    for (i=[0:fin_count-1]) translate([4+i*(base-8-fin_t)/(fin_count-1), 2, base_t]) cube([fin_t, depth-4, fin_h]);
  }
  for (x=[10:20:50]) for (y=[10:20:30]) translate([x,y,-1]) cylinder(h=base_t+2,d=3.4,$fn=24);
}
