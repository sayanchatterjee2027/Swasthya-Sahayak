// Run with node tests/test_frontend_lab_records.cjs (no browser dependencies).
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=['frontend/nearby-labs.js','frontend/record-center.js'].map(p=>fs.readFileSync(p,'utf8')).join('\n');
const {labs,records}=vm.runInNewContext(source+'\n({labs:LabFinder,records:RecordCenter})');
const origin={latitude:23,longitude:88};
const points=labs.fromOSM([{type:'node',id:1,lat:23.01,lon:88,tags:{name:'Lab A',healthcare:'laboratory'}},{type:'way',id:2,center:{lat:23.02,lon:88},tags:{name:'Lab B'}},{type:'node',id:3,lat:25,lon:88,tags:{name:'Far away'}},{type:'node',id:4,tags:{name:'No coordinates'}}],origin,10);
assert.equal(points.length,2);
assert.equal(points[0].name,'Lab A');
assert.ok(points[0].distance_km>1&&points[0].distance_km<1.2);
assert.equal(labs.merge([{...points[0],id:12,source:'Staff directory'}],points).length,2);
const result={text:'Sample OCR text',form:{doctor_name:'Dr. Sen',hospital_name:'Clinic'},entities:{follow_up_details:['Follow up']}};
assert.equal(records.formValues('prescriptions',result).notes,result.text);
assert.equal(records.formValues('discharge',result).treatment_summary,result.text);
assert.equal(records.formValues('reports',result).findings,result.text);
assert.equal(records.formValues('discharge',result).discharge_date,undefined);
const form={elements:{doctor_name:{value:''}}};records.resetOCR(form,{textContent:'old'});
const esc=s=>String(s).replace(/</g,'&lt;');assert.ok(records.markup({text:'<script>'},esc).includes('&lt;script>'));
console.log('Lab location, duplicate filtering and OCR mapping checks passed.');
