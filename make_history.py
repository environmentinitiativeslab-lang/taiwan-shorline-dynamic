"""Build the static transect-history bundle from the annual Cigu exports."""
import csv, json, re
from pathlib import Path
import numpy as np
from pipeline import TRANS, PIXEL, TO_M, TO_W
base=Path('docs')
scene={int(s['year']):s for s in csv.DictReader((base/'annual_scene_inventory.csv').open())}
start=min(y for y,s in scene.items() if s['status']=='observed')
years=sorted(scene)
pts={}
geo=json.loads((base/'shorelines.geojson').read_text())
for f in geo['features']:
    if f['properties']['year']!=start: continue
    for lon,lat in f['geometry']['coordinates']:
        x,y=TO_M.transform(lon,lat)
        r=round((TRANS.f-y)/PIXEL-.5)
        if r>=5 and (r-5)%round(100/PIXEL)==0:
            pts[str(r)]={'lon':round(lon,7),'lat':round(lat,7),'years':{str(start):{'value':0.0,'status':'Baseline crossing'}}}
for f in json.loads((base/'transects.geojson').read_text())['features']:
    a=f['properties']
    if a['comparison']!='vs_baseline':continue
    r=str(a['transect'])
    (x1,y1),(x2,y2)=map(lambda q:TO_M.transform(*q),f['geometry']['coordinates'])
    # Both exported pair-line ends extend equally from the early and late crossings.
    # NSM = early_easting - late_easting, as positive means seaward on this west coast.
    lon,lat=TO_W.transform((x1+x2+float(a['nsm_m']))/2,(y1+y2)/2)
    if r not in pts:pts[r]={'lon':round(lon,7),'lat':round(lat,7),'years':{str(start):{'value':0.0,'status':'Baseline crossing'}}}
    elif abs(pts[r]['lon']-lon)>1e-5 or abs(pts[r]['lat']-lat)>1e-5: raise ValueError(f'Mismatched coordinate {r}')
raw_valid=0
for row in csv.DictReader((base/'transects.csv').open()):
    if row['comparison']!='vs_baseline': continue
    tid=str(row['transect'])
    if tid not in pts: raise ValueError(f'Baseline point missing: {tid}')
    y=str(row['late_year'])
    pts[tid]['years'][y]={'value':float(row['nsm_m']),'status':'Retained apparent displacement'}
    raw_valid+=1
for row in csv.DictReader((base/'transect_qc.csv').open()):
    if row['comparison']!='vs_baseline':continue
    tid=str(row['transect']); y=str(row['late_year'])
    if tid in pts and y not in pts[tid]['years']:pts[tid]['years'][y]={'value':None,'status':row['reason']}
for p in pts.values():
    for y in years:
        k=str(y); d=scene[y]
        if k not in p['years']:p['years'][k]={'value':None,'status':('No qualifying scene' if not d['date_utc'] else 'No retained crossing')}
    if len(p['years'])!=len(years): raise RuntimeError('unexpected year')
j={'baseline':start,'years':years,'dates':{y:scene[y]['date_utc'][:10] or None for y in years},'transects':dict(sorted(pts.items(),key=lambda i:int(i[0]))),'maxDistanceM':300}
(base/'transect-history-data.js').write_text('window.CIGU_HISTORY = '+json.dumps(j,ensure_ascii=True,allow_nan=False,separators=(',',':'))+';\n')
print(len(pts),'baseline anchors',raw_valid,'retained baseline offsets; years',years)
# Inject once, without modifying Folium data or the year slider.
p=base/'index.html'; s=p.read_text()
if 'data-map=' in s and 'transect-history.js' in s:
    print('HTML already enhanced; updated the history data only.')
    raise SystemExit(0)
s=s.replace('<meta http-equiv="content-type"', '<title>Taiwan Shorline Dynamic</title>\n    <meta name="description" content="Explore annual Sentinel-1 waterlines and transect histories in Cigu, Taiwan.">\n    <meta http-equiv="content-type"',1)
s=s.replace('<h1>Cigu annual shoreline explorer</h1>','<h1>Taiwan Shorline Dynamic</h1><p style="font-weight:600">Cigu, Tainan · Annual observations, 2015–2026</p>',1)
s=s.replace('Show shift transects</label>','Show shift transects</label><p id="cg-history-hint">Tap near the coastline to see a location history.</p>',1)
s=s.replace('</head>','<link rel="stylesheet" href="transect-history.css">\n</head>',1)
marker=re.search(r'\bvar (map_[a-f0-9]+) = L\.map\(',s)
assert marker, 'Folium map not found'
s=s.replace('</html>', '<script src="transect-history-data.js"></script>\n<script src="transect-history.js" data-map="'+marker.group(1)+'"></script>\n</html>',1)
p.write_text(s)
