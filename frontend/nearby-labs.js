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
  const areaCache=new Map(), pointCache=new Map(), lookupCache=new Map();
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
  // Same-origin API avoids direct cross-origin request failures in browsers.
  async function throughServer(api,payload,shape,timeout){
    if(!api)return null;
    try{
      const result=await api('/facilities/public-map',{method:'POST',json:payload,timeout});
      // Older versions or a proxy returning an unexpected response can still use the direct lookup.
      return result&&Array.isArray(result[shape])?result:null;
    }catch(error){
      if(/not found|method not allowed|cannot reach the server/i.test(error.message))return null;
      throw error;
    }
  }
  async function geocode(area,api){
    const key=area.trim().toLowerCase(),old=cached(areaCache,key,3600000);
    if(old)return old;
    const result=await throughServer(api,{provider:'area',query:area},'features',16000)
      ||await json('https://photon.komoot.io/api/?'+new URLSearchParams({q:area,limit:'5',lang:'en'}));
    const rows=(result.features||[]).map(f=>{
      const p=f.properties||{},c=f.geometry?.coordinates||[];
      return {latitude:c[1],longitude:c[0],label:[p.name,p.city,p.district,p.state,p.country].filter((v,i,a)=>v&&a.indexOf(v)===i).join(', '),country:p.countrycode};
    }).filter(located);
    if(!rows.length)throw Error('Area not found. Try a city, district, PIN code or use your location.');
    return remember(areaCache,key,rows.find(p=>p.country==='IN')||rows[0]);
  }
  const NAME_PATTERN='diagnostic|patholog|path[ -]?labs?|medical lab|medical laborator|clinical lab|blood test|blood collection|x[- ]?ray|ultrasound|sonograph|radiolog|imaging cent|scan cent|thyrocare|nursing home|polyclinic|(^|[[:space:]])lab(s)?([[:space:]]|$)|ডায়াগনস্টিক|প্যাথলজি';
  const LAB_WORDS=/diagnostic|patholog|path[ -]?labs?|laborator|\blab[s]?\b|sample.collection|blood.test|blood.check|blood.collection|thyrocare|ডায়াগনস্টিক|প্যাথলজি/;
  const IMAGING_WORDS=/medical.imaging|radiolog|x[- ]?ray|ultrasound|sonograph|mri|ct.scan|imaging|scan cent/;
  const HOSPITAL_WORDS=/hospital|clinic|nursing home|health.center|doctor|phc|chc/;
  const wordsFor=p=>[p.name,p.services,p.type,p.kind].filter(Boolean).join(' ').toLowerCase();
  const bloodSearch=term=>/blood[ _-]*(test|check|collection)|patholog|haematolog|hematolog|clinical[ _-]*lab|\bcbc\b|প্যাথলজি|রক্ত পরীক্ষা/i.test(term);
  const hospitalName=/\bhospitals?\b|\bclinics?\b|nursing[ _-]*homes?|polyclinic|health[ _-]*cent(?:re|er)|\bblood[ _-]*(bank|donation)\b|হাসপাতাল/i;
  const bloodEvidence=/patholog|path[ _-]?labs?|laborator|\blabs?\b|sample[ _-]*collection|blood[ _-]*(test|check|collection)|thyrocare|haematolog|hematolog|প্যাথলজি|রক্ত পরীক্ষা/i;
  const bloodFacility=p=>{
    const types=[p.type,p.kind,p.facility_type].filter(Boolean).map(v=>v.toLowerCase());
    if(types.some(t=>/^(hospital|clinic|doctor|phc|chc|health_center|nursing_home|medical_imaging|radiology|imaging_centre)$/.test(t))||hospitalName.test(p.name||''))return false;
    if(types.some(t=>/^(laboratory|medical_laboratory|sample_collection)$/.test(t)))return true;
    return bloodEvidence.test([p.name,p.services,p.details].filter(Boolean).join(' '))&&!/computer lab|chemistry lab|physics lab|photo lab|photographic lab|school lab|college lab/i.test(p.name||'');
  };
  const diagnostic=p=>p.kind==='diagnostic_center'||LAB_WORDS.test(wordsFor(p))||IMAGING_WORDS.test(wordsFor(p));
  const nearbyCare=p=>HOSPITAL_WORDS.test(wordsFor(p));
  function overpassQuery(origin,radius){
    if(!located(origin)||![5,10,25].includes(radius))throw Error('Invalid search area');
    const around='(around:'+radius*1000+','+origin.latitude+','+origin.longitude+')';
    // Local businesses are often mapped by name rather than by healthcare tags.
    return '[out:json][timeout:14];(nwr'+around+'["healthcare"~"^(laboratory|sample_collection|medical_imaging|medical_laboratory|diagnostic|radiology|hospital|clinic)$"];nwr'+around+'["amenity"~"^(hospital|clinic)$"];nwr'+around+'["healthcare:speciality"~"clinical_pathology|radiology|blood_check|diagnostic"];nwr'+around+'["name"~"'+NAME_PATTERN+'",i]["name"!~"computer lab|chemistry lab|physics lab|photographic lab|photo lab|school lab|college lab",i];);out center;';
  }
  function normalizePublic(data,origin,radius){
    return (Array.isArray(data.elements)?data.elements:[]).map(e=>{
      const tags=e.tags||{},type=tags.healthcare||tags.amenity||'unclassified',latitude=e.lat??e.center?.lat,longitude=e.lon??e.center?.lon;
      const name=tags.name||tags['name:en']||tags.brand||tags.operator||'Unnamed '+type.replace(/_/g,' ');
      return {id:'osm-'+e.type+'-'+e.id,name,latitude,longitude,type,source:'OpenStreetMap',phone:tags['contact:phone']||tags.phone||'',address:[tags['addr:housenumber'],tags['addr:street'],tags['addr:city'],tags['addr:postcode']].filter(Boolean).join(', '),services:tags['healthcare:speciality']||'',hours:tags.opening_hours||'',kind:tags.healthcare||tags.amenity||''};
    }).filter(located).map(p=>({...p,distance_km:distance(origin,p)})).filter(p=>p.distance_km<=radius).sort((a,b)=>a.distance_km-b.distance_km);
  }
  async function overpassPlaces(origin,radius,api){
    const base=origin.latitude+','+origin.longitude;
    for(const size of [25,10,5])if(size>=radius){const old=cached(pointCache,base+':'+size,300000);if(old)return old.filter(p=>p.distance_km<=radius);}
    const server=await throughServer(api,{provider:'overpass',latitude:origin.latitude,longitude:origin.longitude,radius},'elements',31000);
    if(server)return remember(pointCache,base+':'+radius,normalizePublic(server,origin,radius));
    // Direct public lookup remains a fallback for older deployments.
    for(const url of ['https://overpass-api.de/api/interpreter','https://overpass.private.coffee/api/interpreter']){
      try{
        const result=await json(url,{method:'POST',body:new URLSearchParams({data:overpassQuery(origin,radius)})},18000);
        if(!Array.isArray(result.elements)||(result.remark&&!result.elements.length))throw Error('Public facility search did not finish.');
        return remember(pointCache,base+':'+radius,normalizePublic(result,origin,radius));
      }catch(error){if(url.includes('private.coffee'))throw error;}
    }
  }
  async function photonPlaces(origin,radius,term,api){
    const query=/^(all labs|diagnostic labs|diagnostic centres|labs|test centres)$/i.test(term)?'diagnostic':bloodSearch(term)?'pathology':/x-ray|ultrasound|ct scan|mri/i.test(term)?'diagnostic imaging':term;
    const key=[origin.latitude,origin.longitude,radius,query.toLowerCase()].join(':');
    const old=cached(lookupCache,key,300000);if(old)return old;
    const dlat=radius/110.574,dlon=radius/(111.32*Math.max(.01,Math.cos(origin.latitude*Math.PI/180)));
    const bbox=[Math.max(-180,origin.longitude-dlon),Math.max(-90,origin.latitude-dlat),Math.min(180,origin.longitude+dlon),Math.min(90,origin.latitude+dlat)].join(',');
    const result=await throughServer(api,{provider:'photon',query,latitude:origin.latitude,longitude:origin.longitude,radius},'features',16000)
      ||await json('https://photon.komoot.io/api/?'+new URLSearchParams({q:query,lat:origin.latitude,lon:origin.longitude,bbox,limit:20,lang:'en'}));
    if(!Array.isArray(result.features))throw Error('Public place lookup unavailable');
    const elements=result.features.map(f=>{
      const p=f.properties||{},c=f.geometry?.coordinates||[],key=p.osm_key;
      if(!p.osm_id||!p.name)return null;
      const tags={name:p.name,'addr:street':p.street,'addr:city':p.city,'addr:postcode':p.postcode};
      if(key==='healthcare'||key==='amenity')tags[key]=p.osm_value;
      return {type:({N:'node',W:'way',R:'relation'})[p.osm_type]||p.osm_type,id:p.osm_id,lat:c[1],lon:c[0],tags};
    }).filter(Boolean);
    return remember(lookupCache,key,normalizePublic({elements},origin,radius).filter(p=>diagnostic(p)||nearbyCare(p)));
  }
  function mergePlaces(primary,extra){
    const seen=new Set(primary.map(p=>p.id));
    return [...primary,...extra.filter(p=>!seen.has(p.id)&&seen.add(p.id))].sort((a,b)=>a.distance_km-b.distance_km);
  }
  async function publicPlaces(origin,radius,term='Diagnostic labs',api){
    let rows=[],failed=false;
    try{rows=await overpassPlaces(origin,radius,api);}catch(_){failed=true;}
    if(rows.some(p=>matches(p,term)))return rows;
    try{
      const extra=await photonPlaces(origin,radius,term,api);
      if(!extra.length&&!rows.length&&!bloodSearch(term)&&!/hospital/i.test(term)){
        const nearby=await photonPlaces(origin,radius,'hospital',api).catch(()=>[]);
        if(nearby.length)return nearby;
      }
      if(failed&&!extra.length)throw Error('Public facility search unavailable');
      return mergePlaces(rows,extra);
    }catch(error){if(failed)throw error;return rows;}
  }
  const matches=(p,term)=>{
    const q=term.trim().toLowerCase(),words=wordsFor(p);
    if(/^(all labs|diagnostic labs|diagnostic centres|labs|test centres)$/.test(q))return diagnostic(p);
    if(bloodSearch(q))return bloodFacility(p);
    if(/x-ray|ultrasound|ct scan|mri/.test(q))return IMAGING_WORDS.test(words);
    if(/hospital/.test(q))return /hospital/.test(words);
    return q.split(/\s+/).every(word=>words.includes(word));
  };
  function staffPlaces(rows,origin,radius){
    return rows.map(p=>({...p,id:'staff-'+p.id,type:p.facility_type||'diagnostic_center',kind:p.facility_type||'diagnostic_center',source:'Staff directory',hours:p.opening_hours||'',address:[p.address,p.village,p.district,p.state,p.pin_code].filter(Boolean).join(', ')}))
      .filter(p=>(diagnostic(p)||nearbyCare(p))&&(!located(origin)||located(p)&&distance(origin,p)<=radius))
      .map(p=>({...p,distance_km:located(origin)&&located(p)?distance(origin,p):null}));
  }
  async function render(main,api,esc){
    main.innerHTML=`<section class="lab-page google-lab-page"><header><h2>Labs &amp; Test Centres</h2><p class="note">Search for labs, diagnostic centres and nearby hospitals using the free map or online web search.</p></header>
      <section class="lab-panel"><form id="lab-search" class="google-lab-search"><label>Find a lab or test<input name="term" type="search" value="Diagnostic labs" placeholder="Search labs, pathology, X-ray…" maxlength="120" required></label><label>Location or area<input name="area" type="search" placeholder="City, district or PIN code" maxlength="120"></label><label>Map area<select name="radius"><option value="5">Nearby · 5 km</option><option value="10" selected>Local · 10 km</option><option value="25">Wider · 25 km</option></select></label><button class="pri" type="submit">Free map search</button><button type="button" id="lab-gps">Use my location</button></form><div class="lab-actions" style="margin-bottom:12px"><button class="pri" type="button" id="lab-ai-search">Search online (AI)</button><small class="note">Uses OpenAI web search; API charges may apply.</small></div>
      <div class="lab-actions" id="lab-categories">${['Diagnostic labs','Blood test laboratory','Pathology laboratory','X-ray centre','Ultrasound centre','CT scan and MRI centre','Hospitals'].map((term,i)=>'<button type="button" data-term="'+term+'">'+['All labs','Blood tests','Pathology','X-ray','Ultrasound','CT / MRI','Hospitals'][i]+'</button>').join('')}</div><p class="note" id="lab-status" role="status" aria-live="polite">Enter a location or use GPS to start.</p></section>
      <div class="lab-layout"><section class="lab-panel"><h3>Results <span id="lab-count"></span></h3><div id="lab-results"><p class="note">Search to view nearby centres.</p></div><div class="lab-actions" id="lab-result-actions" hidden><button type="button" id="lab-retry">Retry search</button><button type="button" id="lab-widen">Search 25 km</button></div></section><section class="lab-panel lab-map-panel"><div class="google-map-heading"><div><h3>Interactive map</h3><p class="note" id="lab-map-caption">Map area filters results by straight-line distance.</p></div><a id="lab-external" hidden target="_blank" rel="noopener noreferrer">Open map ↗</a></div><div id="lab-map" class="google-lab-map"><p class="note">Choose an area or share your approximate location.</p></div></section></div><p class="note">Public listings use OpenStreetMap data and may be incomplete. Confirm the test, availability and opening hours with the centre. Map tiles by OpenFreeMap.</p></section>`;
    const page=main.querySelector('.lab-page'),el=s=>page.querySelector(s),form=el('#lab-search'),status=el('#lab-status'),gps=el('#lab-gps'),map=el('#lab-map'),external=el('#lab-external');
    let origin=null,request=0,frame=null,payload=null,prior=null,aiBusy=false;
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
      const related=filtered.length||bloodSearch(term)?[]:points.filter(p=>diagnostic(p)||nearbyCare(p)).sort((a,b)=>(a.distance_km??Infinity)-(b.distance_km??Infinity)).slice(0,20);
      const shown=filtered.length?filtered:related;
      el('#lab-count').textContent=' · '+filtered.length;
      el('#lab-map-caption').textContent=(located(position)?radius+' km search radius':'Area matches only; distance unavailable')+' · '+filtered.length+' matching listings'+(related.length?' · '+related.length+' related facilities':'');
      el('#lab-results').innerHTML=(related.length?'<p class="note"><b>No exact matches. Nearby healthcare facilities:</b> Confirm test availability before visiting.</p>':'')+(shown.map(p=>{
        const phone=String(p.phone||'').split(';')[0].replace(/[^+0-9]/g,'');
        return '<article class="lab-card"><b>'+esc(p.name)+'</b><p>'+esc(p.address||'Address not listed')+'</p><small>'+esc(p.source+(p.distance_km!=null?' · '+p.distance_km.toFixed(1)+' km away':''))+'</small><small>'+esc(p.services||(p.type==='unclassified'?'Test details not listed':p.type?.replace(/_/g,' '))||'Tests not listed')+'</small>'+(p.hours?'<small>'+esc(p.hours)+'</small>':'')+'<div class="lab-actions">'+(located(p)?'<button type="button" data-focus="'+esc(p.id)+'">Show on map</button><a target="_blank" rel="noopener noreferrer" href="'+esc(directionsURL(position,p))+'">'+(located(position)?'Directions':'Open map')+' ↗</a>':'')+(phone?'<a href="tel:'+esc(phone)+'">Call</a>':'')+'</div></article>';
      }).join('')||'<p class="note">'+(publicError?'Public facility search is temporarily unavailable. Retry or try another area.':(bloodSearch(term)?'No blood-test laboratories or sample-collection centres found in this radius. Try 25 km or search another area.':'No matching centres are listed in the selected radius. Try 25 km or another search term.'))+'</p>');
      el('#lab-results').querySelectorAll('[data-focus]').forEach(button=>button.onclick=()=>frame?.contentWindow?.postMessage({type:'labs-focus',id:button.dataset.focus},location.origin));
      el('#lab-result-actions').hidden=filtered.length>0&&!publicError;
      el('#lab-widen').hidden=radius===25;
      updateMap(position,shown,radius);
    }
    async function aiSearch(){
      if(aiBusy)return;
      const term=form.elements.term.value.trim()||'Diagnostic labs',area=form.elements.area.value.trim(),radius=Number(form.elements.radius.value);
      if(!area&&!located(origin)){status.textContent='Enter a city, district or PIN code, or use your location first.';return;}
      const id=++request,button=el('#lab-ai-search');prior=null;aiBusy=true;button.disabled=true;gps.disabled=false;
      const active=()=>id===request&&page.isConnected;
      status.textContent='Searching online for sourced healthcare facilities…';
      el('#lab-count').textContent='';el('#lab-result-actions').hidden=true;
      el('#lab-results').innerHTML='<p class="note">OpenAI is looking up public facility listings. This may take a moment.</p>';
      frame=null;payload=null;external.hidden=true;
      map.innerHTML='<p class="note">Online results will have a Google Maps link for each place.</p>';
      el('#lab-map-caption').textContent='Online search · exact distances and test availability are not independently confirmed.';
      const input={term,area,radius,...(!area&&located(origin)?{latitude:origin.latitude,longitude:origin.longitude}:{})};
      try{
        const result=await api('/facilities/online-search',{method:'POST',json:input,timeout:75000});
        if(!active())return;
        const places=(Array.isArray(result?.places)?result.places:[]).filter(p=>!bloodSearch(term)||bloodFacility(p));
        el('#lab-count').textContent=' · '+places.length;
        status.textContent=places.length?'Online search · '+places.length+' sourced listings near '+(area||'your approximate location'):(bloodSearch(term)?'No sourced blood-test laboratories or sample-collection centres found. Try another area or a wider radius.':'No sourced listings found. Try a different area or a wider radius.');
        el('#lab-results').innerHTML=places.map(p=>{
          const query=encodeURIComponent(p.name+', '+p.address);
          const maps='https://www.google.com/maps/search/?api=1&query='+query;
          const phone=String(p.phone||'').split(';')[0].replace(/[^+0-9]/g,'');
          const source=/^https?:\/\//i.test(p.source_url||'')?'<a target="_blank" rel="noopener noreferrer" href="'+esc(p.source_url)+'">Source: '+esc(p.source_title||'Web listing')+' ↗</a>':'';
          return '<article class="lab-card"><b>'+esc(p.name)+'</b><p>'+esc(p.address)+'</p>'+(p.details?'<small>'+esc(p.details)+'</small>':'')+(p.phone?'<small>'+esc(p.phone)+'</small>':'')+'<div class="lab-actions"><a class="google-map-launch" target="_blank" rel="noopener noreferrer" href="'+esc(maps)+'">Open Google Maps ↗</a>'+(phone?'<a href="tel:'+esc(phone)+'">Call</a>':'')+source+'</div></article>';
        }).join('')||'<p class="note">No listings with a supporting web source were returned.</p>';
        map.innerHTML='<div class="google-map-fallback"><h3>View a facility on Google Maps</h3><p>Select Open Google Maps on any search result to see its location and directions.</p><small>Search radius is a preference, not a verified distance filter for web listings.</small></div>';
      }catch(error){
        if(active()){status.textContent='Online search unavailable.';el('#lab-results').innerHTML='<p class="note">'+esc(error.message||'Search could not complete.')+'</p>';}
      }finally{aiBusy=false;button.disabled=false;}
    }
    async function search(){
      gps.disabled=false;
      const id=++request,term=form.elements.term.value.trim()||'Diagnostic labs',area=form.elements.area.value.trim(),radius=Number(form.elements.radius.value);
      if(!area&&!origin){status.textContent='Enter a city, district or PIN code, or use your location.';return;}
      const active=()=>id===request&&page.isConnected;
      status.textContent='Finding nearby centres…';el('#lab-result-actions').hidden=true;el('#lab-count').textContent='';el('#lab-results').innerHTML='<p class="note">Searching public listings and staff directory…</p>';
      let position=area?null:origin,geoError='';
      if(area){try{position=await geocode(area,api);}catch(e){geoError=e.message;}}
      if(!active())return;
      if(position)updateMap(position,[],radius);
      const params=new URLSearchParams();
      if(position){params.set('latitude',position.latitude);params.set('longitude',position.longitude);params.set('radius_km',radius);}
      else params.set('q',area);
      const staffRequest=api('/facilities?'+params,{timeout:10000}).then(rows=>{
        if(active()&&Array.isArray(rows)&&rows.length){
          const saved=staffPlaces(rows,position,radius);
          if(saved.length){show(saved,position,term,radius,false,false);status.textContent='Staff directory results found · searching public listings…';}
        }
        return rows;
      });
      const [pub,staff]=await Promise.allSettled([position?publicPlaces(position,radius,term,api):Promise.reject(Error('Location lookup unavailable')),staffRequest]);
      if(!active())return;
      const publicError=pub.status==='rejected',staffError=staff.status==='rejected';
      const points=[...(publicError?[]:pub.value),...(staffError?[]:staffPlaces(staff.value,position,radius))];
      prior={area,position,radius,points,publicError,staffError};
      show(points,position,term,radius,publicError,staffError);
      status.textContent=(position?.label||area||'Near your location')+(position?' · '+radius+' km':'')+(geoError?' · '+geoError:publicError?' · Public listings temporarily unavailable. Staff listings shown where available.':'')+(staffError?' · Staff directory unavailable.':'')+(!points.length&&!publicError?' · No public or staff-listed facilities found.':'');
    }
    function selectTerm(){gps.disabled=false;const term=form.elements.term.value.trim()||'Diagnostic labs';if(prior&&prior.area===form.elements.area.value.trim()&&prior.radius===Number(form.elements.radius.value)&&!prior.publicError&&prior.points.some(p=>matches(p,term))){request++;show(prior.points,prior.position,term,prior.radius,prior.publicError,prior.staffError);return;}return search();}
    el('#lab-ai-search').onclick=()=>aiSearch();
    el('#lab-retry').onclick=()=>search();
    el('#lab-widen').onclick=()=>{form.elements.radius.value='25';return search();};
    form.onsubmit=e=>{e.preventDefault();gps.disabled=false;return search();};
    form.elements.area.oninput=()=>{origin=null;prior=null;request++;gps.disabled=false;};
    gps.onclick=()=>{if(!navigator.geolocation){status.textContent='Location unavailable. Enter an area instead.';return;}const id=++request;gps.disabled=true;status.textContent='Waiting for location permission…';navigator.geolocation.getCurrentPosition(p=>{if(id!==request||!page.isConnected)return;gps.disabled=false;form.elements.area.value='';prior=null;origin={latitude:Number(p.coords.latitude.toFixed(3)),longitude:Number(p.coords.longitude.toFixed(3))};search();},()=>{if(id!==request||!page.isConnected)return;gps.disabled=false;status.textContent='Location was not shared. Enter an area instead.';},{enableHighAccuracy:false,timeout:12000,maximumAge:300000});};
    el('#lab-categories').querySelectorAll('[data-term]').forEach(b=>b.onclick=()=>{form.elements.term.value=b.dataset.term;return selectTerm();});
    form.elements.radius.onchange=()=>{if(origin||form.elements.area.value.trim())return search();status.textContent='Map area selected. Enter a location or use GPS to search.';};
  }
  return {render,distance,overpassQuery,normalizePublic,staffPlaces,matches,mapURL,directionsURL,geocode,publicPlaces};
})();
