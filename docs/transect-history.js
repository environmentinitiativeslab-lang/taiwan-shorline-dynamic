(() => {
  'use strict';
  const mapName=document.currentScript?.dataset.map;
  const D=window.CIGU_HISTORY;
  const screen=window.CIGU_SCREEN;
  const map=mapName && window[mapName];
  if(!D || !map || !window.L) return;
  const years=D.years;
  const entries=Object.entries(D.transects);
  const pins=L.layerGroup().addTo(map);
  const pointPane=map.createPane('ciguTransects');
  pointPane.style.zIndex='430';
  const options={pane:'ciguTransects',radius:3,weight:1.2,color:'#073d45',fillColor:'#f3fffb',fillOpacity:.85,bubblingMouseEvents:false};
  let active=null, selection, el;
  const root=document.createElement('section');
  root.setAttribute('id','transect-history');
  root.innerHTML='<header><div><span class="th-kicker">CIGU · POINT HISTORY</span><h2 id="th-title">Shoreline change by location</h2></div><button id="th-close" type="button" aria-label="Collapse location history">−</button></header><div class="th-content" id="th-content"><label for="th-select">Transect</label><select id="th-select"><option value="">Click a coastal point or choose a transect</option></select><p id="th-meta">Select a point near the coastline.</p><p id="th-pick-status" role="status" hidden></p><div id="th-screen" hidden><strong id="th-screen-label"></strong><details><summary>Why this result?</summary><p id="th-screen-reason"></p><p><a href="tide_methods.html#screen">Screening rule</a></p></details></div><div id="th-chart"></div><div class="th-foot"><span>+ seaward · − landward</span><span>Relative to the 2015 waterline</span></div><details id="th-table"><summary>View values and missing years</summary><div id="th-rows"></div></details><p class="th-note">Instantaneous SAR waterline. Offsets are not tide-corrected. See the Timeline for acquisition tide estimates.</p></div>';
  const dock=document.querySelector('.cg-dock');
  (dock || document.body).append(root);
  const compact=matchMedia('(max-width:700px), (max-width:950px) and (max-height:530px)');
  const timelineButton=document.getElementById('cg-show-timeline');
  const historyButton=document.getElementById('cg-show-history');
  function showMobileView(view){
    if(!dock || !timelineButton || !historyButton)return;
    dock.dataset.cgView=view;
    timelineButton.setAttribute('aria-pressed',String(view==='timeline'));
    historyButton.setAttribute('aria-pressed',String(view==='history'));
  }
  function openHistory(){
    el.content.hidden=false;
    el.close.textContent='−';
    el.close.setAttribute('aria-expanded','true');
    if(compact.matches)showMobileView('history');
  }
  timelineButton?.addEventListener('click',()=>showMobileView('timeline'));
  historyButton?.addEventListener('click',openHistory);
  compact.addEventListener('change',()=>{
    if(compact.matches && dock?.dataset.cgView==='history')openHistory();
  });
  if(window.ResizeObserver){
    new ResizeObserver(()=>{
      map.invalidateSize({pan:false});
    }).observe(map.getContainer());
  }
  el=Object.fromEntries(['title','close','content','meta','pick-status','chart','table','rows','select'].map(k=>[k,root.querySelector('#th-'+k)]));
  const label=(x)=>'T'+String(x).padStart(3,'0');
  const screenColors={erosion:'#dc4439',accretion:'#2c69dc',uncertain:'#ffe044'};
  const screenToggle=document.getElementById('cg-screen-colors');
  const screenLegend=document.getElementById('cg-screen-summary');
  if(screen&&screenLegend){
    const n=screen.counts;
    screenLegend.textContent=n.erosion+' erosion candidates, '+n.accretion+' accretion candidates, '+n.uncertain+' uncertain transects.';
  }
  const markers=new Map();
  for(const [id,p] of entries){
    const result=screen?.transects[id];
    const opt=document.createElement('option');opt.value=id;
    opt.textContent=label(id)+(result?' · '+result.label:' · '+p.lat.toFixed(4)+'° N');
    el.select.append(opt);
    const marker=L.circleMarker([p.lat,p.lon],options).addTo(pins)
      .bindTooltip(label(id)+(result?' · '+result.label:''))
      .on('click',e=>{if(e.originalEvent)L.DomEvent.stopPropagation(e.originalEvent);selectPoint(id);});
    markers.set(id,marker);
  }
  const dotKey=document.getElementById('cg-screen-key');
  for(const [key,color] of Object.entries(screenColors)){
    dotKey?.querySelector('.cg-'+key)?.style.setProperty('--dot-color',color);
  }
  function updateDot(marker,id,selected=false){
    const key=screen?.transects[id]?.key;
    const colored=Boolean(screenToggle?.checked && screenColors[key]);
    marker.setStyle({fillColor:colored?screenColors[key]:options.fillColor,
      color:colored?'#203238':options.color,
      weight:selected?2.8:1.25, fillOpacity:colored||selected?1:options.fillOpacity});
    marker.setRadius(selected?8.5:(colored?(key==='uncertain'?4:5):options.radius));
  }
  function updateDots(){
    if(dotKey)dotKey.hidden=!(screenToggle?.checked && screen);
    for(const [id,marker] of markers)updateDot(marker,id);
    if(selection)updateDot(selection,active,true);
  }
  screenToggle?.addEventListener('input',updateDots);
  updateDots();
  const svgns='http://www.w3.org/2000/svg';
  function svg(tag,attrs,parent,content){
    const n=document.createElementNS(svgns,tag);
    for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
    if(content!==undefined)n.textContent=content;
    if(parent)parent.append(n);
    return n;
  }
  const fmt=(v)=>v===null?'—':(v>0?'+':'')+v.toFixed(0)+' m';
  function makeChart(p){
    const w=360,h=215,l=43,t=22,r=12,b=46;
    const baseline=D.baseline;
    const mx=Math.max(40,...years.map(y=>Math.abs(p.years[y].value??0)));
    const lim=Math.ceil(mx/20)*20;
    const xx=i=>l+i*(w-l-r)/(years.length-1);
    const yy=v=>t+(lim-v)*(h-t-b)/(2*lim);
    const image=svg('svg',{viewBox:'0 0 '+w+' '+h,role:'img','aria-label':'Apparent waterline offset in metres by year with gaps for missing observations'},null);
    svg('text',{x:l,y:13,class:'th-axis'},image,'Offset (m)');
    for(const v of [-lim,-lim/2,0,lim/2,lim]){
      svg('line',{x1:l,y1:yy(v),x2:w-r,y2:yy(v),class:v===0?'th-zero':'th-grid'},image);
      svg('text',{x:l-6,y:yy(v)+3,'text-anchor':'end',class:'th-axis'},image,String(v).replace('-','−'));
    }
    const activeYear=Number(document.getElementById('cg-year')?.value);
    const ai=years.indexOf(activeYear);
    if(ai>=0)svg('line',{x1:xx(ai),x2:xx(ai),y1:t,y2:h-b,class:'th-current-year'},image);
    let previous=null;
    years.forEach((y,i)=>{
      const p0=p.years[y],v=p0.value;
      if(i%2===0 || y===baseline) {
        const xd=y===baseline ? xx(i)+3 : xx(i);
        const yd=h-b+18+(y===baseline?14:0);
        svg('text',{x:xd,y:yd,'text-anchor':'middle',class:'th-axis'},image,String(y));
      }
      if(v===null){
        svg('line',{x1:xx(i),x2:xx(i),y1:h-b+1,y2:h-b+6,class:'th-no-observation'},image);
        previous=null;
        return;
      }
      if(previous)svg('line',{x1:previous[0],y1:previous[1],x2:xx(i),y2:yy(v),class:'th-series'},image);
      const point=svg('circle',{cx:xx(i),cy:yy(v),r:y===activeYear?5:3.4,class:y===activeYear?'th-highlight-dot':'th-dot','data-year':y,'data-value':v},image);
      svg('title',{},point,y+' · '+fmt(v)+' · '+(D.dates[y]??''));previous=[xx(i),yy(v)];
    });
    el.chart.replaceChildren(image);
  }
  function makeTable(p){
    const table=document.createElement('table');
    const head=table.createTHead().insertRow();
    for(const title of ['Year / UTC','Offset','Quality check']) {const th=document.createElement('th');th.scope='col';th.textContent=title;head.append(th);}
    const body=table.createTBody();
    for(const y of years){
      const {value,status}=p.years[y];
      const row=body.insertRow();
      for(const s of [D.dates[y]??String(y),fmt(value),status])row.insertCell().textContent=s;
    }
    el.rows.replaceChildren(table);
  }
  function selectPoint(id,fromDropdown=false,distance){
    const p=D.transects[id]; if(!p)return;
    active=id;el.select.value=id;
    el['pick-status'].hidden=true;el['pick-status'].textContent='';
    el.title.textContent='Transect '+label(id);
    const card=document.getElementById('th-screen');
    const result=screen?.transects[id];
    card.hidden=!result;
    if(result){
      const title=document.getElementById('th-screen-label');
      title.className='cg-'+result.key;
      title.textContent=result.label+' · provisional';
      const observations=Object.entries(result.matched).map(([y,v])=>y+': '+fmt(v)).join('; ');
      document.getElementById('th-screen-reason').textContent=
        result.reason+' Comparable offsets: '+(observations||'none')+'.'+
        (result.thresholdSensitive?' This result changes if the minimum shift is set to 30 m or 50 m.':'');
    }
    const n=years.filter(y=>p.years[y].value!==null).length;
    el.meta.textContent=p.lat.toFixed(5)+'° N, '+p.lon.toFixed(5)+'° E · '+n+' / '+years.filter(y=>D.dates[y]).length+' dates including baseline'+(Number.isFinite(distance)&&distance>20?' · '+Math.round(distance)+' m from click':'');
    if(selection)map.removeLayer(selection);
    selection=L.circleMarker([p.lat,p.lon],options).addTo(map);
    updateDot(selection,id,true);
    selection.on('click',e=>{if(e.originalEvent)L.DomEvent.stopPropagation(e.originalEvent);selectPoint(id);});
    if(fromDropdown)map.panTo([p.lat,p.lon],{animate:false});
    openHistory();
    makeChart(p);makeTable(p);
  }
  function closest(latlng) {
    let best=Infinity,id;
    for(const [k,p] of entries){ const d=map.distance(latlng,[p.lat,p.lon]);if(d<best){id=k;best=d;} }
    if(!id || best>D.maxDistanceM) {
      openHistory();
      const status=el['pick-status'];
      status.textContent='No transect within '+D.maxDistanceM+' m of that point. '+(active?'Still showing '+label(active)+'.':'Tap closer to the coastline.');
      status.hidden=false;
      return;
    }
    selectPoint(id,false,best);
  }
  map.on('click',e=>closest(e.latlng));
  el.select.addEventListener('change',()=>{if(el.select.value)selectPoint(el.select.value,true)});
  el.close.setAttribute('aria-controls','th-content');
  el.close.setAttribute('aria-expanded',String(!el.content.hidden));
  el.close.addEventListener('click',()=>{el.content.hidden=!el.content.hidden;el.close.textContent=el.content.hidden?'+':'−';el.close.setAttribute('aria-expanded',String(!el.content.hidden))});
  document.getElementById('cg-year')?.addEventListener('cg-year-change',()=>{if(active)makeChart(D.transects[active])});
})();
