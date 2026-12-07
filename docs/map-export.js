(() => {
  'use strict';
  const map=window[document.currentScript?.dataset.map], L=window.L;
  const locator=window.CIGU_LOCATOR;
  const dialog=document.getElementById('cg-export-modal');
  const opener=document.getElementById('cg-export-open');
  if(!map||!L||!locator||!dialog||!opener)return;
  const preview=document.getElementById('cg-export-preview');
  const pngLink=document.getElementById('cg-export-png');
  const svgLink=document.getElementById('cg-export-svg');
  const status=document.getElementById('cg-export-status');
  const ui=document.getElementById('cg-year');
  const urls=[];
  let generation=0;
  const esc=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]));
  const num=v=>Number(v).toFixed(2);
  const rect=(x,y,w,h,attrs='')=>'<rect x="'+num(x)+'" y="'+num(y)+'" width="'+num(w)+'" height="'+num(h)+'" '+attrs+'/>';
  const text=(x,y,t,attrs='')=>'<text x="'+num(x)+'" y="'+num(y)+'" '+attrs+'>'+esc(t)+'</text>';
  const line=(x1,y1,x2,y2,attrs='')=>'<line x1="'+num(x1)+'" y1="'+num(y1)+'" x2="'+num(x2)+'" y2="'+num(y2)+'" '+attrs+'/>';
  function niceLength(max){
    const base=10**Math.floor(Math.log10(max));
    return ([5,2,1].find(step=>step*base<=max)||1)*base;
  }
  const km=m=>(m>=1000?(m/1000)+' km':m+' m');
  function coordinateTicks(lo,hi,viewPixels,labelSpacing,project,axis){
    const span=hi-lo;
    if(!Number.isFinite(span)||span<=0)return [];
    const minimum=span/Math.max(2,Math.floor(viewPixels/labelSpacing));
    const power=10**Math.floor(Math.log10(minimum));
    const step=power*[1,2,2.5,5,10].find(n=>n*power>=minimum-1e-12);
    let places=0;
    while(places<7&&Math.abs(step*10**places-Math.round(step*10**places))>1e-8)places++;
    const ticks=[], start=Math.ceil(lo/step-1e-9), end=Math.floor(hi/step+1e-9);
    const edge=axis==='lon'?26:12;
    for(let i=start;i<=end;i++){
      const degree=i*step;
      const where=project(degree);
      if(where<edge||where>viewPixels-edge)continue;
      const normalized=axis==='lon'?((degree+180)%360+360)%360-180:degree;
      const absolute=Math.abs(normalized).toFixed(places);
      const suffix=Number(absolute)===0?'':(axis==='lon'?(normalized<0?' W':' E'):(normalized<0?' S':' N'));
      ticks.push({where,label:absolute+'°'+suffix});
    }
    return ticks;
  }
  const dataRaster=/^data:image\/(?:png|jpeg|webp|gif);base64,/i;

  function snapshot(){
    const size=map.getSize(), center=map.getCenter();
    if(size.x<100||size.y<100)throw Error('The visible map is too small. Expand the map and retry.');
    const year=Number(ui.value), zoom=map.getZoom(), bounds=map.getBounds();
    const scale=Math.min(894/size.x,1030/size.y);
    const sw=size.x*scale, sh=size.y*scale, view=map.getContainer().getBoundingClientRect();
    const at=ll=>{
      const p=map.project(ll,zoom).subtract(map.getPixelOrigin()).add(map.layerPointToContainerPoint([0,0]));
      return [p.x*scale,p.y*scale];
    };
    const point=xy=>at([xy[1],xy[0]]);
    const outline=(points,closed=false)=>{
      if(!points?.length)return '';
      return points.map((xy,i)=>{
        const p=point(xy);
        return (i?'L':'M')+num(p[0])+','+num(p[1]);
      }).join(' ')+(closed?' Z':'');
    };
    const tileImages=[], rasters=[], paths=[], dots=[];
    let missingTiles=0, expectsTiles=false;
    const cmpVisible=document.getElementById('cg-screen-colors')?.checked;
    map.eachLayer(layer=>{
      if(layer instanceof L.TileLayer)expectsTiles=true;
      if(layer instanceof L.ImageOverlay){
        const image=layer.getElement(), b=layer.getBounds(), src=image?.currentSrc||image?.src||'';
        if(dataRaster.test(src)){
          const [x,y]=at(b.getNorthWest()), [xr,yr]=at(b.getSouthEast());
          rasters.push({x,y,w:xr-x,h:yr-y,src,opacity:layer.options.opacity??1});
        }
        return;
      }
      if(layer instanceof L.CircleMarker && layer.options.pane==='ciguTransects'){
        const [x,y]=at(layer.getLatLng()), r=Math.max(2.3,layer.getRadius()*.92), opts=layer.options;
        if(x<-r||x>sw+r||y<-r||y>sh+r)return;
        dots.push({x,y,r,color:opts.color,fill:opts.fillColor,op:opts.fillOpacity,weight:opts.weight});
        return;
      }
      if(!(layer instanceof L.Polyline))return;
      const g=layer.toGeoJSON(false).geometry, o=layer.options;
      if(!g)return;
      const d=g.type==='LineString'?outline(g.coordinates):
              g.type==='MultiLineString'?g.coordinates.map(x=>outline(x)).join(' '):
              g.type==='Polygon'?g.coordinates.map(x=>outline(x,true)).join(' '):
              g.type==='MultiPolygon'?g.coordinates.flatMap(x=>x.map(y=>outline(y,true))).join(' '):'';
      if(!d)return;
      const color=o.color||'#526e70', z=color==='#263336'?2:color==='#ffba36'?3:1;
      paths.push({d,z,color,dash:o.dashArray,op:o.opacity??1,w:o.weight??2,
                  fill:o.fill?(o.fillColor||color):'none',fo:o.fillOpacity??.2});
    });
    if(expectsTiles){
      const temp=document.createElement('canvas'); const ctx=temp.getContext('2d');
      for(const im of map.getPane('tilePane').querySelectorAll('.leaflet-tile')){
        const b=im.getBoundingClientRect();
        if(b.width<=0||b.height<=0||b.right<view.left||b.left>view.right||b.bottom<view.top||b.top>view.bottom)continue;
        if(!im.complete||!im.naturalWidth||!im.classList.contains('leaflet-tile-loaded')){missingTiles++;continue}
        try{
          temp.width=im.naturalWidth;temp.height=im.naturalHeight;
          ctx.drawImage(im,0,0);
          tileImages.push({x:(b.left-view.left)*scale,y:(b.top-view.top)*scale,w:b.width*scale,h:b.height*scale,
                           src:temp.toDataURL('image/png'),opacity:1});
        }catch{missingTiles++}
      }
      if(!tileImages.length)missingTiles=Math.max(1,missingTiles);
    }
    const date=window.CIGU_HISTORY?.dates?.[year]||null;
    const metersPerPixel=map.distance(map.containerPointToLatLng([size.x/2-60,size.y/2]),
                                      map.containerPointToLatLng([size.x/2+60,size.y/2]))/(120*scale);
    const activeYear=paths.some(p=>p.color==='#ffba36');
    const hasRef=paths.some(p=>p.color==='#e6e7ed'&&p.dash);
    const hasShift=paths.some(p=>p.color==='#ad4fcb');
    const legend=[
      ...(activeYear?[{color:'#ffba36',name:year+' waterline',type:'annual'}]:[]),
      ...(hasRef?[{color:'#e6e7ed',name:'2015 reference',type:'dash'}]:[]),
      ...(hasShift?[{color:'#ad4fcb',name:'Shift transects',type:'line'}]:[]),
      ...(dots.length?(cmpVisible?[
        {color:'#dc4439',name:'Erosion candidate',type:'dot'},
        {color:'#2c69dc',name:'Accretion candidate',type:'dot'},
        {color:'#ffe044',name:'Uncertain transect',type:'dot'}
      ]:[{color:'#f3fffb',name:'Sampled transect',type:'dot'}]):[]),
      ...(rasters.length?[{color:'#697479',name:'2015 Sentinel-1 VV backdrop',type:'raster'}]:[])
    ];
    const longitude=coordinateTicks(bounds.getWest(),bounds.getEast(),sw,115,
                                    lng=>at([center.lat,lng])[0],'lon');
    const latitude=coordinateTicks(bounds.getSouth(),bounds.getNorth(),sh,75,
                                   lat=>at([lat,center.lng])[1],'lat');
    return {size,center,bounds,zoom,year,date,sw,sh,metersPerPixel,paths,dots,rasters,tileImages,legend,missingTiles,longitude,latitude};
  }

  function render(m){
    const margin=103, right=29, top=116, sidebar=260, gap=23;
    const w=Math.ceil(margin+right+m.sw+gap+sidebar), sx=margin+m.sw+gap;
    const panelH=Math.max(m.sh,356+24*m.legend.length);
    const h=Math.ceil(top+panelH+109);
    const pickColor='#bd472d';
    const s=[];
    s.push('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="'+w+'" height="'+h+'" viewBox="0 0 '+w+' '+h+'" role="img" aria-labelledby="map-title map-desc">');
    s.push('<title id="map-title">Cigu shoreline dynamics, '+m.year+'</title><desc id="map-desc">Selected map extent with Taiwan locator inset and scale bar. SAR waterlines are not tide corrected.</desc>');
    s.push('<defs><clipPath id="map-window">'+rect(0,0,m.sw,m.sh)+'</clipPath><clipPath id="inset-window">'+rect(sx,top+32,sidebar,220)+'</clipPath></defs>');
    s.push('<g font-family="system-ui,Segoe UI,Arial,sans-serif" fill="#18383c">');
    s.push(rect(0,0,w,h,'fill="#f7f8f4"'));
    s.push(text(margin,31,'TAIWAN SHORLINE DYNAMIC  /  ANNUAL WATERLINE','font-size="13" font-weight="750" letter-spacing="2.2" fill="#466a6d"'));
    s.push(text(margin,72,'Cigu shoreline dynamics','font-size="36" font-weight="760"'));
    s.push(text(margin,97,m.date?'Tainan, Taiwan  •  Sentinel-1A SAR observation: '+m.date+' UTC':'Tainan, Taiwan  •  '+m.year+': no qualifying Sentinel-1 acquisition','font-size="16" fill="#466064"'));
    s.push('<g transform="translate('+margin+' '+top+')" clip-path="url(#map-window)">');
    s.push(rect(0,0,m.sw,m.sh,'fill="#dce9ea"'));
    for(const i of [...m.tileImages,...m.rasters]){
      s.push('<image x="'+num(i.x)+'" y="'+num(i.y)+'" width="'+num(i.w)+'" height="'+num(i.h)+'" opacity="'+i.opacity+'" preserveAspectRatio="none" href="'+esc(i.src)+'" xlink:href="'+esc(i.src)+'"/>');
    }
    for(const p of m.paths.sort((a,b)=>a.z-b.z)){
      s.push('<path d="'+p.d+'" fill="'+esc(p.fill)+'" fill-opacity="'+p.fo+'" fill-rule="evenodd" stroke="'+esc(p.color)+'" stroke-opacity="'+p.op+'" stroke-width="'+p.w+'" stroke-linecap="round" stroke-linejoin="round"'+(p.dash?' stroke-dasharray="'+esc(p.dash)+'"':'')+'/>');
    }
    for(const d of m.dots.sort((a,b)=>a.r-b.r)){
      s.push('<circle cx="'+num(d.x)+'" cy="'+num(d.y)+'" r="'+num(d.r)+'" fill="'+esc(d.fill)+'" fill-opacity="'+d.op+'" stroke="'+esc(d.color)+'" stroke-width="'+d.weight+'"/>');
    }
    const nx=m.sw-31;
    s.push(rect(nx-16,12,32,54,'rx="4" fill="#ffffff" opacity=".88"'));
    s.push(text(nx,29,'N','font-size="13" font-weight="800" text-anchor="middle"'));
    s.push('<path d="M '+num(nx)+',34 l -7,21 7,-4 7,4 Z" fill="#153639"/>');
    const metric=niceLength(m.metersPerPixel*Math.min(145,m.sw*.27));
    const bar=metric/m.metersPerPixel, bx=17, by=m.sh-25;
    s.push(rect(bx-7,by-18,bar+38,34,'rx="4" fill="#fff" opacity=".92"'));
    s.push(rect(bx,by,bar,5,'fill="#fff" stroke="#17363a" stroke-width="1"'));
    s.push(rect(bx,by,bar/2,5,'fill="#17363a"'));
    s.push(text(bx,by-4,'0','font-size="10"'));
    s.push(text(bx+bar,by-4,km(metric),'text-anchor="end" font-size="10" font-weight="700"'));
    s.push('</g>');
    s.push(rect(margin,top,m.sw,m.sh,'fill="none" stroke="#527278" stroke-width="1.3"'));
    const frameBottom=top+m.sh, frameRight=margin+m.sw;
    const tickStyle='stroke="#426469" stroke-width="1"';
    s.push('<g aria-label="WGS 84 border coordinates" class="coordinate-frame" font-size="12" fill="#285054">');
    for(const t of m.longitude){
      const x=margin+t.where;
      s.push(line(x,top-5,x,top,tickStyle),line(x,frameBottom,x,frameBottom+6,tickStyle));
      s.push(text(x,frameBottom+22,t.label,'text-anchor="middle" class="longitude-tick"'));
    }
    for(const t of m.latitude){
      const y=top+t.where;
      s.push(line(margin-6,y,margin,y,tickStyle),line(frameRight,y,frameRight+5,y,tickStyle));
      s.push(text(margin-10,y+4,t.label,'text-anchor="end" class="latitude-tick"'));
    }
    s.push('</g>');
    s.push(text(sx,top+21,'TAIWAN LOCATOR','font-size="14" font-weight="800" letter-spacing="1.3"'));
    const y0=top+32, ih=220;
    const [west,south,east,north]=locator.bounds;
    const cos=Math.cos((south+north)/2*Math.PI/180);
    const si=Math.min(sidebar/((east-west)*cos),ih/(north-south));
    const ix0=sx+(sidebar-(east-west)*cos*si)/2, iy0=y0+(ih-(north-south)*si)/2;
    const ip=(lon,lat)=>[ix0+(lon-west)*cos*si,iy0+(north-lat)*si];
    s.push(rect(sx,y0,sidebar,ih,'fill="#dfecee" stroke="#b8ccce"'));
    s.push('<g clip-path="url(#inset-window)">');
    for(const [tw,ring] of locator.polygons){
      const points=ring.map(([lon,lat])=>ip(lon,lat).map(num).join(',')).join(' ');
      s.push('<polygon points="'+points+'" fill="'+(tw?'#738d78':'#c0cbbc')+'" stroke="#688278" stroke-width=".65"/>');
    }
    const [x0,y1]=ip(m.bounds.getWest(),m.bounds.getNorth()), [x1,y2]=ip(m.bounds.getEast(),m.bounds.getSouth());
    const [cx,cy]=ip(m.center.lng,m.center.lat);
    const bboxW=x1-x0,bboxH=y2-y1;
    if(bboxW>=3&&bboxH>=3){s.push(rect(x0,y1,bboxW,bboxH,'fill="#f4bca0" fill-opacity=".26" stroke="'+pickColor+'" stroke-width="1.8"'));}
    if(cx>=sx&&cx<=sx+sidebar&&cy>=y0&&cy<=y0+ih){
      s.push('<circle cx="'+num(cx)+'" cy="'+num(cy)+'" r="'+(bboxW<3||bboxH<3?5:3)+'" fill="'+pickColor+'" stroke="#fff" stroke-width="1.5"/>');
    }
    const [tx,ty]=ip(121.03,23.47);
    s.push(text(tx+12,ty,'Taiwan','font-size="12" font-weight="750" fill="#1f413c"'));
    s.push('</g>');
    s.push(text(sx,y0+ih+19,bboxW>=3&&bboxH>=3?'Red box: exported view':'Red dot: exported view center','font-size="12" fill="#466064"'));
    s.push(line(sx,y0+ih+32,sx+sidebar,y0+ih+32,'stroke="#c9d5d1"'));
    s.push(text(sx,y0+ih+54,'MAP LEGEND','font-size="14" font-weight="800" letter-spacing="1.3"'));
    let ly=y0+ih+77;
    for(const l of m.legend){
      if(l.type==='dot'){
        s.push('<circle cx="'+(sx+14)+'" cy="'+num(ly-4)+'" r="5" stroke="#263d40" fill="'+l.color+'"/>');
      }else if(l.type==='raster'){
        s.push(rect(sx+3,ly-12,22,12,'fill="'+l.color+'"'));
      }else{
        if(l.type==='annual')s.push(line(sx+2,ly-4,sx+26,ly-4,'stroke="#263336" stroke-width="5.5"'));
        if(l.type==='dash')s.push(line(sx+2,ly-4,sx+26,ly-4,'stroke="#728487" stroke-width="5.5"'));
        s.push(line(sx+2,ly-4,sx+26,ly-4,'stroke="'+l.color+'" stroke-width="2.8"'+(l.type==='dash'?' stroke-dasharray="4 4"':'')));
      }
      s.push(text(sx+34,ly,l.name,'font-size="13"'));ly+=24;
    }
    if(!m.legend.length)s.push(text(sx,ly,'No visible waterline or transects.','font-size="13"'));
    const foot=top+panelH+44;
    s.push(line(margin,foot-6,w-margin,foot-6,'stroke="#bdccca"'));
    s.push(text(margin,foot+12,'Sources: Copernicus Sentinel-1 / Microsoft Planetary Computer RTC; Natural Earth locator'+
                (m.tileImages.length?'; © OpenStreetMap contributors.':'.'),'font-size="12" fill="#466064"'));
    s.push(text(margin,foot+31,'Web Mercator (EPSG:3857)  •  WGS 84 border coordinates  •  Scale at map center  •  Zoom '+m.zoom+
                '  •  Center '+m.center.lat.toFixed(4)+'°, '+m.center.lng.toFixed(4)+'°','font-size="12" fill="#466064"'));
    s.push(text(margin,foot+49,m.missingTiles?'SAR waterlines are not tide-corrected. Some basemap tiles were unavailable.':'SAR waterlines are not tide-corrected; transect labels are provisional.','font-size="12" fill="#466064"'));
    s.push('</g></svg>');
    return {w,h,svg:s.join('')};
  }

  function clear(){
    for(const u of urls)URL.revokeObjectURL(u);
    urls.length=0;
    preview.hidden=true;preview.removeAttribute('src');
    pngLink.hidden=true;pngLink.removeAttribute('href');
    svgLink.hidden=true;svgLink.removeAttribute('href');
  }
  const local=blob=>{const uri=URL.createObjectURL(blob);urls.push(uri);return uri};
  async function rasterize(svgUrl,w,h){
    const img=new Image();img.src=svgUrl;
    await img.decode();
    const k=3000/Math.max(w,h), canvas=document.createElement('canvas');
    canvas.width=Math.round(w*k);canvas.height=Math.round(h*k);
    const ctx=canvas.getContext('2d');ctx.drawImage(img,0,0,canvas.width,canvas.height);
    return new Promise((res,rej)=>canvas.toBlob(blob=>blob?res(blob):rej(Error('PNG conversion failed.')),'image/png'));
  }
  opener.addEventListener('click',async()=>{
    const request=++generation;
    clear(); status.textContent='Preparing the map…';
    const play=document.getElementById('cg-play');
    if(play?.getAttribute('aria-pressed')==='true')play.click();
    if(!dialog.open)dialog.showModal();
    try{
      const m=snapshot(), f=render(m), name='Cigu-waterline-'+m.year+'-zoom-'+m.zoom;
      const svgUrl=local(new Blob([f.svg],{type:'image/svg+xml;charset=utf-8'}));
      preview.src=svgUrl;preview.hidden=false;
      svgLink.href=svgUrl;svgLink.download=name+'.svg';svgLink.hidden=false;
      const png=await rasterize(svgUrl,f.w,f.h);
      if(request!==generation)return;
      pngLink.href=local(png);pngLink.download=name+'.png';pngLink.hidden=false;
      status.textContent=m.missingTiles?'Ready. Some basemap tiles were unavailable; the map layers are retained.':'Ready. The export uses the current zoom and map extent.';
    }catch(e){
      if(request!==generation)return;
      status.textContent=svgLink.hidden?'Map export could not be made. Return to the map and try again.':'SVG is ready, but PNG conversion did not finish.';
      console.warn('Map export:',e);
    }
  });
  dialog.addEventListener('close',()=>{generation++;clear()});
})();
