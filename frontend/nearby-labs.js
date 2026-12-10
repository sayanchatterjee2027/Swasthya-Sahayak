/* Google Maps search: Google owns the map and public place results.
 * A separate staff directory uses the app's own saved facilities. */
const LabFinder = (() => {
  const located = x => x && Number.isFinite(x.latitude) && Number.isFinite(x.longitude) && Math.abs(x.latitude)<=90 && Math.abs(x.longitude)<=180;
  const zoomFor = radius => ({5:14,10:12,25:11})[Number(radius)] || 12;
  function searchQuery(term,area,origin) {
    const name=String(term||'').trim()||'diagnostic labs and test centres';
    const place=String(area||'').trim();
    return name+(place?' near '+place:located(origin)?' near '+origin.latitude+','+origin.longitude:'');
  }
  const mapsURL = (query, directions=false) => 'https://www.google.com/maps/'+(directions?'dir/?api=1&destination=':'search/?api=1&query=')+encodeURIComponent(query);
  function embedURL(key,term,area,origin,radius){
    if(!key)return null;
    const centered=located(origin)&&!String(area||'').trim();
    const params=new URLSearchParams({key,q:centered?searchQuery(term,'',null):searchQuery(term,area,origin),language:'en',region:'IN',zoom:String(zoomFor(radius))});
    if(centered){
      params.set('center',origin.latitude+','+origin.longitude);
    }
    return 'https://www.google.com/maps/embed/v1/search?'+params;
  }
  async function render(main,api,esc){
    main.innerHTML='<section class="lab-page google-lab-page"><header><h2>Labs &amp; Test Centres</h2><p class="note">Find diagnostic centres, pathology labs and imaging services on Google Maps.</p></header><section class="lab-panel"><form id="lab-search" class="google-lab-search"><label>Find a lab or test<input name="term" type="search" value="Diagnostic labs" placeholder="Search blood test, pathology, X-ray…" maxlength="120" required></label><label>Location or area<input name="area" type="search" placeholder="City, district or PIN code" maxlength="120"></label><label>Map area<select name="radius" aria-describedby="lab-radius-help"><option value="5">Nearby · 5 km</option><option value="10" selected>Local · 10 km</option><option value="25">Wider · 25 km</option></select></label><button class="pri" type="submit">Search</button><button type="button" id="lab-gps" title="Uses approximate location to search Google Maps">Use my location</button></form><p class="note" id="lab-radius-help">Map area adjusts the approximate map view.</p><div id="lab-categories" class="lab-actions"><button type="button" data-term="Diagnostic labs">All labs</button><button type="button" data-term="Blood test laboratory">Blood tests</button><button type="button" data-term="Pathology laboratory">Pathology</button><button type="button" data-term="X-ray centre">X-ray</button><button type="button" data-term="Ultrasound centre">Ultrasound</button><button type="button" data-term="CT scan and MRI centre">CT / MRI</button></div><p class="note" id="lab-status" role="status" aria-live="polite">Enter your area or use your location to search.</p></section><section class="lab-panel lab-map-panel"><div class="google-map-heading"><div><h3>Google Maps</h3><p class="note" id="lab-map-caption">Search for nearby labs to see results on the map.</p></div><a id="lab-open-google" target="_blank" rel="noopener noreferrer" href="https://www.google.com/maps/search/?api=1&amp;query=diagnostic%20labs" hidden>Open in Google Maps ↗</a></div><div id="lab-map" class="google-lab-map"><p class="note">Choose an area or share your approximate location.</p></div></section><details class="lab-panel" id="lab-local"><summary>Staff-maintained diagnostic centre directory <span id="lab-local-count"></span></summary><p class="note">Independent saved entries from your care team. Google Maps listings are shown on the map itself.</p><div id="lab-results"><p class="note">Search to view saved centres.</p></div></details></section>';
    const page=main.querySelector('.lab-page'),el=s=>page.querySelector(s),form=el('#lab-search'),status=el('#lab-status'),gps=el('#lab-gps'),open=el('#lab-open-google'),map=el('#lab-map'),caption=el('#lab-map-caption');
    let origin=null,request=0,key=null,configReady=false,lastSearch=null;
    const radiusControl=form.elements.radius,radiusHelp=el('#lab-radius-help');
    function syncRadius(){
      const gpsSearch=located(origin)&&!form.elements.area.value.trim();
      radiusControl.disabled=configReady&&!key&&!gpsSearch;
      radiusHelp.textContent=!configReady?'Preparing map settings…':key
        ?'Map area changes the initial Google Maps zoom. With GPS it also filters the staff directory by distance.'
        :gpsSearch?'Map area filters staff-listed centres by distance. Adjust the Google Maps view directly after opening it.'
        :'Use my location to enable the staff-directory radius. Adjust the map area directly in Google Maps.';
    }
    syncRadius();
    const config=api('/facilities/map-config',{timeout:8000}).then(result=>{if(result?.embed_enabled&&typeof result.embed_key==='string'&&result.embed_key.trim())key=result.embed_key.trim();}).catch(()=>{}).finally(()=>{
      configReady=true;
      if(page.isConnected){syncRadius();if(lastSearch)drawMap(lastSearch);}
    });
    function drawMap(search){
      if(!page.isConnected)return;
      const query=searchQuery(search.term,search.area,search.origin),url=mapsURL(query);
      open.href=url;open.hidden=false;
      if(!configReady){map.innerHTML='<p class="note">Preparing Google Maps…</p>';return;}
      const src=embedURL(key,search.term,search.area,search.origin,search.radius);
      if(!src){
        caption.textContent='Google Maps search';
        map.innerHTML='<div class="google-map-fallback"><h3>View your search on Google Maps</h3><p>'+esc(query)+'</p><a class="google-map-launch" href="'+esc(url)+'" target="_blank" rel="noopener noreferrer">Show results on Google Maps ↗</a><small>In-page Google Maps is not configured on this server.</small></div>';
        return;
      }
      caption.textContent='Search results for '+query+' · '+({5:'Nearby',10:'Local',25:'Wider'}[search.radius]||'Local')+' map view. Select a marker for place information and directions.';
      const frame=document.createElement('iframe');frame.title='Google Maps diagnostic centre search';frame.src=src;frame.referrerPolicy='strict-origin-when-cross-origin';frame.allowFullscreen=true;frame.loading='eager';
      map.replaceChildren(frame);
    }
    const localResults=rows=>{
      el('#lab-local-count').textContent=' · '+rows.length;
      el('#lab-results').innerHTML=rows.map(x=>{
        const address=[x.address,x.village,x.district,x.state,x.pin_code].filter(Boolean).join(', '),destination=located(x)?x.latitude+','+x.longitude:[x.name,address].filter(Boolean).join(', ');
        const phone=String(x.phone||'').split(';')[0].replace(/[^+0-9]/g,'');
        return '<article class="lab-card"><b>'+esc(x.name)+'</b><p>'+esc(address||'Address not listed')+'</p><small>'+esc(x.distance_km!=null?Number(x.distance_km).toFixed(1)+' km away · ':'')+esc(x.services||'Tests not listed')+'</small><div class="lab-actions"><a href="'+esc(mapsURL(destination,true))+'" target="_blank" rel="noopener noreferrer">Directions ↗</a>'+(phone?'<a href="tel:'+esc(phone)+'">Call</a>':'')+'</div></article>';
      }).join('')||'<p class="note">No staff-listed centres matching this area. Check the Google Maps results.</p>';
    };
    async function search(){
      syncRadius();
      const id=++request,term=form.elements.term.value.trim()||'Diagnostic labs',area=form.elements.area.value.trim(),radius=Number(form.elements.radius.value),position=area?null:origin;
      if(!area&&!position){status.textContent='Enter a city or area, or choose Use my location.';open.href=mapsURL(term+' near me');open.hidden=false;return;}
      lastSearch={term,area,origin:position,radius};drawMap(lastSearch);
      status.textContent='Searching Google Maps for '+(area||'your approximate location')+'…';
      el('#lab-results').innerHTML='<p class="note">Checking staff directory…</p>';
      const params=new URLSearchParams({facility_type:'diagnostic_center'});
      if(position){params.set('latitude',position.latitude);params.set('longitude',position.longitude);params.set('radius_km',String(radius));}
      else params.set('q',area);
      const rows=await api('/facilities?'+params,{timeout:10000}).catch(()=>null);
      if(id!==request||!page.isConnected)return;
      status.textContent='Search: '+term+' · '+(area||'Near your location');
      if(rows)localResults(rows);else{el('#lab-local-count').textContent='';el('#lab-results').innerHTML='<p class="note">Staff directory unavailable. Google Maps search is independent.</p>';}
    }
    form.onsubmit=e=>{e.preventDefault();gps.disabled=false;search();};
    form.elements.area.oninput=()=>{origin=null;request++;gps.disabled=false;syncRadius();};
    gps.onclick=()=>{
      if(!navigator.geolocation){status.textContent='Location is unavailable. Enter an area instead.';return;}
      const id=++request;gps.disabled=true;status.textContent='Waiting for location permission…';
      navigator.geolocation.getCurrentPosition(p=>{
        if(id!==request||!page.isConnected)return;gps.disabled=false;form.elements.area.value='';
        origin={latitude:Number(p.coords.latitude.toFixed(3)),longitude:Number(p.coords.longitude.toFixed(3))};search();
      },()=>{if(id!==request||!page.isConnected)return;gps.disabled=false;status.textContent='Location was not shared. Enter an area to search.';},{enableHighAccuracy:false,timeout:12000,maximumAge:300000});
    };
    el('#lab-categories').querySelectorAll('[data-term]').forEach(b=>b.onclick=()=>{form.elements.term.value=b.dataset.term;search();});
    form.elements.radius.onchange=()=>{
      if(radiusControl.disabled)return;
      if(origin||form.elements.area.value.trim())return search();
      status.textContent='Map area selected. Enter a location or use GPS to search.';
    };
    await config;
  }
  return {render,searchQuery,mapsURL,embedURL,zoomFor};
})();
