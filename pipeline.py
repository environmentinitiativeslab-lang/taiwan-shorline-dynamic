# %% Imports, scope, and input discovery
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.parse import urlencode,urlsplit
import json, csv, math, base64, html, re, os, warnings
from datetime import datetime
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Thread
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import numpy as np
import rasterio as rio
from rasterio.transform import from_origin, rowcol, xy, array_bounds
from rasterio.warp import transform_bounds, reproject, Resampling, calculate_default_transform
from rasterio.vrt import WarpedVRT
from scipy import ndimage as ndi
from skimage.filters import threshold_otsu
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from shapely.geometry import LineString, Point, box, shape, mapping
from shapely.ops import transform as geom_transform
from pyproj import Transformer
import folium

AOI=(120.028,23.10,120.10,23.17)
CRS='EPSG:3826'
PIXEL=10
ECEF='EPSG:4326'
PC='https://planetarycomputer.microsoft.com'
ITEM_IDS=('S1A_IW_GRDH_1SDV_20240621T215300_20240621T215325_054427_069F5F_rtc',
          'S1A_IW_GRDH_1SDV_20250628T215251_20250628T215316_059852_076F11_rtc')
TO_M=Transformer.from_crs(ECEF,CRS,always_xy=True)
TO_W=Transformer.from_crs(CRS,ECEF,always_xy=True)
WB,SB,EB,NB=transform_bounds(ECEF,CRS,*AOI)
X0=math.floor(WB/PIXEL)*PIXEL; Y0=math.ceil(NB/PIXEL)*PIXEL
WIDTH=math.ceil((EB-X0)/PIXEL); HEIGHT=math.ceil((Y0-SB)/PIXEL)
TRANS=from_origin(X0,Y0,PIXEL,PIXEL)
CERT=os.environ.get('SSL_CERT_FILE')
RIO_OPTIONS={'GDAL_DISABLE_READDIR_ON_OPEN':'EMPTY_DIR','GDAL_HTTP_TIMEOUT':'40','GDAL_HTTP_MAX_RETRY':'1'}
if CERT: RIO_OPTIONS['CPL_CURL_CA_BUNDLE']=CERT
NODATA=-9999.0

def read_json(url):
    with urlopen(url,timeout=40) as req: return json.load(req)

@lru_cache(maxsize=8)
def sas(storage,container):
    return read_json(f'{PC}/api/sas/v1/token/{storage}/{container}')['token'].lstrip('?')
def sign_blob(url):
    u=urlsplit(url)
    if u.scheme!='https' or not u.hostname or not u.hostname.endswith('.blob.core.windows.net'):
        raise ValueError('Expected a Planetary Computer Azure HTTPS asset.')
    return url.split('?')[0]+'?'+sas(u.hostname.split('.')[0],u.path.split('/')[1])

def item(item_id):
    return read_json(f'{PC}/api/stac/v1/collections/sentinel-1-rtc/items/{item_id}')

@contextmanager
def local_range_bridge(upstream):
    # A loopback bridge for environments whose GDAL cannot use the host TLS trust.
    # Always verifies upstream HTTPS using Python's trusted CA configuration.
    # Only one predefined Planetary Computer asset, no forwarded user URLs.
    class Bridge(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_HEAD(self): self.serve(True)
        def do_GET(self): self.serve(False)
        def serve(self, head):
            if self.path!='/asset.tiff': self.send_error(404); return
            headers={'Accept-Encoding':'identity'}
            range_=self.headers.get('Range')
            if not head and (not range_ or ',' in range_):
                self.send_error(416); return
            if range_: headers['Range']=range_
            try:
                with urlopen(Request(upstream,headers=headers,method='HEAD' if head else 'GET'),timeout=50) as r:
                    n=r.headers.get('Content-Length')
                    if not head and (r.status!=206 or not n or int(n)>16_000_000):
                        self.send_error(502); return
                    data=r.read() if not head else b''
                    self.send_response(r.status)
                    for k in ('Content-Length','Content-Range','Accept-Ranges','Content-Type'):
                        if r.headers.get(k): self.send_header(k,r.headers[k])
                    self.end_headers()
                    if not head: self.wfile.write(data)
            except Exception:
                try: self.send_error(502)
                except Exception: pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Bridge)
    task=Thread(target=server.serve_forever,daemon=True);task.start()
    try: yield f'http://127.0.0.1:{server.server_port}/asset.tiff'
    finally: server.shutdown();server.server_close();task.join()

def get_local_band(path_or_href,mode,cache=None):
    if cache is not None and cache.is_file():
        with rio.open(cache) as f:
            if f.shape!=(HEIGHT,WIDTH) or f.transform!=TRANS or f.crs.to_string()!=CRS:
                raise ValueError('Cache grid differs; use a new cache directory.')
            return f.read(1,masked=True).filled(np.nan)
    try:
        with rio.Env(**RIO_OPTIONS),rio.open(str(path_or_href)) as f:
            if not f.crs: raise ValueError('Raster lacks CRS.')
            with WarpedVRT(f,crs=CRS,transform=TRANS,width=WIDTH,height=HEIGHT,
                           nodata=NODATA,dtype='float32',
                           resampling=Resampling.bilinear if mode=='linear' else Resampling.nearest) as v:
                out=v.read(1,masked=True).filled(np.nan)
    except rio.errors.RasterioIOError as e:
        raise RuntimeError('Could not read the input raster. Check file, connectivity, and permissions.') from None
    if mode=='linear':
        with np.errstate(invalid='ignore',divide='ignore'):
            out=np.where(out>0,10*np.log10(out),np.nan)
    elif mode!='db':
        raise ValueError('Provide calibrated linear power or calibrated dB; raw amplitudes are not read.')
    valid=np.isfinite(out).mean()
    if valid<.3: raise ValueError(f'Only {valid:.1%} valid on the Cigu grid: check coverage and nodata.')
    if cache is not None:
        cache.parent.mkdir(parents=True,exist_ok=True)
        with rio.open(cache,'w',driver='GTiff',width=WIDTH,height=HEIGHT,count=1,
                      dtype='float32',crs=CRS,transform=TRANS,nodata=NODATA,compress='deflate') as f:
            f.write(np.where(np.isfinite(out),out,NODATA).astype('float32'),1)
    return out

def get_sentinel(item_id,cache_dir):
    j=item(item_id); p=j['properties']
    if not {'VV','VH'}.issubset(p.get('sar:polarizations',[])):
        raise ValueError('Sentinel-1 scene must have VV and VH.')
    def band(k):
        cache=cache_dir/f'{item_id}_{k}_db.tif'
        u=j['assets'][k]['href']
        if cache.is_file(): return get_local_band(u,'linear',cache)
        signed=sign_blob(u)
        if not os.environ.get('SHORE_PYTHON_RANGE'):
            try: return get_local_band(signed,'linear',cache)
            except RuntimeError: pass
        with local_range_bridge(signed) as loopback:
            return get_local_band(loopback,'linear',cache)
    b={k:band(k) for k in ['vv','vh']}
    return dict(sensor='Sentinel-1A',id=j['id'],date=p['datetime'],pair_key=f"{p['sat:orbit_state']}-{p['sat:relative_orbit']}",
                coefficient='gamma0',bands=b,source=f'{PC}/dataset/sentinel-1-rtc',
                share_ok=True)

def get_iceye(spec):
    # Calibrate and geocode any raw GRD upstream per the delivered product metadata.
    needed={'path','scene_id','timestamp_utc','units','coefficient','polarization'}
    if not needed<=spec.keys(): raise ValueError(f'ICEYE needs {sorted(needed)}')
    if spec['polarization'].upper()!='VV': raise ValueError('This prototype supports ICEYE VV only.')
    if spec['coefficient'].lower() not in ('sigma0','gamma0'): raise ValueError('Specify sigma0 or gamma0.')
    if spec['units'] not in ('linear','db'): raise ValueError('Provide calibrated linear power or dB.')
    when=parse_time(spec['timestamp_utc'])
    if not Path(spec['path']).is_file(): raise ValueError('ICEYE local GeoTIFF is missing.')
    return dict(sensor='ICEYE',id=spec['scene_id'],date=when.isoformat(),pair_key=spec.get('pair_key'),
                coefficient=spec['coefficient'].lower(),bands={'vv':get_local_band(spec['path'],spec['units'])},
                share_ok=False,source='ICEYE scene provided by user')

def parse_time(s):
    result=datetime.fromisoformat(s.replace('Z','+00:00'))
    if result.utcoffset() is None: raise ValueError('An explicit UTC offset is required.')
    return result
# %% Backscatter, polarization, and segmentation
def features(scene):
    data=dict(scene['bands'])
    if 'vh' in data: data['vh_over_vv']=data['vh']-data['vv']
    return data

def smooth(data):
    # Preserve missing-data masks instead of treating missing cells as sea.
    valid=np.isfinite(data)
    vals=np.where(valid,data,0.0)
    den=ndi.gaussian_filter(valid.astype(float),sigma=.85)
    num=ndi.gaussian_filter(vals.astype(float),sigma=.85)
    return np.divide(num,den,out=np.full(data.shape,np.nan),where=valid&(den>.4))

def detect_ocean(data,threshold_override=None):
    sig=smooth(data)
    valid=np.isfinite(sig)
    if valid.sum()<100: raise ValueError('Too few valid pixels.')
    v=sig[valid]; q0,q1=np.quantile(v,[.02,.98])
    if not q1>q0: raise ValueError('No contrast in selected band.')
    t=float(threshold_otsu(np.clip(v,q0,q1))) if threshold_override is None else float(threshold_override)
    # Coastal ocean is to the west at Cigu. Use connected components that reach the western seed strip.
    water=(sig<t)&valid
    opened=ndi.binary_opening(water,iterations=1)
    water=ndi.binary_closing(opened,iterations=2)&valid
    labels,n=ndi.label(water)
    seed=np.unique(labels[:,2:12]);seed=seed[seed>0]
    if seed.size==0: raise ValueError('No water component touched the seeded west edge.')
    counts=np.bincount(labels.ravel())
    ocean=labels==seed[np.argmax(counts[seed])]
    return sig,ocean,t

def crossings(ocean,known):
    # First stable ocean-to-land edge after an ocean run. Skip gaps and the north/south borders.
    out=np.full(HEIGHT,np.nan)
    tran_rows=range(3,HEIGHT-3)
    for r in tran_rows:
        mask=ocean[r]; good=known[r]
        ix=np.flatnonzero(mask[:-1]&~mask[1:])+1
        for x in ix:
            if x<18 or x+4>=WIDTH: continue
            if mask[x-6:x].all() and not mask[x:x+4].any() and good[x-6:x+4].all():
                out[r]=TRANS.c+x*PIXEL
                break
    return out

def screen_crossings(xs, span=35, tolerance_m=160):
    # A local seaward-quartile corridor rejects inland excursions where
    # connectivity jumps through an inlet. Flag and retain the raw QA rows.
    out=xs.copy()
    for r,v in enumerate(xs):
        if not np.isfinite(v): continue
        peers=xs[max(0,r-span):min(HEIGHT,r+span+1)]
        peers=peers[np.isfinite(peers)]
        if len(peers)<max(10,span//2) or v>np.quantile(peers,.28)+tolerance_m:
            out[r]=np.nan
    return out

def line_parts(xs):
    good=np.isfinite(xs)
    runs=np.split(np.flatnonzero(good),np.where(np.diff(np.flatnonzero(good))!=1)[0]+1)
    return [LineString([(float(xs[r]),TRANS.f-(r+.5)*PIXEL) for r in run]) for run in runs if len(run)>=4]

def gj(g,props):
    return {'type':'Feature','geometry':mapping(geom_transform(TO_W.transform,g)),'properties':props}
def fc(x): return {'type':'FeatureCollection','features':x}
def write_json(path,data): path.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')

def run_scene(s,overrides):
    f=features(s); signal,ocean,t=detect_ocean(f['vv'],overrides.get(s['id']))
    raw=crossings(ocean,np.isfinite(signal))
    return dict(s,feature=f,signal=signal,ocean=ocean,threshold=t,xs_raw=raw,xs=screen_crossings(raw))

def read_validation(path):
    if not path: return []
    rows=[]
    for z in json.loads(Path(path).read_text())['features']:
        p=z.get('properties',{}); g=z.get('geometry',{})
        if g.get('type')!='Point' or p.get('label') not in ('water','land'): continue
        x,y=TO_M.transform(*g['coordinates'][:2]); r,c=rowcol(TRANS,x,y)
        if 0<=r<HEIGHT and 0<=c<WIDTH: rows.append((p.get('scene_id'),p['label'],r,c))
    return rows

def evaluate(scene,points):
    rows=[]
    for k,f in scene['feature'].items():
        if k=='vh_over_vv':
            # The ratio's sea/land direction is site dependent; chart it and skip automatic classification.
            continue
        try: sig,_,threshold=detect_ocean(f,scene['threshold'] if k=='vv' else None)
        except ValueError: continue
        val=[(name,bool(sig[r,c]<threshold)) for s,name,r,c in points if s==scene['id'] and np.isfinite(sig[r,c])]
        if not val: continue
        tp=sum(a=='water' and b for a,b in val);fp=sum(a=='land' and b for a,b in val);fn=sum(a=='water' and not b for a,b in val)
        if len({a for a,b in val})<2: continue
        rows.append(dict(scene_id=scene['id'],feature=k,n=len(val),n_water=sum(a=='water' for a,b in val),threshold_db=threshold,
                         f1_water=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,
                         iou_water=tp/(tp+fp+fn) if tp+fp+fn else None))
    return rows

def export_diagnostics(scenes,out):
    # Shared scales for each feature across the Sentinel pair.
    keys=['vv','vh','vh_over_vv']
    fig,axs=plt.subplots(len(scenes),3,figsize=(11,3.4*len(scenes)),squeeze=False,layout='constrained')
    for y,s in enumerate(scenes):
        for x,k in enumerate(keys):
            a=axs[y,x]; z=s['feature'].get(k)
            if z is None: a.axis('off'); continue
            if k=='vh_over_vv': rng=(-22,9); ttl='VH/VV (dB)'; cmap='RdBu_r'
            else: rng=(-34,0); ttl=k.upper()+' (dB)'; cmap='gray'
            im=a.imshow(z,origin='upper',vmin=rng[0],vmax=rng[1],cmap=cmap)
            a.set_title(f"{s['sensor']} {s['date'][:10]} | {ttl}",fontsize=11);a.set_axis_off();fig.colorbar(im,ax=a,shrink=.7)
    fig.savefig(out/'backscatter.png',dpi=130,bbox_inches='tight');plt.close(fig)
    fig,axs=plt.subplots(len(scenes),3,figsize=(11,2.8*len(scenes)),squeeze=False,layout='constrained')
    for y,s in enumerate(scenes):
        for x,k in enumerate(keys):
            a=axs[y,x]; z=s['feature'].get(k)
            if z is None: a.axis('off'); continue
            # These are whole-AOI distributions, not class validation.
            vals=z[np.isfinite(z)]; a.hist(vals,bins=75,color='#168c82',histtype='stepfilled',alpha=.83,density=True)
            if k=='vv': a.axvline(s['threshold'],color='#b64d33',label='VV threshold');a.legend(fontsize=7)
            a.set(title=f"{s['date'][:10]} · {k.upper()} (dB)",ylabel='Density');a.tick_params(labelsize=7)
    fig.savefig(out/'distributions.png',dpi=130,bbox_inches='tight');plt.close(fig)
# %% Alongshore change and single-file web map
def make_pair(early,late,epoch_uncertainty=None):
    # With no justified uncertainty for each epoch, never classify apparent shifts as erosion/accretion.
    e=early['xs']; l=late['xs']; audit=[]
    days=(parse_time(late['date'])-parse_time(early['date'])).total_seconds()/86400
    if days<=0: raise ValueError('Scenes must be in temporal order.')
    if epoch_uncertainty is not None:
        e0,e1=map(float,epoch_uncertainty)
        if not 0<e0<1e4 or not 0<e1<1e4: raise ValueError('Enter positive positional uncertainties in metres.')
        u=math.hypot(e0,e1)
    else: u=None
    result=[]
    for r in range(5,HEIGHT-5,round(100/PIXEL)):
        y=TRANS.f-(r+.5)*PIXEL
        re0,rl0=early['xs_raw'][r],late['xs_raw'][r]
        reason=None
        if not (np.isfinite(re0) and np.isfinite(rl0)): reason='No stable paired crossing'
        elif not (np.isfinite(e[r]) and np.isfinite(l[r])): reason='Inlet or inland excursion screen'
        elif abs(e[r]-l[r])>200: reason='Large apparent offset: requires manual review'
        if reason:
            audit.append(dict(transect=r,reason=reason,raw_offset_m=round(float(re0-rl0),2) if np.isfinite(re0) and np.isfinite(rl0) else ''))
            continue
        # Positive means seaward; at this coast seaward means west.
        nsm=float(e[r]-l[r])
        lo=min(e[r],l[r])-35;hi=max(e[r],l[r])+35
        state='Not assessed' if u is None else ('Unresolved' if abs(nsm)<=u else ('Seaward' if nsm>0 else 'Landward'))
        result.append(gj(LineString([(lo,y),(hi,y)]),dict(transect=r,early_utc=early['date'],late_utc=late['date'],
                      nsm_m=round(nsm,2),epr_m_per_year=round(nsm/(days/365.2425),2),status=state,
                      combined_uncertainty_m=round(u,2) if u is not None else None)))
    return result,audit

def raster_context(s,out):
    x1=TRANS.c+WIDTH*PIXEL;y1=TRANS.f-HEIGHT*PIXEL
    t,w,h=calculate_default_transform(CRS,'EPSG:3857',WIDTH,HEIGHT,*[TRANS.c,y1,x1,TRANS.f])
    # Georeference the embedded image in the web map projection.
    dst=np.full((h,w),np.nan,dtype=np.float32)
    reproject(s['bands']['vv'].astype('float32'),dst,src_transform=TRANS,src_crs=CRS,src_nodata=np.nan,
              dst_transform=t,dst_crs='EPSG:3857',dst_nodata=np.nan,resampling=Resampling.nearest)
    path=out/'sentinel_vv_context.png'
    plt.imsave(path,dst,cmap='gray',vmin=-27,vmax=-6)
    w0,s0,e0,n0=transform_bounds('EPSG:3857',ECEF,*array_bounds(h,w,t))
    return path,[[s0,w0],[n0,e0]]

def embedded_png(path):
    return 'data:image/png;base64,'+base64.b64encode(path.read_bytes()).decode()

def make_map(scenes,lines,changes,out,synthetic=False,iceye_in_private_run=False):
    m=folium.Map(location=[23.138,120.067],zoom_start=13,tiles=None,control_scale=True,prefer_canvas=True)
    folium.TileLayer('OpenStreetMap',overlay=False,show=False).add_to(m)
    raster,bounds=raster_context(scenes[0],out)
    folium.raster_layers.ImageOverlay(image=str(raster),bounds=bounds,name=('Synthetic VV backdrop' if synthetic else 'Sentinel-1 VV backdrop (early)'),opacity=.9,interactive=False,zindex=1,show=True).add_to(m)
    m.fit_bounds([[AOI[1],AOI[0]],[AOI[3],AOI[2]]])
    folium.Rectangle([[AOI[1],AOI[0]],[AOI[3],AOI[2]]],color='#646c74',weight=1,fill=False,tooltip='Analysis AOI').add_to(m)
    palette=['#006bc4','#ee6633','#7d50a3','#a4795a']
    raw='Synthetic fixture. No observations or measured change.' if synthetic else 'Sentinel-1 RTC observations. Waterline movement is provisional. Inlet and large-offset transects are screened for review. Tides and positional accuracy are unverified.'
    for i,ss in enumerate(scenes):
        ls=[z for z in lines if z['properties']['scene_id']==ss['id']]
        tag=f"{ss['sensor']} {ss['date'][:10]}"
        if ls: folium.GeoJson(fc(ls),name=tag,style_function=lambda _,p=palette[i%len(palette)]:dict(color=p,weight=3),
                             tooltip=folium.GeoJsonTooltip(fields=['sensor','date_utc'])).add_to(m)
    if changes:
        statuscolor={'Not assessed':'#756895','Unresolved':'#666666','Seaward':'#00776f','Landward':'#9e321b'}
        folium.GeoJson(fc(changes),name='Apparent shift transects',
          style_function=lambda f:{'color':statuscolor[f['properties']['status']],'weight':2,'opacity':.78},
          tooltip=folium.GeoJsonTooltip(fields=['transect','nsm_m','epr_m_per_year','status'],
                                       aliases=['Transect','Apparent NSM (m)','Interval EPR (m/yr)','Uncertainty'])).add_to(m)
    folium.LayerControl(collapsed=False,position='topright').add_to(m)
    ice='ICEYE processed privately and omitted from this shareable HTML.' if iceye_in_private_run else 'No ICEYE observation in this demo.'
    diag=out/'backscatter.png'; dist=out/'distributions.png'
    details=f"""<section id="brief" style="position:fixed;z-index:998;left:16px;bottom:23px;width:min(330px,calc(100vw - 32px));max-height:52vh;overflow:auto;background:white;padding:14px;border-radius:12px;box-shadow:0 2px 18px #0003;color:#142729;font:14px Arial,sans-serif">
    <strong style="font-size:18px">Cigu shoreline explorer</strong><p>{raw} {ice}</p>
    <div style="margin-bottom:8px"><b style="color:#006bc4">Blue</b> earlier &nbsp; <b style="color:#ee6633">Orange</b> later &nbsp; <b style="color:#756895">Purple</b> shifts without verified uncertainty</div>
    <details><summary>Backscatter and polarization</summary><p>VV, VH and VH/VV. The histogram describes the AOI, not validation samples.</p>
    <img alt="Backscatter maps" style="width:100%" src="{embedded_png(diag)}"><img alt="Backscatter histograms" style="width:100%" src="{embedded_png(dist)}"></details>
    <p style="margin-bottom:0"><a href="https://planetarycomputer.microsoft.com/dataset/sentinel-1-rtc" rel="noopener">Modified Copernicus Sentinel data, via Planetary Computer</a> · <a href="shorelines.geojson">GeoJSON</a> · <a href="transects.csv">Transects CSV</a> · <a href="transect_qc.csv">Screened transects</a></p></section>"""
    m.get_root().html.add_child(folium.Element(details));m.save(out/'index.html')

def fixture():
    y,x=np.indices((HEIGHT,WIDTH))
    rnd=np.random.default_rng(42)
    def epoch(dt,dx):
        edge=300+35*np.sin(y/65)+dx
        land=x>=edge
        vv=np.where(land,-10,-23)+rnd.normal(0,1.4,x.shape)
        vh=np.where(land,-18,-32)+rnd.normal(0,1.6,x.shape)
        return dict(sensor='Sentinel-1 fixture',id='FIXTURE_'+dt[:10],date=dt,pair_key='fixture',coefficient='synthetic',
                    bands={'vv':vv,'vh':vh},source='Synthetic fixture',share_ok=True)
    return [epoch('2024-06-21T00:00:00Z',0),epoch('2025-06-28T00:00:00Z',-6)]

def run(*,output='docs',cache='shore_cache',iceye_specs=(),threshold_overrides=None,
        validation_path=None,epoch_uncertainty=None,synthetic=False):
    out=Path(output);out.mkdir(parents=True,exist_ok=True)
    threshold_overrides=threshold_overrides or {}
    s1=fixture() if synthetic else [get_sentinel(i,Path(cache)) for i in ITEM_IDS]
    if s1[0]['pair_key']!=s1[1]['pair_key']: raise ValueError('The Sentinel-1 repeats must use matching pass and track.')
    if synthetic and iceye_specs: raise ValueError('Never mix real ICEYE data with a Sentinel-1 fixture.')
    ice=[get_iceye(z) for z in iceye_specs]
    scenes=[run_scene(s,threshold_overrides) for s in s1+ice]
    observations=[]
    for s in scenes:
        for g in line_parts(s['xs']):
            observations.append(gj(g,{'sensor':s['sensor'],'date_utc':s['date'],'scene_id':s['id'],'vv_threshold_db':round(s['threshold'],2)}))
    safe_ids={s['id'] for s in scenes if s['share_ok']}
    lines=[l for l in observations if l['properties']['scene_id'] in safe_ids]
    changes,audit=make_pair(scenes[0],scenes[1],epoch_uncertainty)
    write_json(out/'shorelines.geojson',fc(lines));write_json(out/'transects.geojson',fc(changes))
    fields=['transect','early_utc','late_utc','nsm_m','epr_m_per_year','status','combined_uncertainty_m']
    with (out/'transects.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows([g['properties'] for g in changes])
    with (out/'transect_qc.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['transect','reason','raw_offset_m']);w.writeheader();w.writerows(audit)
    public=[s for s in scenes if s['share_ok']]
    export_diagnostics(public,out)
    manifest={'mode':'synthetic_fixture' if synthetic else 'observed_Sentinel-1_RTC','aoi_wgs84':AOI,'analysis_crs':CRS,'grid_m':PIXEL,
              'shareable_scenes':[dict(sensor=s['sensor'],scene_id=s['id'],acquired_utc=s['date'],coefficient=s['coefficient'],
                                        track=s['pair_key'],valid_vv_fraction=round(float(np.isfinite(s['bands']['vv']).mean()),4),
                                        vv_threshold_db=round(s['threshold'],2),source=s['source']) for s in public],
              'transects':len(changes),'screened_transects':len(audit),'screen_note':'The 200 m threshold triggers manual review, not a physical bound. Inlet-like inland excursions are also flagged.','validated':False,'tide_checked':False,
              'warning':'Instantaneous SAR waterlines only. No verified tide normalization or positional accuracy.',
              'sentinel_credit':'Contains modified Copernicus Sentinel data (2024, 2025), Sentinel-1 RTC via Microsoft Planetary Computer.'}
    write_json(out/'manifest.json',manifest)
    (out/'.nojekyll').touch()
    make_map(public,lines,changes,out,synthetic=synthetic,iceye_in_private_run=bool(ice))
    if ice or validation_path:
        private=out.parent/'private_results';private.mkdir(exist_ok=True)
        write_json(private/'shorelines_all.geojson',fc(observations))
        export_diagnostics(scenes,private)
        write_json(private/'held_out_metrics.json',[m for s in scenes for m in evaluate(s,read_validation(validation_path))])
        # Match only the nearest Sentinel date and report the gap. Do not mix sensors in NSM.
        offsets=[]
        for s in scenes[len(s1):]:
            ref=min(scenes[:len(s1)],key=lambda q:abs((parse_time(s['date'])-parse_time(q['date'])).total_seconds()))
            hours=abs((parse_time(s['date'])-parse_time(ref['date'])).total_seconds())/3600
            z=s['xs'][5:-5:10]-ref['xs'][5:-5:10];z=z[np.isfinite(z)]
            offsets.append(dict(iceye_id=s['id'],sentinel_id=ref['id'],time_gap_hours=round(hours,2),
                                metre_sign='positive eastward (ICEYE minus Sentinel)',transects=int(len(z)),
                                comparable_tide_and_geometry=False,
                                median_offset_m=round(float(np.median(z)),2) if len(z) else None,
                                rmse_offset_m=round(float(np.sqrt(np.mean(z**2))),2) if len(z) else None))
        write_json(private/'cross_sensor_offsets.json',offsets)
    return manifest
