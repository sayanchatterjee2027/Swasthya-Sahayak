/* Key-free public OSM data and OpenFreeMap basemap. Public endpoints are best effort. */
const LabFinder = (() => {
  const located = x => x && Number.isFinite(x.latitude) && Number.isFinite(x.longitude) && Math.abs(x.latitude)<=90 && Math.abs(x.longitude)<=180;
  const distance = (a,b) => {
    const rad=Math.PI/180, dlat=(b.latitude-a.latitude)*rad, dlon=(b.longitude-a.longitude)*rad;
    const h=Math.sin(dlat/2)**2+Math.cos(a.latitude*rad)*Math.cos(b.latitude*rad)*Math.sin(dlon/2)**2;
    return 6371*2*Math.asin(Math.sqrt(Math.min(1,h)));
  };
  const mapURL = p => 'https://www.openstreetmap.org/?mlat='+p.latitude+'&mlon='+p.longitude+'#map=15/'+p.latitude+'/'+p.longitude;
  const directionsURL = (a,b) => located(a)&&located(b)
    ? 'https://www.openstreetmap.org/directions?engine=fossgis_osrm_car&route='+encodeURIComponent(a.latitude+','+a.longitude+';'+b.latitude+','+b.longitude)
    : mapURL(b);
  const areaCache=new Map(), pointCache=new Map();
  function cached(cache,key,ttl){const entry=cache.get(key);return entry&&Date.now()-entry.time<ttl?entry.value:null;}
  function remember(cache,key,value){if(cache.size>=30)cache.delete(cache.keys().next().value);cache.set(key,{time:Date.now(),value});return value;}
  async function json(url,options={},timeout=12000){
    const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),timeout);
    try{
      const response=await fetch(url,{...options,credentials:'omit',signal:controller.signal});
      if(!response.ok)throw Error('Public map service unavailable ('+response.status+')');
      return await response.json();
    }finally{clearTimeout(timer);}
  }
  async function geocode(area){
    const key=area.trim().toLowerCase(),old=cached(areaCache,key,3600000);
    if(old)return old;
    const result=await json('https://photon.komoot.io/api/?'+new URLSearchParams({q:area,limit:'5',lang:'en'}));
    const rows=(result.features||[]).map(f=>{
      const p=f.properties||{},c=f.geometry?.coordinates||[];
      return {latitude:c[1],longitude:c[0],label:[p.name,p.city,p.district,p.state,p.country].filter((v,i,a)=>v&&a.indexOf(v)===i).join(', '),country:p.countrycode};
    }).filter(located);
    if(!rows.length)throw Error('Area not found. Try a city, district, PIN code or use your location.');
    return remember(areaCache,key,rows.find(p=>p.country==='IN')||rows[0]);
  }
  function overpassQuery(origin,radius){
    if(!located(origin)||![5,10,25].includes(radius))throw Error('Invalid search area');
    const around='(around:'+radius*1000+','+origin.latitude+','+origin.longitude+')';
    return '[out:json][timeout:15];(nwr'+around+'["healthcare"~"^(laboratory|sample_collection|medical_imaging|hospital|clinic)$"];nwr'+around+'["amenity"~"^(hospital|clinic)$"];nwr'+around+'["healthcare:speciality"~"clinical_pathology|radiology|blood_check|diagnostic"];);out center;';
  }
  function normalizePublic(data,origin,radius){
    return (Array.isArray(data.elements)?data.elements:[]).map(e=>{
      const tags=e.tags||{},type=tags.healthcare||tags.amenity||'diagnostic',latitude=e.lat??e.center?.lat,longitude=e.lon??e.center?.lon;
      const name=tags.name||tags['name:en']||tags.brand||tags.operator||'Unnamed '+type.replace(/_/g,' ');
      return {id:'osm-'+e.type+'-'+e.id,name,latitude,longitude,type,source:'OpenStreetMap',phone:tags['contact:phone']||tags.phone||'',address:[tags['addr:housenumber'],tags['addr:street'],tags['addr:city'],tags['addr:postcode']].filter(Boolean).join(', '),services:tags['healthcare:speciality']||'',hours:tags.opening_hours||'',kind:tags.healthcare||tags.amenity||''};
    }).filter(located).map(p=>({...p,distance_km:distance(origin,p)})).filter(p=>p.distance_km<=radius).sort((a,b)=>a.distance_km-b.distance_km);
  }
  async function publicPlaces(origin,radius){
    const base=origin.latitude+','+origin.longitude;
    for(const size of [25,10,5])if(size>=radius){const old=cached(pointCache,base+':'+size,300000);if(old)return old.filter(p=>p.distance_km<=radius);}
    const result=await json('https://overpass-api.de/api/interpreter',{method:'POST',body:new URLSearchParams({data:overpassQuery(origin,radius)})},20000);
    if(result.remark)throw Error('Public facility search did not finish.');
    return remember(pointCache,base+':'+radius,normalizePublic(result,origin,radius));
  }
  const matches=(p,term)=>{
    const q=term.trim().toLowerCase(), words=[p.name,p.services,p.type,p.kind].filter(Boolean).join(' ').toLowerCase();
    if(/^(all labs|diagnostic labs|diagnostic centres|labs|test centres)$/.test(q))return p.source==='Staff directory'||!/^(hospital|clinic)$/.test(p.kind)||/lab|diagnostic|patholog|radiolog/.test(words);
    if(/blood test|pathology/.test(q))return /laboratory|sample_collection|patholog|blood|lab/.test(words);
    if(/x-ray|ultrasound|ct scan|mri/.test(q))return /medical_imaging|radiolog|x-ray|ultrasound|mri|ct scan|imaging/.test(words);
    if(/hospital/.test(q))return /hospital/.test(words);
    return q.split(/\s+/).every(word=>words.includes(word));
  };
  function staffPlaces(rows,origin,radius){
    return rows.map(p=>({...p,id:'staff-'+p.id,type:'diagnostic',source:'Staff directory',address:[p.address,p.village,p.district,p.state,p.pin_code].filter(Boolean).join(', ')}))
      .filter(p=>!located(origin)||located(p)&&distance(origin,p)<=radius)
      .map(p=>({...p,distance_km:located(origin)&&located(p)?distance(origin,p):null}));
  }
  async function render(main,api,esc){
    main.innerHTML=`<section class="lab-page google-lab-page"><header><h2>Labs &amp; Test Centres</h2><p class="note">Search for labs, diagnostic centres and nearby hospitals on a free interactive map.</p></header>
      <section class="lab-panel"><form id="lab-search" class="google-lab-search"><label>Find a lab or test<input name="term" type="search" value="Diagnostic labs" placeholder="Search labs, pathology, X-ray…" maxlength="120" required></label><label>Location or area<input name="area" type="search" placeholder="City, district or PIN code" maxlength="120"></label><label>Map area<select name="radius"><option value="5">Nearby · 5 km</option><option value="10" selected>Local · 10 km</option><option value="25">Wider · 25 km</option></select></label><button class="pri" type="submit">Search</button><button type="button" id="lab-gps">Use my location</button></form>
      <div class="lab-actions" id="lab-categories">${['Diagnostic labs','Blood test laboratory','Pathology laboratory','X-ray centre','Ultrasound centre','CT scan and MRI centre','Hospitals'].map((term,i)=>'<button type="button" data-term="'+term+'">'+['All labs','Blood tests','Pathology','X-ray','Ultrasound','CT / MRI','Hospitals'][i]+'</button>').join('')}</div><p class="note" id="lab-status" role="status" aria-live="polite">Enter a location or use GPS to start.</p></section>
      <div class="lab-layout"><section class="lab-panel"><h3>Results <span id="lab-count"></span></h3><div id="lab-results"><p class="note">Search to view nearby centres.</p></div></section><section class="lab-panel lab-map-panel"><div class="google-map-heading"><div><h3>Interactive map</h3><p class="note" id="lab-map-caption">Map area filters results by straight-line distance.</p></div><a id="lab-external" hidden target="_blank" rel="noopener noreferrer">Open map ↗</a></div><div id="lab-map" class="google-lab-map"><p class="note">Choose an area or share your approximate location.</p></div></section></div><p class="note">Public listings use OpenStreetMap data and may be incomplete. Confirm the test, availability and opening hours with the centre. Map tiles by OpenFreeMap.</p></section>`;
    const page=main.querySelector('.lab-page'),el=s=>page.querySelector(s),form=el('#lab-search'),status=el('#lab-status'),gps=el('#lab-gps'),map=el('#lab-map'),external=el('#lab-external');
    let origin=null,request=0,frame=null,payload=null,prior=null;
    function updateMap(position,points,radius){
      if(!located(position)&&!points.some(located)){
        frame=null;payload=null;external.hidden=true;map.innerHTML='<p class="note">No mapped location available. Try another area or use GPS.</p>';return;
      }
      payload={type:'labs-data',origin:position,points:points.filter(located).map(({id,name,latitude,longitude})=>({id,name,latitude,longitude})),radius};
      if(!frame){
        frame=document.createElement('iframe');frame.title='Interactive diagnostic centre map';frame.src='/app/lab-map.html';frame.loading='eager';
        const currentFrame=frame;frame.onload=()=>{if(frame===currentFrame&&payload)frame.contentWindow?.postMessage(payload,location.origin);};map.replaceChildren(frame);
      }else frame.contentWindow?.postMessage(payload,location.origin);
      if(located(position)){external.href=mapURL(position);external.hidden=false;}
      else if(points.some(located)){external.href=mapURL(points.find(located));external.hidden=false;}
      else external.hidden=true;
    }
    function show(points,position,term,radius,publicError,staffError){
      const filtered=points.filter(p=>matches(p,term)).sort((a,b)=>(a.distance_km??Infinity)-(b.distance_km??Infinity));
      el('#lab-count').textContent=' · '+filtered.length;
      el('#lab-map-caption').textContent=(located(position)?radius+' km search radius':'Area matches only; distance unavailable')+' · '+filtered.length+' matching listings';
      el('#lab-results').innerHTML=filtered.map(p=>{
        const phone=String(p.phone||'').split(';')[0].replace(/[^+0-9]/g,'');
        return '<article class="lab-card"><b>'+esc(p.name)+'</b><p>'+esc(p.address||'Address not listed')+'</p><small>'+esc(p.source+(p.distance_km!=null?' · '+p.distance_km.toFixed(1)+' km away':''))+'</small><small>'+esc(p.services||p.type?.replace(/_/g,' ')||'Tests not listed')+'</small>'+(p.hours?'<small>'+esc(p.hours)+'</small>':'')+'<div class="lab-actions">'+(located(p)?'<button type="button" data-focus="'+esc(p.id)+'">Show on map</button><a target="_blank" rel="noopener noreferrer" href="'+esc(directionsURL(position,p))+'">'+(located(position)?'Directions':'Open map')+' ↗</a>':'')+(phone?'<a href="tel:'+esc(phone)+'">Call</a>':'')+'</div></article>';
      }).join('')||'<p class="note">'+(publicError&&staffError?'Search services are unavailable. Try again later.':'No matching listed centres. Try a wider area or another search term.')+'</p>';
      el('#lab-results').querySelectorAll('[data-focus]').forEach(button=>button.onclick=()=>frame?.contentWindow?.postMessage({type:'labs-focus',id:button.dataset.focus},location.origin));
      updateMap(position,filtered,radius);
    }
    async function search(){
      gps.disabled=false;
      const id=++request,term=form.elements.term.value.trim()||'Diagnostic labs',area=form.elements.area.value.trim(),radius=Number(form.elements.radius.value);
      if(!area&&!origin){status.textContent='Enter a city, district or PIN code, or use your location.';return;}
      const active=()=>id===request&&page.isConnected;
      status.textContent='Finding nearby centres…';el('#lab-count').textContent='';el('#lab-results').innerHTML='<p class="note">Searching public listings and staff directory…</p>';
      let position=area?null:origin,geoError='';
      if(area){try{position=await geocode(area);}catch(e){geoError=e.message;}}
      if(!active())return;
      if(position)updateMap(position,[],radius);
      const params=new URLSearchParams({facility_type:'diagnostic_center'});
      if(position){params.set('latitude',position.latitude);params.set('longitude',position.longitude);params.set('radius_km',radius);}
      else params.set('q',area);
      const [pub,staff]=await Promise.allSettled([position?publicPlaces(position,radius):Promise.reject(Error('Location lookup unavailable')),api('/facilities?'+params,{timeout:10000})]);
      if(!active())return;
      const publicError=pub.status==='rejected',staffError=staff.status==='rejected';
      const points=[...(publicError?[]:pub.value),...(staffError?[]:staffPlaces(staff.value,position,radius))];
      prior={area,position,radius,points,publicError,staffError};
      show(points,position,term,radius,publicError,staffError);
      status.textContent=(position?.label||area||'Near your location')+(position?' · '+radius+' km':'')+(geoError?' · '+geoError:publicError?' · Public listings temporarily unavailable. Staff listings shown where available.':'')+(staffError?' · Staff directory unavailable.':'');
    }
    function selectTerm(){gps.disabled=false;const term=form.elements.term.value.trim()||'Diagnostic labs';if(prior&&prior.area===form.elements.area.value.trim()&&prior.radius===Number(form.elements.radius.value)){request++;show(prior.points,prior.position,term,prior.radius,prior.publicError,prior.staffError);return;}return search();}
    form.onsubmit=e=>{e.preventDefault();gps.disabled=false;return search();};
    form.elements.area.oninput=()=>{origin=null;prior=null;request++;gps.disabled=false;};
    gps.onclick=()=>{if(!navigator.geolocation){status.textContent='Location unavailable. Enter an area instead.';return;}const id=++request;gps.disabled=true;status.textContent='Waiting for location permission…';navigator.geolocation.getCurrentPosition(p=>{if(id!==request||!page.isConnected)return;gps.disabled=false;form.elements.area.value='';prior=null;origin={latitude:Number(p.coords.latitude.toFixed(3)),longitude:Number(p.coords.longitude.toFixed(3))};search();},()=>{if(id!==request||!page.isConnected)return;gps.disabled=false;status.textContent='Location was not shared. Enter an area instead.';},{enableHighAccuracy:false,timeout:12000,maximumAge:300000});};
    el('#lab-categories').querySelectorAll('[data-term]').forEach(b=>b.onclick=()=>{form.elements.term.value=b.dataset.term;return selectTerm();});
    form.elements.radius.onchange=()=>{if(origin||form.elements.area.value.trim())return search();status.textContent='Map area selected. Enter a location or use GPS to search.';};
  }
  return {render,distance,overpassQuery,normalizePublic,staffPlaces,matches,mapURL,directionsURL,geocode,publicPlaces};
})();
