"""Curated seed library of ontology part nodes.

Single source of truth for `POST /v1/ontology/seed` and for the deterministic
test LLM (tools/mock_llm.py) — seeds and mocks can never diverge. Every source
here is verified watertight by tests/test_ontology.py through the real CAD
engine; keep templates self-contained (no libs), mm units, 0.5 mm overlaps at
CSG joints.
"""
from __future__ import annotations

STANDOFF_SCAD = """// Cylindrical standoff/spacer, fully parametric (mm).
od = 8.0;    // outer diameter
id = 3.4;    // bore diameter (3.4 = M3 clearance)
h  = 10.0;   // height

difference() {
    cylinder(h=h, d=od, $fn=48);
    translate([0, 0, -1]) cylinder(h=h+2, d=id, $fn=48);
}
"""

WALL_BRACKET_SCAD = """// Wall-mount bracket with base plate, back wall and central gusset rib.
w      = 60;    // width
d      = 40;    // base depth
h      = 45;    // wall height
t      = 5;     // plate/wall/rib thickness
hole_d = 4.5;   // mounting hole diameter
rib    = true;  // central gusset rib
sp     = 0.15;  // hole inset as fraction of width

gusset = min(d - t, h - t) + 0.5;

difference() {
    union() {
        cube([w, d, t]);
        cube([w, t, h]);
        if (rib)
            translate([w/2 - t/2, t - 0.5, t - 0.5])
                cube([t, gusset, gusset]);
    }
    translate([w*sp,     d*0.55, -1]) cylinder(h=t+2, d=hole_d, $fn=32);
    translate([w*(1-sp), d*0.55, -1]) cylinder(h=t+2, d=hole_d, $fn=32);
    translate([w*sp,     -1, h*0.62]) rotate([-90,0,0]) cylinder(h=t+2, d=hole_d, $fn=32);
    translate([w*(1-sp), -1, h*0.62]) rotate([-90,0,0]) cylinder(h=t+2, d=hole_d, $fn=32);
}
"""

FLANGE_SCAD = """// Round flange with central bore and n bolt holes on a bolt circle.
d      = 60;   // outer diameter
bore   = 20;   // central bore (0 = solid)
t      = 4;    // thickness
hole_d = 5.5;  // bolt hole diameter
bcd    = 44;   // bolt circle diameter
nholes = 4;    // number of bolt holes

difference() {
    cylinder(h=t, d=d, $fn=72);
    if (bore > 0)
        translate([0, 0, -1]) cylinder(h=t+2, d=bore, $fn=64);
    for (i = [0:nholes-1])
        translate([bcd/2*cos(360*i/nholes), bcd/2*sin(360*i/nholes), -1])
            cylinder(h=t+2, d=hole_d, $fn=32);
}
"""

BUSHING_SCAD = """// Stepped bushing (sleeve with collar), fully parametric.
od1 = 12;   // body outer diameter
l1  = 10;   // body length
od2 = 18;   // collar outer diameter
l2  = 3;    // collar thickness
bore = 8;   // through bore

difference() {
    union() {
        cylinder(h=l1, d=od1, $fn=48);
        cylinder(h=l2, d=od2, $fn=48);
    }
    translate([0, 0, -1]) cylinder(h=l1+2, d=bore, $fn=48);
}
"""

CABLE_CLIP_SCAD = """// Screw-down cable clip: base plate + C-ring, cable inserts through top slot.
cable_d = 5;    // cable diameter
wall    = 2.0;  // ring wall thickness
base_w  = 18;   // base width (along cable)
base_t  = 3;    // base thickness
hole_d  = 4.5;  // mounting hole diameter

r = cable_d/2;
R = r + wall;
cz = base_t + R - 0.7;   // ring axis height (0.7 overlap into base)

difference() {
    union() {
        cube([base_w, 2*R + 8, base_t]);
        translate([-0.5, R + 4, cz]) rotate([0, 90, 0])
            cylinder(h=base_w+1, r=R, $fn=48);
    }
    // cable channel
    translate([-2, R + 4, cz]) rotate([0, 90, 0])
        cylinder(h=base_w+4, r=r, $fn=48);
    // top insertion slot
    translate([-2, R + 4 - r*0.55, cz]) cube([base_w+4, r*1.1, R+2]);
    // mounting holes outside the ring footprint
    translate([base_w/2, 1.2, -1])     cylinder(h=base_t+2, d=hole_d, $fn=32);
    translate([base_w/2, 2*R+6.8, -1]) cylinder(h=base_t+2, d=hole_d, $fn=32);
}
"""

PLATE_HOLES_SCAD = """// Flat plate with an n x m grid of through holes.
w      = 60;   // width
d      = 40;   // depth
t      = 3;    // thickness
nx     = 2;    // holes along width
ny     = 2;    // holes along depth
hole_d = 5;    // hole diameter
mx     = 10;   // edge margin, width direction
my     = 8;    // edge margin, depth direction

difference() {
    cube([w, d, t]);
    for (i = [0:nx-1], j = [0:ny-1])
        translate([nx > 1 ? mx + i*(w-2*mx)/(nx-1) : w/2,
                   ny > 1 ? my + j*(d-2*my)/(ny-1) : d/2, -1])
            cylinder(h=t+2, d=hole_d, $fn=32);
}
"""

NEMA17_MOUNT_SCAD = """// NEMA17 stepper face-mount plate: 4xM3 on 31 mm square + center bore.
w      = 50;    // plate width
h      = 60;    // plate height
t      = 4;     // thickness
sp     = 31.0;  // M3 hole spacing (NEMA17 standard)
hole_d = 3.4;   // M3 clearance
bore   = 24;    // center bore (pilot boss clearance)

difference() {
    cube([w, h, t]);
    translate([w/2, h/2, -1]) cylinder(h=t+2, d=bore, $fn=64);
    for (dx = [-sp/2, sp/2], dy = [-sp/2, sp/2])
        translate([w/2+dx, h/2+dy, -1]) cylinder(h=t+2, d=hole_d, $fn=32);
}
"""

SHAFT_COLLAR_SCAD = """// Shaft collar with radial set-screw (M4) hole; add tab with clearance.
od   = 16;  // outer diameter
id   = 8;   // shaft diameter
h    = 9;   // collar width
tab  = 4;   // set-screw tab extra thickness (radial)
screw_d = 4; // set screw nominal (M4)

difference() {
    union() {
        cylinder(h=h, d=od, $fn=48);
        translate([-tab/2, -od/2 - tab + 1.5, 0]) cube([tab, tab + 1.5, h]);
    }
    translate([0, 0, -1]) cylinder(h=h+2, d=id, $fn=48);
    translate([0, -od/2 - tab - 0.5, h/2]) rotate([-90, 0, 0])
        cylinder(h=od/2 + tab + 1, d=screw_d*0.85, $fn=32);  // tap-size hole
}
"""

SEED_PARTS: list[dict] = [
    {
        "name": "standoff",
        "category": "fasteners",
        "description": "Цилиндрическая дистанционная втулка/стойка (spacer) со сквозным отверстием; базовый узел для стоек плат и зазоров.",
        "engine": "openscad",
        "source": STANDOFF_SCAD,
        "tags": ["spacer", "втулка", "высота", "m3"],
        "parameters": [
            {"name": "od", "label": "Наружный диаметр", "default": 8.0, "min": 2, "max": 80},
            {"name": "id", "label": "Диаметр сквозного отверстия", "default": 3.4, "min": 1, "max": 60},
            {"name": "h", "label": "Высота", "default": 10.0, "min": 1, "max": 150},
        ],
    },
    {
        "name": "wall_bracket",
        "category": "brackets",
        "description": "Настенный Г-кронштейн с ребром и 4 отверстиями; типовой узел под нагрузку на болтах.",
        "engine": "openscad",
        "source": WALL_BRACKET_SCAD,
        "tags": ["bracket", "кронштейн", "стена", "ребро"],
        "parameters": [
            {"name": "w", "label": "Ширина", "default": 60.0, "min": 20, "max": 300},
            {"name": "d", "label": "Глубина основания", "default": 40.0, "min": 15, "max": 200},
            {"name": "h", "label": "Высота стенки", "default": 45.0, "min": 15, "max": 300},
            {"name": "t", "label": "Толщина", "default": 5.0, "min": 1.5, "max": 30},
            {"name": "hole_d", "label": "Диаметр отверстий", "default": 4.5, "min": 2, "max": 20},
            {"name": "rib", "label": "Ребро жёсткости", "default": True, "unit": "bool"},
            {"name": "sp", "label": "Отступ отверстий (доля ширины)", "unit": "frac", "default": 0.15, "min": 0.05, "max": 0.4},
        ],
    },
    {
        "name": "round_flange",
        "category": "flanges",
        "description": "Круглый фланец с центральным отверстием и N отверстиями на окружности (BCD); типовые соединения валов и крышек.",
        "engine": "openscad",
        "source": FLANGE_SCAD,
        "tags": ["flange", "фланец", "вал", "крышка"],
        "parameters": [
            {"name": "d", "label": "Наружный диаметр", "default": 60.0, "min": 10, "max": 300},
            {"name": "bore", "label": "Центральное отверстие", "default": 20.0, "min": 0, "max": 250},
            {"name": "t", "label": "Толщина", "default": 4.0, "min": 1.5, "max": 40},
            {"name": "hole_d", "label": "Диаметр болтовых отверстий", "default": 5.5, "min": 1.5, "max": 30},
            {"name": "bcd", "label": "Диаметр болтовой окружности", "default": 44.0, "min": 5, "max": 280},
            {"name": "nholes", "label": "Количество отверстий", "unit": "count", "default": 4, "min": 1, "max": 16, "role": "count"},
        ],
    },
    {
        "name": "stepped_bushing",
        "category": "fasteners",
        "description": "Ступенчатая втулка с буртиком и сквозным центральным отверстием; посадка подшипников и осей.",
        "engine": "openscad",
        "source": BUSHING_SCAD,
        "tags": ["bushing", "втулка", "ось", "буртик"],
        "parameters": [
            {"name": "od1", "label": "Диаметр тела", "default": 12.0, "min": 3, "max": 120},
            {"name": "l1", "label": "Длина тела", "default": 10.0, "min": 2, "max": 120},
            {"name": "od2", "label": "Диаметр буртика", "default": 18.0, "min": 4, "max": 160},
            {"name": "l2", "label": "Толщина буртика", "default": 3.0, "min": 1, "max": 40},
            {"name": "bore", "label": "Центральное отверстие", "default": 8.0, "min": 1, "max": 100},
        ],
    },
    {
        "name": "cable_clip",
        "category": "cable_management",
        "description": "Привинчиваемая клипса для кабеля: базовая пластина и С-образное кольцо со щелью сверху.",
        "engine": "openscad",
        "source": CABLE_CLIP_SCAD,
        "tags": ["clip", "клипса", "кабель", "провод"],
        "parameters": [
            {"name": "cable_d", "label": "Диаметр кабеля", "default": 5.0, "min": 2, "max": 30},
            {"name": "wall", "label": "Толщина стенки кольца", "default": 2.0, "min": 1, "max": 8},
            {"name": "base_w", "label": "Ширина основания", "default": 18.0, "min": 10, "max": 60},
            {"name": "base_t", "label": "Толщина основания", "default": 3.0, "min": 1.5, "max": 10},
            {"name": "hole_d", "label": "Диаметр крепёжных отверстий", "default": 4.5, "min": 2, "max": 12},
        ],
    },
    {
        "name": "hole_plate",
        "category": "plates",
        "description": "Плоская пластина с сеткой отверстий NxM и заданными кромками; переходные и монтажные пластины.",
        "engine": "openscad",
        "source": PLATE_HOLES_SCAD,
        "tags": ["plate", "пластина", "монтаж", "отверстия"],
        "parameters": [
            {"name": "w", "label": "Ширина", "default": 60.0, "min": 10, "max": 400},
            {"name": "d", "label": "Глубина", "default": 40.0, "min": 10, "max": 400},
            {"name": "t", "label": "Толщина", "default": 3.0, "min": 1, "max": 30},
            {"name": "nx", "label": "Отверстий по ширине", "unit": "count", "default": 2, "min": 1, "max": 12, "role": "count"},
            {"name": "ny", "label": "Отверстий по глубине", "unit": "count", "default": 2, "min": 1, "max": 12, "role": "count"},
            {"name": "hole_d", "label": "Диаметр отверстий", "default": 5.0, "min": 1.5, "max": 60},
            {"name": "mx", "label": "Кромка по ширине", "default": 10.0, "min": 1, "max": 100},
            {"name": "my", "label": "Кромка по глубине", "default": 8.0, "min": 1, "max": 100},
        ],
    },
    {
        "name": "nema17_mount",
        "category": "plates",
        "description": "Крепёжная пластина шагового мотора NEMA17: 4xM3 на квадрате 31 мм, центральное отверстие Ø24.",
        "engine": "openscad",
        "source": NEMA17_MOUNT_SCAD,
        "tags": ["nema17", "мотор", "пластина", "шаговый"],
        "parameters": [
            {"name": "w", "label": "Ширина пластины", "default": 50.0, "min": 42, "max": 200},
            {"name": "h", "label": "Высота пластины", "default": 60.0, "min": 42, "max": 200},
            {"name": "t", "label": "Толщина", "default": 4.0, "min": 2, "max": 20},
            {"name": "hole_d", "label": "Диаметр отверстий M3", "default": 3.4, "min": 2.5, "max": 8},
            {"name": "bore", "label": "Центральное отверстие", "default": 24.0, "min": 5, "max": 60},
        ],
    },
    {
        "name": "shaft_collar",
        "category": "fasteners",
        "description": "Хомут-стопор на вал (shaft collar) с выступом под установочный винт M4.",
        "engine": "openscad",
        "source": SHAFT_COLLAR_SCAD,
        "tags": ["collar", "стопор", "вал", "винт"],
        "parameters": [
            {"name": "od", "label": "Наружный диаметр", "default": 16.0, "min": 6, "max": 80},
            {"name": "id", "label": "Диаметр вала", "default": 8.0, "min": 2, "max": 60},
            {"name": "h", "label": "Ширина обоймы", "default": 9.0, "min": 3, "max": 40},
            {"name": "screw_d", "label": "Номинал винта", "default": 4.0, "min": 2, "max": 10},
        ],
    },
]
