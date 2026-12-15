/* Staff-published doctors and real appointment slots. No fabricated providers. */
const DoctorDirectory = (() => {
  const root='/appointments/doctors';
  const date=value=>new Date(value).toLocaleDateString(undefined,{weekday:'short',month:'short',day:'numeric',year:'numeric'});
  const time=value=>new Date(value).toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit',timeZoneName:'short'});
  const local=value=>{const d=new Date(value);return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);};
  const slotLabel=s=>date(s.starts_at)+' · '+time(s.starts_at)+' – '+time(s.ends_at);
  const shortTime=value=>new Date(value).toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit',hour12:true});
  const dateKey=value=>local(value).slice(0,10);
  const pickerFields='<input type="hidden" name="slot_id" value=""><div data-slot-picker class="slot-picker"><p class="note">Loading appointment availability…</p></div>';
  function slotDays(slots,excludedId=null,now=Date.now()){
    const days=new Map();
    const upcoming=slots.filter(s=>Number.isFinite(new Date(s.starts_at).getTime())&&new Date(s.starts_at).getTime()>now).sort((a,b)=>new Date(a.starts_at)-new Date(b.starts_at));
    for(const slot of upcoming){
      const key=dateKey(slot.starts_at);
      if(!days.has(key))days.set(key,{key,date:slot.starts_at,slots:[]});
      days.get(key).slots.push({...slot,unavailable:Boolean(slot.booked)||Number(slot.id)===Number(excludedId)});
    }
    return [...days.values()];
  }
  function mountSlotPicker(form,slots,esc,excludedId=null){
    const host=form.querySelector('[data-slot-picker]'),input=form.elements.slot_id,submit=form.querySelector('[type=submit]');
    const days=slotDays(slots,excludedId);
    let selectedDay=(days.find(day=>day.slots.some(s=>!s.unavailable))||days[0])?.key,selected=null;
    input.value='';submit.disabled=true;
    if(!days.length){host.innerHTML='<p class="empty">No upcoming appointment times are published. Check again later.</p>';host.onclick=null;return;}
    function draw(){
      const oldStrip=host.querySelector('.slot-date-strip'),scrollLeft=oldStrip?.scrollLeft||0;
      const day=days.find(d=>d.key===selectedDay);
      const dates=days.map(d=>{
        const label=new Date(d.date),count=d.slots.filter(s=>!s.unavailable).length;
        return '<button type="button" class="slot-date-choice" data-slot-day="'+esc(d.key)+'" aria-pressed="'+String(d.key===selectedDay)+'" aria-label="'+esc(date(d.date)+', '+count+' available')+'"><span>'+esc(label.toLocaleDateString(undefined,{weekday:'short'}))+'</span><b>'+esc(label.toLocaleDateString(undefined,{day:'numeric'}))+'</b><small>'+esc(label.toLocaleDateString(undefined,{month:'short',year:'numeric'}))+'</small><em>'+ (count?count+' open':'Full')+'</em></button>';
      }).join('');
      const groups=[['Morning',s=>new Date(s.starts_at).getHours()<12],['Afternoon',s=>new Date(s.starts_at).getHours()>=12&&new Date(s.starts_at).getHours()<17],['Evening',s=>new Date(s.starts_at).getHours()>=17]];
      const times=groups.map(([name,match])=>{
        const members=day.slots.filter(match);if(!members.length)return '';
        return '<section class="slot-time-section"><h5>'+name+'</h5><div class="slot-time-grid">'+members.map(s=>{
          const active=selected===Number(s.id),label=s.unavailable?'Booked':active?'Selected':'Available';
          return '<button type="button" class="slot-time-choice" data-slot-time="'+Number(s.id)+'" aria-pressed="'+String(active)+'" '+(s.unavailable?'disabled':'')+' aria-label="'+esc(shortTime(s.starts_at)+' to '+shortTime(s.ends_at)+', '+label)+'"><b>'+esc(shortTime(s.starts_at))+'</b><small>to '+esc(shortTime(s.ends_at))+'</small><span>'+label+'</span></button>';
        }).join('')+'</div></section>';
      }).join('');
      const booked=day.slots.filter(s=>s.unavailable).length;
      const chosen=day.slots.find(s=>Number(s.id)===selected&&!s.unavailable);
      input.value=chosen?String(chosen.id):'';submit.disabled=!chosen||form.dataset.submitting==='true';
      host.innerHTML='<div class="slot-picker-head"><h4>Select a date</h4><small>Times in your device’s time zone</small></div><div class="slot-date-strip" role="group" aria-label="Appointment dates">'+dates+'</div><div class="slot-picker-head slot-picker-times"><div><h4>'+esc(date(day.date))+'</h4><p class="note">'+(day.slots.length-booked)+' available · '+booked+' booked</p></div><div class="slot-legend"><span class="slot-key open">Available</span><span class="slot-key selected">Selected</span><span class="slot-key booked">Booked</span></div></div>'+times+'<div class="slot-selection-summary" data-chosen="'+String(Boolean(chosen))+'" role="status">'+(chosen?'<b>Selected appointment</b><span>'+esc(slotLabel(chosen))+'</span>':'<span>'+ (booked===day.slots.length?'All slots on this date are booked. Choose another date.':'Choose an available time to continue.')+'</span>')+'</div>';
      const strip=host.querySelector('.slot-date-strip');if(strip)strip.scrollLeft=scrollLeft;
    }
    host.onclick=e=>{
      if(form.dataset.submitting==='true')return;
      const target=e.target.closest('button[data-slot-day],button[data-slot-time]');
      if(!target||target.disabled)return;
      if(target.dataset.slotDay){
        if(!days.some(d=>d.key===target.dataset.slotDay))return;
        if(selectedDay!==target.dataset.slotDay){selectedDay=target.dataset.slotDay;selected=null;}
        draw();host.querySelector('[data-slot-day="'+selectedDay+'"]')?.focus({preventScroll:true});return;
      }
      const slot=days.find(d=>d.key===selectedDay).slots.find(s=>Number(s.id)===Number(target.dataset.slotTime));
      if(!slot||slot.unavailable||new Date(slot.starts_at).getTime()<=Date.now())return;
      selected=Number(slot.id);draw();host.querySelector('[data-slot-time="'+selected+'"]')?.focus({preventScroll:true});
    };
    draw();
  }
  const live=el=>el.isConnected!==false;
  const fields=['name','specialty','facility_name','qualification','address','registration_number'];
  const identityFields=['name','facility_name','registration_number'];
  function card(d,staff,esc){
    const initials=String(d.name||'').trim().replace(/^Dr\.?\s+/i,'').split(/\s+/).slice(0,2).map(x=>x[0]).join('').toUpperCase();
    return '<article class="doctor-card"><div class="doctor-card-head"><span class="doctor-avatar" aria-hidden="true">'+esc(initials||'Dr')+'</span><div><h3>'+esc(d.name)+'</h3><b class="doctor-specialty">'+esc(d.specialty)+'</b>'+(d.qualification?'<small>'+esc(d.qualification)+'</small>':'')+(d.linked_worker?'<small class="doctor-linked">'+(d.worker_verified?'✓ Admin-verified doctor':'Linked doctor · not verified or inactive')+'</small>':'')+'</div></div><p class="doctor-location"><b>'+esc(d.facility_name)+'</b>'+(d.address?'<small>'+esc(d.address)+'</small>':'')+(d.service_area?'<small>'+esc(d.service_area)+'</small>':'')+'</p>'+(d.registration_number?'<small>Registration: '+esc(d.registration_number)+'</small>':'')+(d.languages_spoken?.length?'<small>Languages: '+esc(d.languages_spoken.map(code=>{try{return new Intl.DisplayNames([navigator.language||'en'],{type:'language'}).of(code)||code;}catch{return code;}}).join(', '))+'</small>':'')+'<div class="doctor-availability"><span class="doctor-dot" data-available="'+String(d.is_active&&d.available_slots>0)+'"></span><span>'+(!d.is_active?'Not accepting bookings':d.available_slots>0?Number(d.available_slots)+' available slot'+(d.available_slots===1?'':'s'):'No available slots')+'</span></div>'+(d.next_available?'<p class="doctor-next">Next: '+esc(date(d.next_available)+' · '+time(d.next_available))+'</p>':'')+'<div class="doctor-actions">'+(staff?(d.can_manage?'<button type="button" data-edit="'+Number(d.id)+'">Edit doctor</button><button type="button" class="pri" data-doctor="'+Number(d.id)+'">Manage timing</button>':'<button type="button" data-doctor="'+Number(d.id)+'">View timing</button>'):'<button type="button" class="pri" data-doctor="'+Number(d.id)+'" '+(!d.is_active?'disabled':'')+'>'+(d.available_slots?'View times & book':'View schedule')+'</button>')+'</div></article>';
  }
  function manageForm(ownOnly=false){
    return '<details class="doctor-editor"><summary>'+ (ownOnly?'Edit my appointment profile':'Add external doctor / edit profile')+'</summary><form id="doctor-profile-form"><div class="appt-form-grid"><label>Doctor name <input name="name" required maxlength="150" placeholder="Doctor’s full name"></label><label>Specialty <input name="specialty" required maxlength="100" placeholder="e.g. General medicine"></label><label>Clinic / hospital <input name="facility_name" required maxlength="200"></label><label>Qualification (optional)<input name="qualification" maxlength="150"></label><label>Registration number (optional)<input name="registration_number" maxlength="100"></label><label>Clinic address (optional)<input name="address" maxlength="300"></label></div><label class="doctor-active"><input type="checkbox" name="is_active" checked> Accept new appointment bookings</label><div class="doctor-actions"><button type="submit" class="pri">Save doctor</button><button type="button" id="doctor-editor-reset">'+(ownOnly?'Cancel':'Clear form')+'</button></div><small id="doctor-editor-note">Verified doctors from Healthcare Worker Records appear automatically. Add external doctors only when needed; confirm availability before publishing slots.</small></form></details>';
  }
  async function render(host,{api,esc,toast,staff,complete,ownOnly=false}){
    if(!host)return;
    host.innerHTML='<p class="note">Loading doctor directory…</p>';
    let directory;
    try{directory=await api(root+(ownOnly?'?mine=true':''));}catch(error){if(live(host))host.innerHTML='<p class="err">'+esc(error.message)+'</p>';return;}
    if(!live(host))return;
    const doctors=Array.isArray(directory.items)?directory.items:[],manager=staff&&directory.can_manage&&(!ownOnly||doctors.some(d=>d.can_manage));
    host.innerHTML=(manager&&!ownOnly?manageForm():'')+'<div class="doctor-search">'+(ownOnly?'':'<label>Find a doctor<input type="search" id="doctor-search" placeholder="Search name, specialty or clinic"></label>')+'<button type="button" id="doctor-refresh">Refresh availability</button></div><div class="doctor-grid" id="doctor-grid"></div>'+(manager&&ownOnly?manageForm(true):'')+'<div id="doctor-schedule" aria-live="polite"></div>';
    const el=s=>host.querySelector(s),grid=el('#doctor-grid'),schedule=el('#doctor-schedule');
    let generation=0;
    function draw(){
      const q=el('#doctor-search')?.value.trim().toLowerCase() || '';
      const matches=doctors.filter(d=>[d.name,d.specialty,d.facility_name,d.address,d.qualification,d.service_area].some(v=>String(v||'').toLowerCase().includes(q)));
      grid.innerHTML=matches.map(d=>card(d,staff,esc)).join('')||'<p class="empty">'+(doctors.length?'No matching doctors. Try another search.':ownOnly?'Your verified doctor profile is not linked yet. Ask the administrator to verify your doctor record, then refresh.':staff?'No doctors listed yet. Verify an active worker with type Doctor in Healthcare Worker Records or add an external provider.':'No doctors are listed yet. Please check again after the care team verifies or adds a doctor.')+'</p>';
    }
    draw();
    if (!ownOnly) el('#doctor-search').oninput=draw;
    el('#doctor-refresh').onclick=()=>render(host,{api,esc,toast,staff,complete,ownOnly});
    if(manager){
      const form=el('#doctor-profile-form'),editor=form.closest('details'),note=el('#doctor-editor-note');
      const reset=()=>{form.reset();delete form.dataset.id;form.elements.is_active.checked=true;identityFields.forEach(k=>form.elements[k].readOnly=false);note.textContent='Verified doctors from Healthcare Worker Records appear automatically. Add external doctors only when needed; confirm availability before publishing slots.';};
      const fill=d=>{reset();form.dataset.id=String(d.id);fields.forEach(k=>form.elements[k].value=d[k]||'');form.elements.is_active.checked=d.accepting_bookings??d.is_active;
        if(d.linked_worker){identityFields.forEach(k=>form.elements[k].readOnly=true);note.textContent=ownOnly?'Your name, facility and registration number come from your verified doctor profile. Update your specialty, qualification and clinic address here.':'Name, facility and registration number come from Healthcare Worker Records. Add specialty, qualification and clinic address here.';}};
      const ownDoctor=ownOnly?doctors.find(d=>d.can_manage):null;
      if(ownDoctor)fill(ownDoctor);
      el('#doctor-editor-reset').onclick=()=>{if(ownDoctor){fill(ownDoctor);editor.open=false;}else reset();};
      form.onsubmit=async e=>{
        e.preventDefault();const button=form.querySelector('[type=submit]');if(button.disabled||(ownOnly&&!form.dataset.id))return;button.disabled=true;
        const payload=Object.fromEntries(fields.map(k=>[k,form.elements[k].value.trim()||null]));payload.is_active=form.elements.is_active.checked;
        try{
          await api(root+(form.dataset.id?'/'+form.dataset.id:''),{method:form.dataset.id?'PUT':'POST',json:payload});
          toast('Doctor profile saved');if(live(host))await render(host,{api,esc,toast,staff,complete,ownOnly});
        }catch(error){toast(error.message,1);button.disabled=false;}
      };
      grid.addEventListener('click',e=>{
        const button=e.target.closest('[data-edit]');if(!button)return;
        const d=doctors.find(row=>row.id===Number(button.dataset.edit));if(!d?.can_manage)return;
        fill(d);
        editor.open=true;editor.scrollIntoView({block:'nearest',behavior:'smooth'});form.elements.name.focus();
      });
    }
    async function openDoctor(d,scroll=true){
      const id=++generation,canManage=staff&&d.can_manage;
      schedule.innerHTML='<section class="doctor-schedule-panel"><h3>'+esc(d.name)+'</h3><p class="note">Loading appointment times…</p></section>';
      let slots;
      try{slots=await api(root+'/'+Number(d.id)+'/slots'+(canManage?'?manage=true':!staff?'?include_booked=true':''));}
      catch(error){if(id===generation&&live(schedule))schedule.innerHTML='<p class="err">'+esc(error.message)+'</p>';return;}
      if(id!==generation||!live(schedule))return;
      const hasFuture=slots.some(s=>new Date(s.starts_at).getTime()>Date.now());
      const slotList=slots.map(s=>'<div class="doctor-slot-row"><span>'+esc(slotLabel(s))+'</span><small>'+ (s.booked?'Reserved':'Available')+'</small>'+(canManage&&!s.booked?'<button type="button" data-remove="'+Number(s.id)+'" aria-label="Remove available slot">Remove</button>':'')+'</div>').join('');
      const range=canManage&&d.is_active?'<form id="doctor-slots-form"><h4>Publish appointment timing</h4><div class="appt-form-grid"><label>Start date and time<input type="datetime-local" name="starts_at" min="'+local(Date.now()+60000)+'" required></label><label>End date and time<input type="datetime-local" name="ends_at" min="'+local(Date.now()+60000)+'" required></label><label>Minutes per visit<select name="duration_minutes"><option value="15">15 minutes</option><option value="20">20 minutes</option><option value="30" selected>30 minutes</option><option value="45">45 minutes</option><option value="60">60 minutes</option></select></label></div><p class="note">Publish only confirmed provider availability. Times use your device time zone.</p><button type="submit" class="pri">Publish slots</button></form>':'';
      const booking=!staff&&hasFuture?'<form id="doctor-book-form">'+pickerFields+'<label>Reason for visit (optional)<textarea name="visit_reason" maxlength="300" rows="2"></textarea></label><p class="note">Your selected slot is reserved when you send the request. Your care team must confirm the visit.</p><button type="submit" class="pri" disabled>Request appointment</button></form>':'';
      const scheduleNotice=ownOnly&&!range?'<p class="note">'+(!d.worker_verified?'Your doctor record must be verified by the administrator before publishing times.':!canManage?'The administrator must grant Manage appointments permission before you can publish times.':'Enable Accept new appointment bookings in Edit my appointment profile before publishing times.')+'</p>':'';
      schedule.innerHTML='<section class="doctor-schedule-panel"><div class="doctor-schedule-title"><div><h3>'+esc(d.name)+'</h3><p class="note">'+esc(d.specialty+' · '+d.facility_name)+'</p></div><button type="button" id="doctor-close">Close</button></div>'+scheduleNotice+range+(!staff?booking:'')+(staff?'<h4>Upcoming appointment timing</h4><div class="doctor-slot-list">'+(slotList||'<p class="note">No future times published.</p>')+'</div>':!hasFuture?'<p class="empty">No upcoming times are published. Check another doctor or refresh availability.</p>':'')+'</section>';
      const close=el('#doctor-close');close.onclick=()=>{generation++;schedule.replaceChildren();};
      if(scroll)schedule.scrollIntoView({block:'nearest',behavior:'smooth'});
      const form=el('#doctor-book-form');
      if(form){
        mountSlotPicker(form,slots,esc);
        form.onsubmit=async e=>{
          e.preventDefault();const button=form.querySelector('[type=submit]');if(button.disabled||form.dataset.submitting==='true'||!form.elements.slot_id.value)return;
          form.dataset.submitting='true';button.disabled=true;
          try{await api('/appointments',{method:'POST',json:{slot_id:Number(form.elements.slot_id.value),visit_reason:form.elements.visit_reason.value.trim()||null}});await complete('Appointment requested');}
          catch(error){toast(error.message,1);if(live(host)&&generation===id)await openDoctor(d);}
          finally{delete form.dataset.submitting;}
        };
      }
      const rangeForm=el('#doctor-slots-form');
      if(rangeForm)rangeForm.onsubmit=async e=>{
        e.preventDefault();const button=rangeForm.querySelector('[type=submit]');if(button.disabled)return;button.disabled=true;
        try{const f=rangeForm.elements;await api(root+'/'+d.id+'/slots',{method:'POST',json:{starts_at:new Date(f.starts_at.value).toISOString(),ends_at:new Date(f.ends_at.value).toISOString(),duration_minutes:Number(f.duration_minutes.value)}});toast('Appointment times published');if(live(host)){await render(host,{api,esc,toast,staff,complete,ownOnly});}}
        catch(error){toast(error.message,1);button.disabled=false;}
      };
      schedule.querySelectorAll('[data-remove]').forEach(button=>button.onclick=async()=>{
        if(!confirm('Remove this available time?'))return;button.disabled=true;
        try{await api(root+'/'+d.id+'/slots/'+Number(button.dataset.remove),{method:'DELETE'});toast('Slot removed');if(live(host))await render(host,{api,esc,toast,staff,complete,ownOnly});}
        catch(error){toast(error.message,1);button.disabled=false;}
      });
    }
    grid.addEventListener('click',e=>{const button=e.target.closest('[data-doctor]');if(!button||button.disabled)return;const d=doctors.find(row=>row.id===Number(button.dataset.doctor));if(d)openDoctor(d);});
    if(ownOnly&&doctors.length===1)await openDoctor(doctors[0],false);
  }
  async function reschedule(form,appointment,api,esc){
    const picker=form.querySelector('[data-slot-picker]'),input=form.elements.slot_id,button=form.querySelector('[type=submit]');
    input.value='';button.disabled=true;picker.onclick=null;picker.innerHTML='<p class="note">Loading appointment availability…</p>';
    try{
      const slots=await api(root+'/'+Number(appointment.doctor_id)+'/slots?include_booked=true');
      if(!live(form))return;
      mountSlotPicker(form,slots,esc,appointment.slot_id);
    }catch(error){if(live(form))picker.innerHTML='<p class="err">'+esc(error.message)+'</p>';}
  }
  return {render,reschedule,card,pickerFields,mountSlotPicker,slotDays};

})();
