// Run with node tests/test_frontend_lab_records.cjs (no browser dependencies).
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=['frontend/nearby-labs.js','frontend/record-center.js'].map(p=>fs.readFileSync(p,'utf8')).join('\n');
const {labs,records}=vm.runInNewContext(source+'\n({labs:LabFinder,records:RecordCenter})',{URLSearchParams});
const origin={latitude:23,longitude:88};
assert.ok(labs.overpassQuery(origin,5).includes('around:5000,23,88'));
assert.throws(()=>labs.overpassQuery(origin,100));
assert.ok(labs.mapURL(origin).startsWith('https://www.openstreetmap.org/'));
assert.ok(labs.directionsURL(origin,{latitude:23.1,longitude:88}).includes('route='));
assert.ok(source.includes('https://www.google.com/maps/search/?api=1&query='));
assert.ok(!source.includes('google.com/maps/embed'));
const elements=[{type:'node',id:1,lat:23.01,lon:88,tags:{name:'Lab',healthcare:'laboratory'}},{type:'way',id:2,center:{lat:23.1,lon:88},tags:{name:'Scan',healthcare:'medical_imaging'}},{type:'node',id:3,lat:24,lon:88,tags:{healthcare:'laboratory'}}];
const normalized=labs.normalizePublic({elements},origin,25);
assert.equal(normalized.length,2);
assert.equal(labs.normalizePublic({elements},origin,5).length,1);
assert.ok(labs.matches(normalized[0],'Blood test laboratory'));
assert.ok(labs.matches(normalized[1],'CT scan and MRI centre'));
assert.ok(!labs.matches(normalized[0],'CT scan and MRI centre'));
for(const term of ['Blood test laboratory','Pathology laboratory','CBC test']){
  for(const facility of [
    {name:'District Hospital',kind:'hospital',services:'Blood test laboratory'},
    {name:'City Diagnostic Clinic',services:'Pathology'},
    {name:'City Diagnostic Centre',kind:'diagnostic_center',services:'X-ray'},
    {name:'City Scan Centre',kind:'medical_imaging',services:'Blood test'},
    {name:'Example Hospital',facility_type:'hospital',details:'Blood tests'}
  ])assert.equal(labs.matches(facility,term),false,facility.name);
  for(const facility of [
    {name:'City Pathology'},
    {name:'Sample Point',kind:'sample_collection'},
    {name:'City Diagnostic Centre',kind:'diagnostic_center',services:'Blood tests'},
    {name:'City Diagnostics',facility_type:'laboratory'}
  ])assert.ok(labs.matches(facility,term),facility.name);
}
assert.ok(labs.matches({name:'District Hospital',kind:'hospital'},'Hospitals'));

assert.ok(fs.readFileSync('frontend/index.html','utf8').includes("filter(item=>!['medication_setup','medication_support'].includes(item.type))"));
const result={text:'Sample OCR text',form:{doctor_name:'Dr. Sen',hospital_name:'Clinic'},entities:{follow_up_details:['Follow up']}};
assert.equal(records.formValues('prescriptions',result).notes,result.text);
assert.equal(records.formValues('discharge',result).treatment_summary,result.text);
assert.equal(records.formValues('reports',result).findings,result.text);
assert.equal(records.formValues('discharge',result).discharge_date,undefined);
const form={elements:{doctor_name:{value:''}}};records.resetOCR(form,{textContent:'old'});
const esc=s=>String(s).replace(/</g,'&lt;');assert.ok(records.markup({text:'<script>'},esc).includes('&lt;script>'));
console.log('Free map query, radius filtering, follow-up filter and OCR mapping checks passed.');

async function labPage(providerFails=false,staffRows=[{id:4,name:'Staff lab',latitude:23.01,longitude:88,services:'Pathology'}]){
  const controls={},calls=[],requests=[];
  const get=selector=>controls[selector]??={textContent:'',innerHTML:'',hidden:false,disabled:false,querySelectorAll:()=>[],replaceChildren(frame){this.frame=frame;}};
  const form=get('#lab-search');
  form.elements={area:{value:''},term:{value:'Diagnostic labs'},radius:{value:'10',disabled:false}};
  const page={isConnected:true,querySelector:get},main={innerHTML:'',querySelector:()=>page};
  let gpsSuccess;
  const api=async path=>{calls.push(path);return staffRows;};
  const fetch=async(url,options)=>{requests.push({url,options});if(providerFails)throw new Error('Unavailable');return {ok:true,json:async()=>url.includes('photon')?{features:[{properties:{name:'Bardhaman',countrycode:'IN'},geometry:{coordinates:[88,23]}}]}:{elements}};};
  const context={URLSearchParams,AbortController,setTimeout,clearTimeout,fetch,location:{origin:'https://example.test'},document:{createElement:()=>({contentWindow:{postMessage(data){this.data=data;}}})},navigator:{geolocation:{getCurrentPosition:fn=>gpsSuccess=fn}}};
  const finder=vm.runInNewContext(fs.readFileSync('frontend/nearby-labs.js','utf8')+'\nLabFinder',context);
  await finder.render(main,api,String);
  return {form,get,calls,requests,gps:()=>{get('#lab-gps').onclick();gpsSuccess({coords:{latitude:23,longitude:88}});}};
}
(async()=>{
  const s=await labPage();
  s.form.elements.area.value='Bardhaman';s.form.elements.area.oninput();
  for(const radius of [25,5,10]){
    s.form.elements.radius.value=String(radius);
    await s.form.elements.radius.onchange();
    const frame=s.get('#lab-map').frame;
    frame.onload();
    assert.equal(frame.contentWindow.data.radius,radius);
    assert.ok(s.calls.some(path=>path.includes('radius_km='+radius)));
    assert.equal(s.form.elements.radius.disabled,false);
  }
  assert.equal(s.requests.filter(r=>r.url.includes('photon')).length,1);
  assert.equal(s.requests.filter(r=>r.url.includes('overpass')).length,1);
  const fallback=await labPage(true);
  fallback.form.elements.area.value='Bardhaman';fallback.form.elements.area.oninput();
  await fallback.form.elements.radius.onchange();
  assert.ok(fallback.get('#lab-results').innerHTML.includes('Staff lab'));
  assert.ok(fallback.calls.some(path=>path.includes('q=Bardhaman')));
  fallback.gps();
  await new Promise(resolve=>setTimeout(resolve,0));
  assert.ok(fallback.get('#lab-status').textContent.includes('Public listings temporarily unavailable'));
  assert.ok(fallback.get('#lab-external').href.startsWith('https://www.openstreetmap.org/'));
  const hospitalOnly=await labPage(true,[{id:5,name:'District Hospital',facility_type:'hospital',latitude:23.01,longitude:88,services:'Blood tests'}]);
  hospitalOnly.form.elements.area.value='Bardhaman';
  hospitalOnly.form.elements.term.value='Blood test laboratory';
  await hospitalOnly.form.elements.radius.onchange();
  assert.ok(!hospitalOnly.get('#lab-results').innerHTML.includes('District Hospital'));
  assert.equal(hospitalOnly.get('#lab-count').textContent,' · 0');
  console.log('Repeated radius selection, cached public searches, GPS and staff fallback checks passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});

(async()=>{
  function provider(fetch){
    return vm.runInNewContext(fs.readFileSync('frontend/nearby-labs.js','utf8')+'\nLabFinder',{URLSearchParams,AbortController,setTimeout,clearTimeout,fetch});
  }
  const jsonResponse=(data)=>({ok:true,json:async()=>data});
  const named={type:'node',id:10,lat:23.01,lon:88,tags:{name:'Example Diagnostic Centre'}};
  assert.ok(labs.overpassQuery(origin,5).includes('["name"~'));
  assert.ok(labs.matches(labs.normalizePublic({elements:[named]},origin,5)[0],'Diagnostic labs'));
  assert.equal(labs.matches(labs.normalizePublic({elements:[{...named,tags:{name:'Example Road'}}]},origin,5)[0],'Diagnostic labs'),false);
  const calls=[];
  const mirror=provider(async url=>{calls.push(url);if(url.includes('overpass-api.de'))throw Error('timeout');return jsonResponse({elements:[named]});});
  const results=await mirror.publicPlaces(origin,5);
  assert.equal(results[0].name,'Example Diagnostic Centre');
  assert.equal(calls.length,2);
  assert.ok(calls[1].includes('overpass.private.coffee'));

  const hospital={type:'node',id:11,lat:23.01,lon:88,tags:{name:'Hospital',amenity:'hospital'}};
  const photon=provider(async url=>url.includes('overpass')?jsonResponse({elements:[hospital]}):jsonResponse({features:[
    {properties:{name:'Example Pathology',osm_type:'N',osm_id:12,osm_key:'healthcare',osm_value:'laboratory'},geometry:{coordinates:[88,23.02]}},
    {properties:{name:'Unrelated Road',osm_type:'W',osm_id:13,osm_key:'highway',osm_value:'residential'},geometry:{coordinates:[88,23.01]}},
    {properties:{name:'Far Diagnostic',osm_type:'N',osm_id:14},geometry:{coordinates:[88,24]}}
  ]}));
  const combined=await photon.publicPlaces(origin,5);
  assert.equal(combined.length,2);
  assert.ok(combined.some(p=>p.name==='Example Pathology'));
  assert.ok(combined.some(p=>p.name==='Hospital'));
  const blood=await photon.publicPlaces(origin,5,'Blood test laboratory');
  assert.deepEqual(Array.from(blood.filter(p=>labs.matches(p,'Blood test laboratory')),p=>p.name),['Example Pathology']);
  const fallbackQueries=[];
  const empty=provider(async url=>{fallbackQueries.push(url);return jsonResponse(url.includes('overpass')?{elements:[]}:{features:[]});});
  await empty.publicPlaces(origin,5,'Blood test laboratory');
  assert.ok(!fallbackQueries.some(url=>url.includes('q=hospital')));
  console.log('Name-based diagnostic discovery, failover and radius-bound fallback tests passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});

(async()=>{
  const calls=[];
  const finder=vm.runInNewContext(fs.readFileSync('frontend/nearby-labs.js','utf8')+'\nLabFinder',{URLSearchParams,AbortController,setTimeout,clearTimeout,fetch:async()=>{throw Error('Browser cross-origin requests blocked');}});
  const api=async(path,options)=>{
    assert.equal(path,'/facilities/public-map');
    assert.equal(options.method,'POST');
    calls.push(options.json);
    if(options.json.provider==='area')return {features:[{properties:{name:'Test city'},geometry:{coordinates:[88,23]}}]};
    return {elements:[{type:'node',id:33,lat:23.01,lon:88,tags:{name:'Example Diagnostic Centre',healthcare:'laboratory'}}]};
  };
  const center=await finder.geocode('Test city',api);
  const results=await finder.publicPlaces(center,5,'Diagnostic labs',api);
  assert.equal(results.length,1);
  assert.equal(results[0].name,'Example Diagnostic Centre');
  assert.deepEqual(calls.map(c=>c.provider),['area','overpass']);
  console.log('Same-origin public search works when browser cross-origin requests are blocked.');
})().catch(error=>{console.error(error);process.exitCode=1;});

(async()=>{
  const controls={}, calls=[];
  const get=selector=>controls[selector]??={textContent:'',innerHTML:'',hidden:false,disabled:false,querySelectorAll:()=>[],replaceChildren(){}};
  const form=get('#lab-search');form.elements={area:{value:'Bardhaman'},term:{value:'Diagnostic labs'},radius:{value:'10'}};
  const page={isConnected:true,querySelector:get};
  const finder=vm.runInNewContext(fs.readFileSync('frontend/nearby-labs.js','utf8')+'\nLabFinder',{URLSearchParams,AbortController,setTimeout,clearTimeout});
  const main={innerHTML:'',querySelector:()=>page};
  await finder.render(main,async(path,options)=>{
    calls.push({path,options});
    return {places:[{name:'Example Diagnostic',address:'Bardhaman, West Bengal',source_url:'https://example.test/lab',source_title:'Facility website',phone:'1234567890'}, {name:'District Hospital',facility_type:'hospital',address:'Bardhaman',details:'Blood tests available'}, {name:'Dedicated Lab',facility_type:'laboratory',address:'Bardhaman'}]};
  },String);
  assert.match(main.innerHTML,/id="lab-ai-search">Search centres online<\/button>/);
  assert.doesNotMatch(main.innerHTML,/API charges may apply|Uses OpenAI web search|Search online \(AI\)/);
  assert.equal(calls.length,0);
  await get('#lab-ai-search').onclick();
  assert.equal(calls.length,1);
  assert.equal(calls[0].path,'/facilities/online-search');
  assert.equal(calls[0].options.json.area,'Bardhaman');
  assert.ok(get('#lab-results').innerHTML.includes('Example Diagnostic'));
  assert.ok(get('#lab-results').innerHTML.includes('https://www.google.com/maps/search/?api=1&query=Example%20Diagnostic'));
  assert.ok(get('#lab-results').innerHTML.includes('https://example.test/lab'));
  assert.equal(get('#lab-ai-search').disabled,false);
  form.elements.term.value='Blood test laboratory';
  await get('#lab-ai-search').onclick();
  assert.ok(get('#lab-results').innerHTML.includes('Dedicated Lab'));
  assert.ok(!get('#lab-results').innerHTML.includes('District Hospital'));
  assert.equal(get('#lab-count').textContent,' · 1');
  console.log('Explicit online search, sourced cards and Google Maps redirect checks passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
