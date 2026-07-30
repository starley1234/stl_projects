CATALOG=[{'id':'nema17-42','type':'stepper_motor','name':'NEMA 17 42.3 mm','mount_hole_pitch_mm':31,'mount_hole_d_mm':3,'shaft_d_mm':5,'face_mm':42.3},{'id':'m3-socket','type':'fastener','name':'M3 socket-head screw','thread':'M3','clearance_d_mm':3.4},{'id':'608-2rs','type':'bearing','name':'608-2RS bearing','bore_mm':8,'od_mm':22,'width_mm':7}]
def search(q:str):
 q=q.lower();return [x for x in CATALOG if q in str(x).lower()]
def bom(items:list[dict]):
 return {'items':[{'part':x.get('name',x.get('id')),'quantity':x.get('quantity',1),'make_buy':x.get('make_buy','buy'),'source':x.get('source','local COTS catalog')} for x in items]}
