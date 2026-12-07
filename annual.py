from pipeline import *

START_YEAR, END_YEAR = 2014, 2026
ARCHIVE_CUTOFF = '2026-12-06T23:59:59Z'
KEY = ('SENTINEL-1A', 'descending', 105, 'IW', {'VV', 'VH'})
SCALE = dict(vv=(-32,0,'gray','VV'), vh=(-34,-5,'gray','VH'), vh_over_vv=(-21,8,'RdBu_r','VH/VV'))
MIN_VALID=.95
START_STEP=5
TRANSECT_STEP=round(100/PIXEL)
YEARS=list(range(START_YEAR,END_YEAR+1))

def search_year(year):
    end=ARCHIVE_CUTOFF if year==END_YEAR else f'{year}-12-31T23:59:59Z'
    params=dict(collections='sentinel-1-rtc',bbox=','.join(map(str,AOI)),datetime=f'{year}-01-01T00:00:00Z/{end}',limit=150,sortby='+datetime')
    u=f'{PC}/api/stac/v1/search?'+urlencode(params); all_features=[]; seen=set()
    while u:
        if u in seen or len(seen)>20: raise RuntimeError('STAC pagination did not converge.')
        seen.add(u)
        doc=read_json(u); all_features+=doc['features']
        nxt=next((l for l in doc.get('links',[]) if l.get('rel')=='next'),None)
        if nxt is not None:
            if nxt.get('method','GET')!='GET' or not nxt['href'].startswith(PC+'/'):
                raise RuntimeError('Unsupported STAC pagination link.')
            u=nxt['href']
        else: u=None
    target=box(*AOI)
    chosen=[]
    for f in all_features:
        p=f['properties']
        v=(p.get('platform','').upper(),p.get('sat:orbit_state'),p.get('sat:relative_orbit'),
           p.get('sar:instrument_mode'),set(p.get('sar:polarizations',())))
        if v!=KEY or not all(k in f['assets'] for k in ('vv','vh')):continue
        frac=shape(f['geometry']).intersection(target).area/target.area
        if frac>=.99:chosen.append({'id':f['id'],'date':p['datetime'],'fraction':round(frac,6)})
    return sorted(chosen,key=lambda c:(c['date'],c['id']))

def year_selection(year,candidates,cache,pinned=False):
    if not candidates:
        return None,{'year':year,'status':'no_qualifying_scene','scene_id':None,'date_utc':None,
                     'reason':'No matching full-footprint Sentinel-1A scene in the queried RTC archive.'}
    rejected=0
    for c in candidates:
        ident=c['id']; d=c['date']
        try:
            # Skip STAC traffic if both cache files already exist and there is a vetted manifest.
            paths={k:cache/f'{ident}_{k}_db.tif' for k in ('vv','vh')}
            if all(z.is_file() for z in paths.values()):
                bands={k:get_local_band(str(z),'db',cache=z) for k,z in paths.items()}
                raw=dict(sensor='Sentinel-1A',id=ident,date=d,pair_key='descending-105',coefficient='gamma0',
                         bands=bands,source=f'{PC}/dataset/sentinel-1-rtc',share_ok=True)
            else:
                try:
                    raw=get_sentinel(ident,cache)
                except (RuntimeError,OSError):
                    raw=get_sentinel(ident,cache)
        except (RuntimeError,OSError) as exc:
            # Never silently advance to a later acquisition solely because the network failed.
            return None,{'year':year,'status':'raster_access_failed','scene_id':ident,'date_utc':d,
                         'reason':f'Raster unavailable after retry: {type(exc).__name__}'}
        except ValueError as exc:
            if 'valid on the Cigu grid' not in str(exc): raise
            rejected+=1; continue
        valid=float(np.mean(np.isfinite(raw['bands']['vv'])&np.isfinite(raw['bands']['vh'])))
        if valid<MIN_VALID: rejected+=1;continue
        return raw,{'year':year,'status':'observed','scene_id':ident,'date_utc':raw['date'],'dual_valid_fraction':round(valid,4),
                    'footprint_overlap_fraction':c['fraction'],'skipped_for_coverage':rejected}
    return None,{'year':year,'status':'insufficient_valid_coverage','scene_id':None,'date_utc':None,
                 'reason':'No readable candidate reached 95% common valid VV/VH coverage.'}

def dump_csv(path,rows,fields=None):
    if fields is None:
        fields=list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)

def diagnostics(s,out):
    from matplotlib.colors import TwoSlopeNorm
    fig,ax=plt.subplots(2,3,figsize=(10.5,5.3),height_ratios=[2.4,1],layout='constrained')
    fig.suptitle(f"{s['date'][:10]} UTC   |   Sentinel-1A RTC, descending orbit 105",fontweight='bold',fontsize=12)
    for j,(name,(v0,v1,cmap,label)) in enumerate(SCALE.items()):
        vals=s['feature'][name]
        ax[0,j].set_title(label+' (dB)',fontsize=11)
        ax[0,j].set_axis_off()
        kw=dict(norm=TwoSlopeNorm(vmin=v0,vcenter=0,vmax=v1)) if name=='vh_over_vv' else dict(vmin=v0,vmax=v1)
        im=ax[0,j].imshow(vals,cmap=cmap,**kw);fig.colorbar(im,ax=ax[0,j],shrink=.8)
        ax[1,j].hist(vals[np.isfinite(vals)],bins=np.linspace(v0,v1,50),color='#087f87',histtype='stepfilled',density=True)
        ax[1,j].set(xlim=(v0,v1),xlabel=label+' (dB)',ylabel='Density' if j==0 else '')
        if j==0:
            ax[1,j].axvline(s['threshold'],c='#b44b34',lw=1.4,label='Water threshold');ax[1,j].legend(fontsize=7,loc='upper right')
    fig.savefig(out,dpi=115,facecolor='white',pil_kwargs={'quality':86});plt.close(fig)

def compare_interval(e,l,kind):
    fp,qa=make_pair(e,l)
    tag={'comparison':kind,'early_year':int(e['date'][:4]),'late_year':int(l['date'][:4])}
    for f in fp: f['properties'].update(tag)
    for q in qa:q.update(tag)
    return fp,qa

def annual_plot(records,fp,out,base):
    if not fp:return
    years=[r['year'] for r in records]; yearmap={y:[] for y in years}
    for f in fp:
        p=f['properties']
        if p['comparison']=='vs_baseline':yearmap[p['late_year']].append(p['nsm_m'])
    m=[];lo=[];hi=[];ns=[]
    for y in years:
        k=yearmap[y]; ns.append(len(k))
        if len(k)>=10: a,b,c=np.percentile(k,[25,50,75])
        elif y==base: a=b=c=0
        else:a=b=c=np.nan
        m.append(b);lo.append(a);hi.append(c)
    fig,(a,b)=plt.subplots(2,1,figsize=(8.3,4.5),sharex=True,height_ratios=[4,1],layout='constrained')
    a.axhline(0,color='#80929c',lw=1,ls='--');a.fill_between(years,lo,hi,color='#95d7d5',alpha=.55,label='25th–75th percentile')
    a.plot(years,m,'-o',ms=4,color='#05636c',label='Median of screened crossings')
    a.set_ylabel(f'Apparent shift vs {base} (m)');a.legend(fontsize=8,loc='best');a.grid(axis='y',alpha=.16)
    a.set_title('Cigu annual SAR waterline  •  Positive = seaward',fontweight='bold',fontsize=11)
    b.bar(years,ns,width=.52,color='#6199a4');b.set(ylabel='n',xticks=years)
    b.tick_params(axis='x',labelsize=8,rotation=45)
    fig.text(.09,.01,'Median and band omitted if n < 10. No tide or positional correction.',fontsize=7,color='#415562')
    fig.savefig(out,dpi=145,facecolor='white');plt.close(fig)

def annual_map(scenes,observations,all_changes,records,out,synthetic=False,private_ice=False):
    m=folium.Map(location=[23.138,120.067],zoom_start=13,tiles=None,control_scale=True,prefer_canvas=True)
    folium.TileLayer('OpenStreetMap',overlay=True,show=False,name='OpenStreetMap').add_to(m)
    raster,bounds=raster_context(scenes[0],out)
    folium.raster_layers.ImageOverlay(image=str(raster),bounds=bounds,name='Baseline VV backdrop',opacity=.80,
                                     interactive=False,zindex=1,show=True).add_to(m)
    m.fit_bounds([[AOI[1],AOI[0]],[AOI[3],AOI[2]]],padding=(25,25))
    folium.Rectangle([[AOI[1],AOI[0]],[AOI[3],AOI[2]]],color='#7b8997',weight=1,fill=False).add_to(m)
    colors=plt.get_cmap('turbo')(np.linspace(.07,.90,len(records)))
    from matplotlib.colors import to_hex
    index={}; baseline=min(int(s['date'][:4]) for s in scenes)
    for i,r in enumerate(records):
        year=r['year']
        col=to_hex(colors[i]); r['display_color']=col
        obs=[f for f in observations if f['properties']['year']==year]
        if not obs:continue
        layer=folium.GeoJson(fc(obs),name=f'Annual line {year}',control=False,show=(year==baseline),
           style_function=lambda f,p=col:dict(color=p,weight=3,opacity=.94),
           tooltip=folium.GeoJsonTooltip(fields=['date_utc','sensor'],aliases=['UTC acquisition','Sensor'])).add_to(m)
        index[year]=layer.get_name()
        if year!=baseline:
            changes=[f for f in all_changes if f['properties']['late_year']==year and f['properties']['comparison']=='vs_baseline']
            if changes:
                shift=folium.GeoJson(fc(changes),name=f'Shift {year}',control=False,show=False,
                     style_function=lambda f:dict(color='#ad4fcb',weight=2,opacity=.67),
                     tooltip=folium.GeoJsonTooltip(fields=['transect','nsm_m','epr_m_per_year'],
                                                   aliases=['Crossing index','Apparent shift (m)','Interval EPR (m/year)'])).add_to(m)
                r['shift_layer']=shift.get_name()
    folium.LayerControl(collapsed=True).add_to(m)
    last=max(index)
    warning='Synthetic fixture only.' if synthetic else 'Instantaneous SAR waterline. Tide and positional uncertainty have not been validated.'
    ice='ICEYE outputs remain private.' if private_ice else 'No ICEYE scene in this prototype.'
    m.get_root().html.add_child(folium.Element(f'''
    <style>
    #cg-panel{{position:fixed;z-index:1100;left:15px;bottom:26px;width:min(375px,calc(100vw - 30px));max-height:53vh;overflow:auto;background:#fcfefe;color:#112c33;padding:15px 16px;border:1px solid #cfe2e5;border-radius:14px;box-shadow:0 5px 20px #00252a35;font:14px/1.4 system-ui,sans-serif}}
    #cg-panel input[type=range]{{width:100%;accent-color:#05636c;cursor:pointer}}
    #cg-panel article{{margin:7px 0;padding:7px 9px;background:#eaf6f5;border-radius:7px}}
    #cg-panel label,#cg-panel summary{{cursor:pointer}} #cg-panel h1{{font-size:19px;margin:0;color:#054e5a}} #cg-panel p{{margin:5px 0}} #cg-panel small{{color:#42545b}}
    .cg-btn{{border:1px solid #a3c4c8;border-radius:4px;background:#f5faf9;color:#065562;padding:4px 9px;cursor:pointer}}
    @media(max-width:660px){{ #cg-panel{{font-size:12px;padding:10px;max-height:42vh}}}}
    </style>
    <section id="cg-panel" aria-label="Annual shoreline controls">
    <h1>Cigu annual shoreline explorer</h1><p>Sentinel-1A · VV/VH · descending orbit 105</p>
    <label for="cg-year">Selected year <strong id="cg-selected"></strong></label>
    <input id="cg-year" aria-label="Selected year" type="range" min="{min(r['year'] for r in records)}" max="{max(r['year'] for r in records)}" step="1" value="{last}">
    <div style="display:flex;justify-content:space-between"><button class="cg-btn" id="cg-prev" type="button">‹ Previous</button><button class="cg-btn" id="cg-next" type="button">Next ›</button></div>
    <article id="cg-status" role="status"></article>
    <label><input id="cg-base" type="checkbox" checked> Show {baseline} baseline</label> &nbsp;
    <label><input id="cg-shift" type="checkbox"> Show shift transects</label>
    <details><summary>Backscatter, polarization and annual summary</summary>
      <p id="cg-diag"></p><img id="cg-fig" style="width:100%" alt="Selected year VV, VH and VH/VV panels">
      <p><a href="annual_dynamics.png">Apparent shift plot</a> · <a href="annual_scene_inventory.csv">Scene dates and missing years</a></p>
    </details>
    <small>{warning} {ice}</small><p><a href="shorelines.geojson">Waterlines</a> · <a href="transects.csv">Transects</a> · <a href="transect_qc.csv">Screened crossings</a> · <a href="{PC}/dataset/sentinel-1-rtc">Data source</a></p>
    </section>'''))
    # JS declared after map layers. Filenames derive only from validated integer years.
    metadata={r['year']:{k:v for k,v in r.items() if k in ('date_utc','status','reason','display_color','shift_layer','baseline_transects')} for r in records}
    render=f"""document.addEventListener('DOMContentLoaded',function(){{
    const map={m.get_name()}, layers={{{','.join(f'{y}:{n}' for y,n in index.items())}}};
    const shifts={{{','.join(f"{r['year']}:{r['shift_layer']}" for r in records if 'shift_layer' in r)}}};
    const rows={json.dumps(metadata)}, baseline={baseline};
    const ui=document.getElementById('cg-year'), label=document.getElementById('cg-selected'), info=document.getElementById('cg-status'), fig=document.getElementById('cg-fig'), diag=document.getElementById('cg-diag');
    const b=document.getElementById('cg-base'), c=document.getElementById('cg-shift');
    function render(){{
      const y=Number(ui.value), row=rows[y];
      for (const v of [...Object.values(layers),...Object.values(shifts)]) if(map.hasLayer(v)) map.removeLayer(v);
      if (b.checked && layers[baseline] && y!==baseline) layers[baseline].addTo(map);
      if (layers[y]) layers[y].addTo(map);
      if (c.checked && shifts[y]) shifts[y].addTo(map);
      label.textContent=y;
      info.textContent=row.status==='observed' ? row.date_utc.slice(0,10)+' UTC • '+(y===baseline?'Baseline':(row.baseline_transects||0)+' paired crossings vs '+baseline+(row.baseline_transects<10?' (low support)':'')) : (row.reason || 'No usable scene');
      info.style.borderLeft='4px solid '+(row.status==='observed'?row.display_color:'#a6b1b6');
      fig.hidden=row.status!=='observed';diag.textContent=fig.hidden?'No diagnostic image for this year.':'Fixed dB scales across years. VH/VV = VH(dB) − VV(dB).';
      if(!fig.hidden)fig.src='figures/sar_'+y+'.jpg';else fig.removeAttribute('src');
      document.getElementById('cg-prev').disabled=y===Number(ui.min);
      document.getElementById('cg-next').disabled=y===Number(ui.max);
    }}
    for(const el of [ui,b,c])el.addEventListener('input',render);
    document.getElementById('cg-prev').onclick=()=>{{ui.stepDown();render()}};
    document.getElementById('cg-next').onclick=()=>{{ui.stepUp();render()}};
    render();
    }});"""
    m.get_root().script.add_child(folium.Element(render),name='cigu_timeline')
    m.save(out/'index.html')

def run_annual(*,output='docs',cache='cache',pinned=None,iceye_specs=(),validation_path=None,synthetic=False,workers=5):
    out=Path(output);out.mkdir(parents=True,exist_ok=True);(out/'figures').mkdir(exist_ok=True); cache=Path(cache)
    if synthetic:
        if iceye_specs: raise ValueError('Real ICEYE cannot be combined with fixture.')
        raw=fixture()
        records=[{'year':y,'status':'observed' if any(int(s['date'][:4])==y for s in raw) else 'no_qualifying_scene',
                  'date_utc':next((s['date'] for s in raw if int(s['date'][:4])==y),None)}
                  for y in range(2023,2026)]
    else:
        allc=({int(y):rec for y,rec in pinned.items()} if pinned is not None else
              dict(zip(YEARS,ThreadPoolExecutor(max_workers=5).map(search_year,YEARS))))
        def process(y): return year_selection(y,allc.get(y,[]),cache,pinned is not None)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            found=list(ex.map(process,YEARS))
        raw=[a for a,b in found if a is not None];records=[b for a,b in found]
    scenes=[]; obs=[]
    if not raw:raise RuntimeError('No annual observation was readable.')
    byyear={int(r['date'][:4]):r for r in raw}
    for r in records:
        if r['year'] not in byyear:continue
        z=byyear[r['year']]
        try: x=run_scene(z,{})
        except ValueError as e:
            r.update(status='waterline_not_extracted',reason=str(e));continue
        parts=line_parts(x['xs'])
        if not parts:
            r.update(status='waterline_not_extracted',reason='No stable screened waterline segment.');continue
        scenes.append(x)
        r['vv_threshold_db']=round(x['threshold'],2)
        r['segments']=len(parts)
        for g in parts:obs.append(gj(g,{'year':r['year'],'date_utc':x['date'],'sensor':x['sensor'],'scene_id':x['id'],
                                        'vv_threshold_db':r['vv_threshold_db']}))
        diagnostics(x,out/'figures'/f"sar_{r['year']}.jpg")
    if not scenes:raise RuntimeError('No waterline could be extracted.')
    changes=[]; audit=[]
    for j,x in enumerate(scenes[1:],1):
        for prev,typ in [(scenes[0],'vs_baseline'),(scenes[j-1],'adjacent_observations')]:
            f,q=compare_interval(prev,x,typ);changes+=f;audit+=q
    counts={r['year']:sum(z['properties']['late_year']==r['year'] and z['properties']['comparison']=='vs_baseline' for z in changes) for r in records}
    for r in records:r['baseline_transects']=counts[r['year']]
    base=int(scenes[0]['date'][:4])
    dump_csv(out/'annual_scene_inventory.csv',records)
    dump_csv(out/'transects.csv',[f['properties'] for f in changes],
      ['comparison','early_year','late_year','transect','early_utc','late_utc','nsm_m','epr_m_per_year','status','combined_uncertainty_m'])
    dump_csv(out/'transect_qc.csv',audit,['comparison','early_year','late_year','transect','reason','raw_offset_m'])
    write_json(out/'shorelines.geojson',fc(obs));write_json(out/'transects.geojson',fc(changes))
    annual_plot(records,changes,out/'annual_dynamics.png',base)
    manifest={'mode':'synthetic_fixture' if synthetic else 'observed_annual_Sentinel-1A_RTC','aoi_wgs84':AOI,
             'search_cutoff_utc':ARCHIVE_CUTOFF,'selection':'Earliest full-footprint scene per calendar year, same platform, mode, polarization, pass and relative orbit, at least 95% common valid samples. UTC.',
             'grid_m':PIXEL,'analysis_crs':CRS,'baseline_year':base,'years':records,'transects':len(changes),'screened_transects':len(audit),'validated':False,'tide_checked':False,
             'credit':'Contains modified Copernicus Sentinel data, Sentinel-1 RTC via Microsoft Planetary Computer.',
             'source':f'{PC}/dataset/sentinel-1-rtc','iceye_observations_in_public_outputs':0}
    write_json(out/'manifest.json',manifest)
    (out/'.nojekyll').touch()
    annual_map(scenes,obs,changes,records,out,synthetic,bool(iceye_specs))
    if (iceye_specs or validation_path) and not synthetic:
        private=out.parent/'private_results';private.mkdir(exist_ok=True)
        ice=[run_scene(get_iceye(spec),{}) for spec in iceye_specs]
        pts=read_validation(validation_path)
        write_json(private/'held_out_metrics.json',[metric for z in scenes+ice for metric in evaluate(z,pts)])
        geo=[];overlap=[]
        for z in ice:
            for g in line_parts(z['xs']):
                geo.append(gj(g,{'sensor':'ICEYE','scene_id':z['id'],'date_utc':z['date']}))
            ref=min(scenes,key=lambda x:abs((parse_time(x['date'])-parse_time(z['date'])).total_seconds()))
            d=z['xs'][5:-5:10]-ref['xs'][5:-5:10];d=d[np.isfinite(d)]
            overlap.append({'iceye_scene':z['id'],'sentinel_scene':ref['id'],
              'time_gap_hours':abs((parse_time(ref['date'])-parse_time(z['date'])).total_seconds())/3600,
              'paired_crossings':len(d),'median_east_offset_m':float(np.median(d)) if len(d) else None,'comparable_tide_verified':False})
        write_json(private/'iceye_waterlines.geojson',fc(geo));write_json(private/'cross_sensor_offsets.json',overlap)
    return manifest

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--fixture',action='store_true');p.add_argument('--refresh',action='store_true')
    p.add_argument('--output',default='docs');p.add_argument('--cache',default='cache');p.add_argument('--workers',type=int,default=5)
    a=p.parse_args()
    pinned=json.loads(Path('annual_scene_candidates.json').read_text()) if not a.refresh and not a.fixture else None
    print(json.dumps(run_annual(output=a.output,cache=a.cache,pinned=pinned,synthetic=a.fixture,workers=a.workers),indent=2))
