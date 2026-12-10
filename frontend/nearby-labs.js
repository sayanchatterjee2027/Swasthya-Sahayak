/* Public diagnostic directory. Device coordinates are used only after a user action. */
const LabFinder = (() => {
  const located = x => Number.isFinite(x.latitude) && Number.isFinite(x.longitude) && Math.abs(x.latitude)<=90 && Math.abs(x.longitude)<=180;
  const distance = (a,b) => {const r=Math.PI/180,d=(b.latitude-a.latitude)*r,e=(b.longitude-a.longitude)*r,v=Math.sin(d/2)**2+Math.cos(a.latitude*r)*Math.cos(b.latitude*r)*Math.sin(e/2)**2;return 6371*2*Math.asin(Math.sqrt(Math.min(1,v)));};
  const maps = (query, destination=false) => 'https://www.google.com/maps/'+(destination?'dir/?api=1&destination=':'search/?api=1&query=')+encodeURIComponent(query);
  const fromOSM = (elements, origin, radius) => elements.flatMap(e=>{
    const t=e.tags||{},p=e.center||e;
    if(!t.name||!located({latitude:p.lat,longitude:p.lon}))return [];
    const item={id:'osm-'+e.type+'-'+e.id,name:t.name,latitude:p.lat,longitude:p.lon,phone:t['contact:phone']||t.phone,opening_hours:t.opening_hours,address:[t['addr:housenumber'],t['addr:street'],t['addr:city'],t['addr:postcode']].filter(Boolean).join(' '),services:(t['healthcare:speciality']||t.healthcare||'').replace(/_/g,' ').replace(/;/g,', '),source:'OpenStreetMap'};
    item.distance_km=distance(origin,item);
    return item.distance_km<=radius?[item]:[];
  });
  const merge = (staff,publicRows) => {
    const output=[...staff];
    for(const p of publicRows)if(!output.some(s=>s.name.trim().toLowerCase()===p.name.trim().toLowerCase()&&located(s)&&distance(s,p)<0.3))output.push(p);
    return output.sort((a,b)=>(a.distance_km??Infinity)-(b.distance_km??Infinity)||a.name.localeCompare(b.name));
  };
  async function lookup(origin,radius){
    const near='(around:'+radius*1000+','+origin.latitude+','+origin.longitude+')';
    const q='[out:json][timeout:15];(nwr["healthcare"~"^(laboratory|sample_collection|diagnostic|radiology|medical_imaging)$"]'+near+';nwr["healthcare:speciality"~"(^|;)(diagnostic_radiology|radiology|blood_check|clinical_pathology)(;|$)"]'+near+';);out center;';
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),20000);
    try {const res=await fetch('https://overpass-api.de/api/interpreter',{method:'POST',body:new URLSearchParams({data:q}),credentials:'omit',signal:controller.signal,referrerPolicy:'no-referrer'});if(!res.ok)throw Error('Public search unavailable');const data=await res.json();if(!Array.isArray(data.elements)||data.remark)throw Error('Public search incomplete');return fromOSM(data.elements,origin,radius);}
    finally{clearTimeout(timer);}
  }
  async function render(main, api, esc){
    main.innerHTML='<section class="lab-page"><h2>Labs &amp; Test Centres</h2><p class="note">Find nearby diagnostic services, compare distances and get directions. Contact the centre to confirm tests, hours and prices before visiting.</p><section class="lab-panel"><form id="lab-search" class="lab-search"><label>District / area<input name="district" placeholder="e.g. Hooghly"></label><label>State<input name="state" placeholder="e.g. West Bengal"></label><label>Search radius<select name="radius"><option value="5">5 km</option><option value="10" selected>10 km</option><option value="25">25 km</option></select></label><button type="submit">Search directory</button><button type="button" class="pri" id="lab-gps">Use my location</button></form><p class="note">Location search shares approximate coordinates with OpenStreetMap search, OpenFreeMap and the app directory; no patient records or account credentials are sent to public map services. Location is not saved by this feature.</p><a id="lab-external" href="https://www.google.com/maps/search/?api=1&amp;query=diagnostic%20labs" target="_blank" rel="noopener noreferrer">Search more centres on Google Maps ↗</a><p id="lab-status" role="status" aria-live="polite">Choose your location or search by area to begin.</p></section><div class="lab-layout"><section class="lab-panel"><h3>Results</h3><label>Filter by name or listed service<input type="search" id="lab-filter" placeholder="Blood test, X-ray, pathology…"></label><div id="lab-results"></div></section><section class="lab-panel lab-map-panel"><h3>Map</h3><div id="lab-map"><p class="note">Map pins appear when results have coordinates.</p></div><p class="note">Distances are straight-line estimates, not driving distance. Public map listings are not independently verified.</p></section></div></section>';
    const page=main.querySelector('.lab-page'),el=s=>page.querySelector(s),form=el('#lab-search'),status=el('#lab-status'),gps=el('#lab-gps'),external=el('#lab-external');
    let results=[],origin=null,request=0,frame=null,ready=false;
    const send=(type,extra={})=>{if(ready&&frame?.contentWindow)frame.contentWindow.postMessage({type,...extra},'*');};
    const draw=()=>{
      if(!page.isConnected)return;
      const term=el('#lab-filter').value.trim().toLowerCase();
      const visible=results.filter(x=>[x.name,x.services,x.address].some(v=>String(v||'').toLowerCase().includes(term)));
      el('#lab-results').innerHTML=visible.map((x,i)=>{
        const destination=located(x)?x.latitude+','+x.longitude:[x.name,x.address].filter(Boolean).join(', ');
        const phone=String(x.phone||'').split(';')[0].replace(/[^+0-9]/g,'');
        return '<article class="lab-card"><div class="lab-card-top"><b>'+esc(x.name)+'</b><span class="lab-source">'+esc(x.source)+'</span></div><p>'+esc(x.address||'Address not listed')+'</p><small>'+esc(x.distance_km!=null?x.distance_km.toFixed(1)+' km away · ':'')+esc(x.services||'Tests not listed')+'</small>'+ (x.opening_hours?'<small>Hours: '+esc(x.opening_hours)+'</small>':'')+'<div class="lab-actions">'+(located(x)?'<button type="button" data-pin="'+i+'">Show on map</button>':'')+'<a target="_blank" rel="noopener noreferrer" href="'+esc(maps(destination,true))+'">Directions ↗</a>'+(phone?'<a href="tel:'+esc(phone)+'">Call</a>':'')+'</div></article>';
      }).join('')||'<p class="empty">No matching centres. Try a wider radius or open Google Maps.</p>';
      const points=visible.filter(located).map(x=>({id:String(x.id),name:x.name,latitude:x.latitude,longitude:x.longitude}));
      if(!points.length&&!origin){el('#lab-map').innerHTML='<p class="note">No mapped coordinates in these results.</p>';frame=null;ready=false;return;}
      if(!frame){frame=document.createElement('iframe');frame.title='Nearby diagnostic centres map';frame.setAttribute('sandbox','allow-scripts allow-popups allow-popups-to-escape-sandbox');frame.src='/app/lab-map.html';const activeFrame=frame;frame.onload=()=>{if(frame!==activeFrame||!page.isConnected)return;ready=true;send('labs-data',{points:frame._points,origin:frame._origin});};el('#lab-map').replaceChildren(frame);}
      frame._points=points;frame._origin=origin;send('labs-data',{points,origin});
      el('#lab-results').querySelectorAll('[data-pin]').forEach(b=>b.onclick=()=>{send('labs-focus',{id:String(visible[+b.dataset.pin].id)});frame?.scrollIntoView({block:'nearest',behavior:'smooth'});});
    };
    const run=async(location)=>{
      const id=++request;origin=location;results=[];draw();status.textContent='Searching diagnostic centres…';
      const data=new FormData(form),radius=Number(data.get('radius')),district=String(data.get('district')||'').trim(),state=String(data.get('state')||'').trim();
      const params=new URLSearchParams({facility_type:'diagnostic_center'});
      if(location){params.set('latitude',location.latitude);params.set('longitude',location.longitude);params.set('radius_km',radius);}
      else{if(district)params.set('district',district);if(state)params.set('state',state);}
      external.href=maps('diagnostic labs '+(location?location.latitude+','+location.longitude:[district,state].filter(Boolean).join(', ')));
      const [a,b]=await Promise.allSettled([api('/facilities?'+params),location?lookup(location,radius):Promise.resolve([])]);
      if(id!==request||!page.isConnected)return;
      const staff=a.status==='fulfilled'?a.value.map(x=>({...x,distance_km:x.distance_km==null?null:Number(x.distance_km),source:'Staff directory',address:[x.address,x.village,x.district,x.state,x.pin_code].filter(Boolean).join(', ')})):[];
      results=merge(staff,b.status==='fulfilled'?b.value:[]);draw();
      status.textContent=results.length+' centre'+(results.length===1?'':'s')+' found. '+(a.status==='rejected'?'Staff directory unavailable. ':'')+(b.status==='rejected'?'Public map search unavailable; use Google Maps or retry. ':!location?'Area search covers the staff directory; use location for public map results.':'');
    };
    form.onsubmit=e=>{e.preventDefault();gps.disabled=false;run(null);};
    gps.onclick=()=>{if(!navigator.geolocation){status.textContent='Location is not supported here. Search by area instead.';return;}const id=++request;gps.disabled=true;status.textContent='Waiting for location permission…';navigator.geolocation.getCurrentPosition(p=>{if(id!==request||!page.isConnected)return;gps.disabled=false;run({latitude:Number(p.coords.latitude.toFixed(3)),longitude:Number(p.coords.longitude.toFixed(3))});},()=>{if(id!==request||!page.isConnected)return;gps.disabled=false;status.textContent='Location was not shared. Search by area or use Google Maps instead.';},{enableHighAccuracy:false,timeout:10000,maximumAge:300000});};
    el('#lab-filter').oninput=draw;
  }
  return {render,fromOSM,merge,distance};
})();
