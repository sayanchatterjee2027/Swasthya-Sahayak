const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const {test}=require('node:test');
const source=fs.readFileSync('frontend/appointment-directory.js','utf8');
const html=fs.readFileSync('frontend/index.html','utf8');
const directory=vm.runInNewContext(source+'\nDoctorDirectory');
const esc=value=>String(value??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');
const doctor={id:1,name:'Dr. Example <test>',specialty:'General medicine',qualification:'MBBS',facility_name:'Test Clinic',address:'Test address',registration_number:'TEST',is_active:true,available_slots:2,can_manage:true,next_available:new Date(Date.now()+86400000).toISOString()};
test('directory displays named doctors and availability, not a free-text appointment form',()=>{
 const markup=directory.card(doctor,false,esc);
 for(const text of ['Dr. Example &lt;test>','General medicine','MBBS','Test Clinic','Test address','2 available slots','Next:','View times & book'])assert.ok(markup.includes(text),text);
 assert.ok(!markup.includes('Edit doctor'));
 assert.ok(directory.card({...doctor,available_slots:0},false,esc).includes('View schedule'));
 assert.ok(directory.card({...doctor,is_active:false,available_slots:0},false,esc).includes('disabled'));
 assert.ok(directory.card(doctor,true,esc).includes('Manage timing'));
 assert.ok(directory.card(doctor,true,esc).includes('Edit doctor'));
 assert.ok(!directory.card({...doctor,can_manage:false},true,esc).includes('Edit doctor'));
 assert.ok(!html.includes('id="appt-book-form"'));
 assert.match(html,/Find a doctor & book appointment/);
 assert.match(html,/DoctorDirectory\.reschedule\(form,a,api,esc\)/);
 assert.match(source,/slot_id:Number\(form\.elements\.slot_id\.value\)/);
 assert.match(html,/json:\{slot_id:Number\(d\.slot_id\)\}/);
});
function fixture(){
 const first=new Date(Date.now()+2*86400000);first.setHours(10,0,0,0);
 const second=new Date(first);second.setDate(first.getDate()+1);second.setHours(15,0,0,0);
 const slot=(id,start,booked=false)=>({id,starts_at:start.toISOString(),ends_at:new Date(start.getTime()+15*60000).toISOString(),booked});
 return [slot(1,first),slot(2,new Date(first.getTime()+15*60000),true),slot(3,second),slot(4,new Date(Date.now()-3600000))];
}
function pickerForm(){
 const host={innerHTML:'',onclick:null,querySelector:()=>null},button={disabled:false},input={value:''};
 const form={isConnected:true,dataset:{},elements:{slot_id:input},querySelector:query=>query==='[data-slot-picker]'?host:button};
 const click=(data,disabled=false)=>host.onclick({target:{closest:()=>({dataset:data,disabled})}});
 return {host,button,input,form,click};
}
test('visual booking displays published dates and unavailable slots, and only enables a selected future slot',()=>{
 const slots=fixture(),days=directory.slotDays(slots);
 assert.equal(days.length,2);
 assert.equal(days[0].slots.length,2);
 const {host,button,input,form,click}=pickerForm();
 directory.mountSlotPicker(form,slots,esc);
 assert.ok(button.disabled);assert.equal(input.value,'');
 assert.match(host.innerHTML,/slot-date-strip/);
 assert.match(host.innerHTML,/Morning/);
 assert.match(host.innerHTML,/data-slot-time="2"[^>]*disabled/);
 assert.doesNotMatch(host.innerHTML,/data-slot-time="4"/);
 click({slotTime:'2'});assert.equal(input.value,'');
 click({slotTime:'1'});assert.equal(input.value,'1');assert.equal(button.disabled,false);
 assert.match(host.innerHTML,/Selected appointment/);
 assert.match(host.innerHTML,/data-slot-time="1" aria-pressed="true"/);
 click({slotDay:days[1].key});assert.equal(input.value,'');assert.ok(button.disabled);
 assert.match(host.innerHTML,/Afternoon/);assert.doesNotMatch(host.innerHTML,/data-slot-time="1"/);
 click({slotTime:'3'});assert.equal(input.value,'3');assert.equal(button.disabled,false);
 form.dataset.submitting='true';click({slotDay:days[0].key});assert.equal(input.value,'3');
});
test('rescheduling uses the same visual chooser and excludes the current reservation',async()=>{
 const slots=fixture(),days=directory.slotDays(slots),{host,button,input,form,click}=pickerForm();
 await directory.reschedule(form,{doctor_id:99,slot_id:1},async path=>{assert.equal(path,'/appointments/doctors/99/slots?include_booked=true');return slots;},esc);
 assert.ok(button.disabled);assert.equal(input.value,'');
 assert.match(host.innerHTML,/data-slot-time="3"/);
 click({slotDay:days[0].key});assert.match(host.innerHTML,/data-slot-time="1"[^>]*disabled/);
 click({slotTime:'1'});assert.equal(input.value,'');
 click({slotDay:days[1].key});click({slotTime:'3'});assert.equal(input.value,'3');assert.equal(button.disabled,false);
 await directory.reschedule(form,{doctor_id:99},async()=>[],esc);
 assert.ok(button.disabled);assert.match(host.innerHTML,/No upcoming appointment times/);
 assert.match(html,/DoctorDirectory\.pickerFields/);
});
test('worker-linked doctor cards identify verified records and use public professional details',()=>{
 const linked={...doctor,linked_worker:true,worker_verified:true,languages_spoken:['bn','en'],service_area:'Hooghly, West Bengal'};
 const markup=directory.card(linked,false,esc);
 assert.ok(markup.includes('Admin-verified healthcare worker'));
 assert.ok(markup.includes('Hooghly, West Bengal'));
 assert.ok(markup.includes('Languages:'));
 assert.ok(!directory.card(doctor,false,esc).includes('Admin-verified'));
 assert.ok(directory.card({...linked,worker_verified:false,is_active:false,available_slots:0},true,esc).includes('not verified or inactive'));
 assert.match(source,/identityFields\.forEach\(k=>form\.elements\[k\]\.readOnly=true\)/);
});


test('appointment request doctor editor uses the Add label without a plus prefix',()=>{
 assert.match(source,/ownOnly\?'Edit my appointment profile':'Add external doctor \/ edit profile'/);
 assert.doesNotMatch(source,/\+ Add external doctor/);
 assert.match(html,/appointment-directory\.js\?v=2/);
 assert.match(fs.readFileSync('frontend/service-worker.js','utf8'),/appointment-directory\.js\?v=2/);
});
