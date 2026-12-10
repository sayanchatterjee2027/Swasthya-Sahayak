// Run with node tests/test_frontend_lab_records.cjs (no browser dependencies).
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=['frontend/nearby-labs.js','frontend/record-center.js'].map(p=>fs.readFileSync(p,'utf8')).join('\n');
const {labs,records}=vm.runInNewContext(source+'\n({labs:LabFinder,records:RecordCenter})',{URLSearchParams});
const origin={latitude:23,longitude:88};
assert.equal(labs.searchQuery('Blood test','Bardhaman',origin),'Blood test near Bardhaman');
assert.equal(labs.searchQuery('Diagnostic labs','',origin),'Diagnostic labs near 23,88');
assert.equal(labs.embedURL(null,'Diagnostic labs','',origin,10),null);
const embed=new URL(labs.embedURL('test-key','Diagnostic labs','',origin,10));
assert.equal(embed.origin,'https://www.google.com');
assert.equal(embed.pathname,'/maps/embed/v1/search');
assert.equal(embed.searchParams.get('key'),'test-key');
assert.equal(embed.searchParams.get('center'),'23,88');
assert.equal(embed.searchParams.get('q'),'Diagnostic labs');
assert.equal(embed.searchParams.get('zoom'),'12');
assert.equal(new URL(labs.embedURL('test-key','Pathology','Bardhaman',origin,10)).searchParams.has('center'),false);
const link=new URL(labs.mapsURL('Blood test near Bardhaman'));
assert.equal(link.searchParams.get('query'),'Blood test near Bardhaman');
assert.ok(!source.includes('overpass')&&!source.includes('openstreetmap'));
assert.ok(fs.readFileSync('frontend/index.html','utf8').includes("filter(item=>!['medication_setup','medication_support'].includes(item.type))"));
const result={text:'Sample OCR text',form:{doctor_name:'Dr. Sen',hospital_name:'Clinic'},entities:{follow_up_details:['Follow up']}};
assert.equal(records.formValues('prescriptions',result).notes,result.text);
assert.equal(records.formValues('discharge',result).treatment_summary,result.text);
assert.equal(records.formValues('reports',result).findings,result.text);
assert.equal(records.formValues('discharge',result).discharge_date,undefined);
const form={elements:{doctor_name:{value:''}}};records.resetOCR(form,{textContent:'old'});
const esc=s=>String(s).replace(/</g,'&lt;');assert.ok(records.markup({text:'<script>'},esc).includes('&lt;script>'));
console.log('Google Maps query, key-free fallback, follow-up filter and OCR mapping checks passed.');

// Map area controls must work for typed places as well as GPS, and must
// not claim to adjust the external map when no Embed API key is available.
for(const [radius,zoom] of [[5,14],[10,12],[25,11]]){
  const manual=new URL(labs.embedURL('test-key','Pathology','Bardhaman',null,radius));
  assert.equal(manual.searchParams.get('q'),'Pathology near Bardhaman');
  assert.equal(manual.searchParams.get('zoom'),String(zoom));
  assert.equal(manual.searchParams.has('center'),false);
}
async function labPage(key){
  const controls={};
  const get=selector=>controls[selector]??={textContent:'',innerHTML:'',hidden:false,disabled:false,querySelectorAll:()=>[],replaceChildren(frame){this.frame=frame;}};
  const form=get('#lab-search');
  form.elements={area:{value:''},term:{value:'Diagnostic labs'},radius:{value:'10',disabled:false}};
  const page={isConnected:true,querySelector:get};
  const main={innerHTML:'',querySelector:()=>page};
  let gpsSuccess;
  const calls=[];
  const api=async path=>{calls.push(path);return path.includes('map-config')?{embed_enabled:!!key,embed_key:key}:[];};
  const context={URLSearchParams,document:{createElement:()=>({})},navigator:{geolocation:{getCurrentPosition:fn=>gpsSuccess=fn}}};
  const finder=vm.runInNewContext(fs.readFileSync('frontend/nearby-labs.js','utf8')+'\nLabFinder',context);
  await finder.render(main,api,String);
  return {form,get,calls,gps:()=>{get('#lab-gps').onclick();gpsSuccess({coords:{latitude:23,longitude:88}});}};
}
(async()=>{
  const s=await labPage('test-key');
  s.form.elements.area.value='Bardhaman';
  s.form.elements.area.oninput();
  for(const [radius,zoom] of [[5,14],[25,11],[10,12]]){
    s.form.elements.radius.value=String(radius);
    await s.form.elements.radius.onchange();
    assert.equal(new URL(s.get('#lab-map').frame.src).searchParams.get('zoom'),String(zoom));
    assert.equal(s.form.elements.radius.disabled,false);
  }
  const fallback=await labPage(null);
  assert.equal(fallback.form.elements.radius.disabled,true);
  fallback.gps();
  assert.equal(fallback.form.elements.radius.disabled,false);
  fallback.form.elements.radius.value='25';
  await fallback.form.elements.radius.onchange();
  assert.ok(fallback.calls.at(-1).includes('radius_km=25'));
  assert.ok(fallback.get('#lab-open-google').href.includes('23%2C88'));
  fallback.form.elements.area.value='Kolkata';
  fallback.form.elements.area.oninput();
  assert.equal(fallback.form.elements.radius.disabled,true);
  console.log('Map area repeated zoom, GPS radius and key-free fallback checks passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
