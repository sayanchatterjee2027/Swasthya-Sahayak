const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const {test}=require('node:test');
const html=fs.readFileSync('frontend/index.html','utf8');
const directorySource=fs.readFileSync('frontend/appointment-directory.js','utf8');
const source=html.slice(html.indexOf('async function renderWorkerOwnProfile(){'),html.indexOf('/* ---------- screens ---------- */'));
async function profile(workerType,permissions){
  const main={innerHTML:''},refresh={},directory={},calls=[],renders=[];
  const account={id:4,full_name:'Dr. Test',role:'healthcare_worker',phone:'12345',email:'test@example.com',is_active:true,preferred_language:'en',worker_profile:{worker_type:workerType,facility_name:'Test clinic',is_verified:true,languages_spoken:['en']}};
  const run=vm.runInNewContext(source+'\nrenderWorkerOwnProfile',{
    api:async url=>{calls.push(url);return url==='/users/me'?account:{permissions};},view:'profile',me:account,langs:[{code:'en',name:'English'}],
    MANAGED_PERMISSION_ITEMS:[['manage_appointments','Manage appointments'],['manage_users','Manage users']],
    esc:String,adminUserRoleLabel:u=>u.worker_type==='doctor'?'Doctor':'Healthcare worker',workerRecordFields:()=>'',workerRecordBadges:()=>'',toast:()=>{},
    $:id=>({'#main':main,'#own-profile-refresh':refresh,'#own-doctor-directory':directory})[id],
    DoctorDirectory:{render:async(host,options)=>{renders.push({host,options});}}
  });
  await run();
  assert.deepEqual(calls,['/users/me','/users/me/permissions']);
  return {main,renders,directory};
}
test('doctor profile shows actual permissions and an own-only scheduling panel instead of patient API',async()=>{
  const {main,renders,directory}=await profile('doctor',['manage_appointments']);
  assert.match(main.innerHTML,/My appointment timings/);
  assert.match(main.innerHTML,/Manage appointments: Granted/);
  assert.match(main.innerHTML,/Manage users<\/span><span[^>]*>Not granted/);
  assert.match(main.innerHTML,/Assigned by the administrator · read only/);
  assert.equal(renders.length,1);
  assert.equal(renders[0].host,directory);
  assert.equal(renders[0].options.ownOnly,true);
  assert.match(html,/if\(me.role==='healthcare_worker'\)return renderWorkerOwnProfile\(\);/);
});
test('missing permissions show admin instructions, nurses do not see a doctor schedule',async()=>{
  const denied=await profile('doctor',[]);
  assert.match(denied.main.innerHTML,/Manage appointments: Not granted/);
  assert.match(denied.main.innerHTML,/Ask the administrator to enable Manage appointments/);
  const nurse=await profile('nurse',[]);
  assert.equal(nurse.renders.length,0);
  assert.doesNotMatch(nurse.main.innerHTML,/My appointment timings/);
  assert.match(nurse.main.innerHTML,/My permissions/);
});
test('own schedule requests only the linked provider, defaults to an open schedule, and keeps own scope after refresh',async()=>{
  const directory=vm.runInNewContext(directorySource+'\nDoctorDirectory');
  const calls=[],controls={};
  for(const id of ['#doctor-search','#doctor-refresh','#doctor-grid','#doctor-schedule'])controls[id]={value:'',innerHTML:'',addEventListener(){}};
  const host={isConnected:true,innerHTML:'',querySelector:id=>controls[id]};
  await directory.render(host,{api:async path=>{calls.push(path);return {items:[],can_manage:true};},esc:String,toast(){},staff:true,ownOnly:true});
  assert.deepEqual(calls,['/appointments/doctors?mine=true']);
  assert.doesNotMatch(host.innerHTML,/Add external doctor/);
  assert.match(controls['#doctor-grid'].innerHTML,/verified doctor profile is not linked/);
  await controls['#doctor-refresh'].onclick();
  assert.deepEqual(calls,['/appointments/doctors?mine=true','/appointments/doctors?mine=true']);
  assert.match(directorySource,/if\(ownOnly&&doctors.length===1\)await openDoctor\(doctors\[0\],false\)/);
  assert.match(directorySource,/canManage&&d.is_active\?'<form id="doctor-slots-form"/);
});
test('verified doctor can publish their own schedule from the open profile panel',async()=>{
  const directory=vm.runInNewContext(directorySource+'\nDoctorDirectory');
  const own={id:73,name:'Dr. Timing',specialty:'General medicine',facility_name:'Test Clinic',linked_worker:true,worker_verified:true,is_active:true,accepting_bookings:true,available_slots:0,can_manage:true};
  const editor={open:false},fields=Object.fromEntries(['name','specialty','facility_name','qualification','address','registration_number','is_active'].map(k=>[k,{value:'',readOnly:false,checked:false}]));
  const rangeFields={starts_at:{value:'2035-06-01T09:00'},ends_at:{value:'2035-06-01T10:00'},duration_minutes:{value:'30'}};
  const submit={disabled:false};
  const profileForm={elements:fields,dataset:{},reset(){},closest(){return editor},querySelector:()=>submit};
  const rangeForm={elements:rangeFields,querySelector:()=>submit};
  const controls={'#doctor-search':{value:''},'#doctor-refresh':{},'#doctor-grid':{addEventListener(){}},'#doctor-schedule':{innerHTML:'',querySelectorAll:()=>[]},'#doctor-profile-form':profileForm,'#doctor-editor-note':{},'#doctor-editor-reset':{},'#doctor-close':{},'#doctor-slots-form':rangeForm};
  const host={isConnected:true,innerHTML:'',querySelector:id=>controls[id]||null};
  const calls=[],msgs=[];
  const api=async(path,options)=>{
    calls.push({path,options});
    if(path==='/appointments/doctors?mine=true')return {items:[own],can_manage:true};
    return [];
  };
  await directory.render(host,{api,esc:String,toast:message=>msgs.push(message),staff:true,ownOnly:true});
  assert.equal(profileForm.dataset.id,'73');
  assert.equal(fields.name.value,'Dr. Timing');
  assert.equal(fields.name.readOnly,true);
  assert.match(controls['#doctor-schedule'].innerHTML,/Publish appointment timing/);
  await rangeForm.onsubmit({preventDefault(){}});
  const post=calls.find(call=>call.options?.method==='POST');
  assert.equal(post.path,'/appointments/doctors/73/slots');
  assert.equal(post.options.json.duration_minutes,30);
  assert.equal(post.options.json.starts_at,new Date(rangeFields.starts_at.value).toISOString());
  assert.ok(msgs.includes('Appointment times published'));
  assert.equal(calls.filter(call=>call.path==='/appointments/doctors?mine=true').length,2);
});
