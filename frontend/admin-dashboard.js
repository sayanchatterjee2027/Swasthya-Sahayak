/* Admin overview: charts and counts come exclusively from the authorized API. */
const AdminDashboard = (() => {
  const number=n=>Number(n||0).toLocaleString();
  const responsiveCopy=(desktop,mobile)=>'<span class="dash-desktop-copy">'+desktop+'</span><span class="dash-mobile-copy">'+mobile+'</span>';
  const labels={patients:'New patients',workers:'New healthcare workers',appointments:'Appointment requests created',prescriptions:'Prescriptions',medical_reports:'Reports',discharge_summaries:'Discharge summaries',documents:'Documents',reminders:'Medication reminders',health_content:'Health content',ai_conversations:'AI conversations'};
  const recordLinks={prescriptions:'prescriptions',medical_reports:'reports',discharge_summaries:'discharge',documents:'documents',reminders:'reminders',health_content:'content',ai_conversations:'sahajjo'};
  const statusLabels={requested:'Requested',confirmed:'Confirmed',completed:'Completed',declined:'Declined',cancelled:'Cancelled',no_show:'No-show'};
  const workerLabels={asha:'ASHA',anm:'ANM',nurse:'Nurse',doctor:'Doctor',pharmacist:'Pharmacist',other:'Other'};
  let days=30;
  const pct=(x,total)=>total?Math.max(0,Math.min(100,100*Number(x)/Number(total))):0;
  const csvCell=x=>'"'+String(x??'').replace(/"/g,'""')+'"';
  function csv(data){
    const rows=[['Scope','Metric','Count'],['All time','Patients',data.patients.total],['All time','Active patients',data.patients.active],['All time','Allocated patients',data.patients.allocated],['All time','Healthcare workers',data.workers.total],['All time','Verified workers',data.workers.verified],['All time','Appointments',data.appointments.total],['All time','Active diagnostic centres',data.facilities.diagnostic_centres],['All time','Active facility listings',data.facilities.active]];
    for(const [k,v] of Object.entries(data.records))rows.push(['All time',labels[k]||k,v]);
    for(const [k,v] of Object.entries(data.pending))rows.push(['Current queue',k.replace(/_/g,' '),v]);
    for(const [k,v] of Object.entries(data.activity))rows.push(['Last '+data.days+' days',labels[k]||k,v]);
    return rows.map(r=>r.map(csvCell).join(',')).join('\r\n');
  }
  function exportCSV(data){
    const url=URL.createObjectURL(new Blob([csv(data)],{type:'text/csv;charset=utf-8'}));
    const a=document.createElement('a');a.href=url;a.download='swasthya-admin-summary-'+data.days+'-days.csv';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  async function render({main,api,esc,go,openPatient,openWorker,isCurrent,toast,langs,ico}){
    const id=Symbol(), requestedDays=days;main._adminDashboardRequest=id;
    const existing=main.querySelector('.admin-dashboard');
    const current=()=>isCurrent()&&main._adminDashboardRequest===id;
    if(existing){
      existing.querySelector('#ad-status').textContent='Updating activity…';
      existing.querySelector('#ad-export').disabled=true;
    }
    let data;
    try{data=await api('/admin/dashboard?days='+requestedDays,{timeout:15000});}
    catch(e){
      if(!current())return;
      if(!existing || !existing.isConnected)throw e;
      days=existing._dashboardData.days;
      existing.querySelector('#ad-period').value=String(days);
      existing.querySelector('#ad-status').textContent='Update failed. Please try again.';
      existing.querySelector('#ad-export').disabled=false;
      toast(e.message,1);
      return;
    }
    if(!current())return;
    const {patients:p,workers:w,appointments:a,facilities:f,records:r,pending:q,activity}=data;
    const kpi=(title,value,caption,icon,route,tone,compactCaption=caption)=>'<button type="button" class="ad-kpi '+tone+'" data-route="'+route+'"><div><span>'+title+'</span><strong>'+number(value)+'</strong><small>'+responsiveCopy(caption,compactCaption)+'</small></div><i>'+ico(icon)+'</i></button>';
    const barItems=(items,total)=>items.map(([name,value,color])=>'<div class="ad-progress-row"><div><span>'+esc(name)+'</span><b>'+number(value)+'</b></div><div class="ad-track"><i style="width:'+pct(value,total)+'%;background:'+color+'"></i></div></div>').join('');
    const typeItems=Object.entries({...{asha:0,anm:0,doctor:0,nurse:0,pharmacist:0,other:0},...w.by_type});
    const max=Math.max(1,...typeItems.map(([,v])=>v));
    const types=typeItems.map(([key,v])=>'<div class="ad-bar-col"><b>'+number(v)+'</b><div class="ad-bar-rail"><i style="height:'+pct(v,max)+'%"></i></div><span>'+esc(workerLabels[key]||key)+'</span></div>').join('');
    const pShare=pct(p.allocated,p.total);
    const donut='<div class="ad-patient-chart"><div class="ad-donut" role="img" aria-label="'+number(p.allocated)+' allocated, '+number(p.unallocated)+' unallocated" style="--share:'+(p.total?pShare:0)+'%;--remaining:'+(p.total?'#9fb8c5':'var(--line)')+'"><div><strong>'+number(p.total)+'</strong><span>Total patients</span></div></div><div class="ad-legend"><div><i></i><span>Allocated</span><b>'+number(p.allocated)+'</b></div><div><i class="ad-slate"></i><span>Unallocated</span><b>'+number(p.unallocated)+'</b></div><div><span>Active accounts</span><b>'+number(p.active)+'</b></div><div><span>Inactive accounts</span><b>'+number(p.total-p.active)+'</b></div></div></div>';
    const actions=[
      ['Patient registrations',q.patient_signups,'patient'],
      ['Worker registrations',q.worker_signups,'worker'],
      ['Worker verification',q.worker_verification,'workerProfiles'],
      ['Password resets',q.password_resets,'reset'],
      ['Appointment requests',q.appointment_requests,'appointments']
    ];
    const total=actions.reduce((sum,[,count])=>sum+count,0);
    const queue=actions.map(([name,count,key])=>{
      const target=['appointments','workerProfiles'].includes(key)
        ? 'data-route="'+key+'"' : 'data-review="'+key+'" aria-expanded="false" aria-controls="ad-review"';
      return '<button class="ad-queue-row" '+target+' type="button"><span>'+name+'</span><b class="'+(count?'ad-attention':'')+'">'+number(count)+'</b><span aria-hidden="true">›</span></button>';
    }).join('');
    const approvals='<section class="ad-panel ad-approvals"><header><div><h3>Pending approvals ('+number(total)+')</h3><p class="dash-desktop-copy">'+
      (total?'Select a category to review requests.':'No approvals are waiting for you.')+
      '</p></div></header><div class="ad-queues">'+queue+'</div><div id="ad-review" aria-live="polite"></div></section>';
    const recordCards=Object.entries(r).map(([key,value])=>{const inner='<span>'+esc(labels[key]||key)+'</span><strong>'+number(value)+'</strong><small>'+responsiveCopy(number(activity[key])+' added in last '+data.days+' days',number(activity[key])+' added')+'</small>';return key==='ai_conversations'?'<div class="ad-record ad-static">'+inner+'</div>':'<button type="button" data-route="'+recordLinks[key]+'" class="ad-record">'+inner+'</button>';}).join('');
    const recent=(rows,worker)=>rows.length?'<div class="ad-table-scroll"><table class="ad-table"><thead><tr><th>Name</th><th>'+(worker?'Role':'Language')+'</th><th>Status</th><th></th></tr></thead><tbody>'+rows.map(u=>'<tr><td><div class="ad-person"><span class="ad-avatar">'+esc(String(u.name||'?').trim().split(/\s+/).slice(0,2).map(x=>x[0]).join('').toUpperCase())+'</span><div><b>'+esc(u.name)+'</b><small>#'+u.id+'</small></div></div></td><td>'+esc(worker?(workerLabels[u.worker_type]||u.worker_type||'Other'):(langs.find(x=>x.code===u.language)?.name||u.language||'—'))+'</td><td><span class="ad-badge '+(u.active?'active':'inactive')+'">'+(u.active?'Active':'Inactive')+'</span>'+(worker?'<small class="ad-verification">'+(u.verified?'Verified':'Not verified')+'</small>':'')+'</td><td><button type="button" class="ad-open" data-'+(worker?'worker':'patient')+'="'+u.id+'">View →</button></td></tr>').join('')+'</tbody></table></div>':'<p class="ad-empty">No accounts yet.</p>';
    const appt=Object.entries(statusLabels).map(([k,label],i)=>[label,a.by_status[k]||0,['#d29731','#167c8b','#34a77d','#7986a0','#d36b6b','#a886c2'][i]]);
    const languageItems=Object.entries(data.languages).sort((x,y)=>y[1]-x[1]).slice(0,5).map(([code,v])=>[langs.find(l=>l.code===code)?.name||code,v,'#4a90a4']);
    const conditions=Object.entries(data.conditions).map(([key,v])=>[key,v,'#6b8cbb']);
    const panel=(title,caption,inner,route,link,compactCaption=caption)=>'<section class="ad-panel"><header><div><h3>'+title+'</h3>'+(compactCaption?'<p>'+responsiveCopy(caption,compactCaption)+'</p>':'<p class="dash-desktop-copy">'+caption+'</p>')+'</div>'+(route?'<button type="button" data-route="'+route+'" class="ad-text-link">'+link+' →</button>':'')+'</header>'+inner+'</section>';
    const header='<header class="ad-heading"><div><span class="ad-eyebrow">ADMINISTRATION · LIVE SYSTEM DATA</span><h2>Dashboard overview</h2><p class="dash-desktop-copy">Monitor your care network and manage Swasthya Sahayak.</p></div><div class="ad-tools"><label>Activity period<select id="ad-period"><option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option><option value="365">Last year</option></select></label><button type="button" id="ad-refresh">↻ Refresh</button><button class="pri" type="button" id="ad-export">Export CSV ↓</button></div><span id="ad-status" role="status" aria-live="polite"></span></header>';
    const body=approvals+'<div class="ad-kpis">'+kpi('Total patients',p.total,number(activity.patients)+' new in last '+data.days+' days','user','users','teal',number(activity.patients)+' new')+kpi('Healthcare workers',w.total,number(w.verified)+' verified · '+number(activity.workers)+' new','users','workerDirectory','blue')+kpi('Appointments',a.total,number(a.upcoming_confirmed)+' upcoming · '+number(activity.appointments)+' new','clock','appointments','violet')+kpi('Medical documents',r.documents,number(activity.documents)+' uploaded in last '+data.days+' days','folder','documents','amber',number(activity.documents)+' uploaded')+'</div><div class="ad-primary">'+panel('Patient allocation','All registered patient accounts',donut,'users','Manage','')+panel('Healthcare workforce',number(w.active)+' active · '+number(w.verified)+' verified', '<div class="ad-bars" role="img" aria-label="'+esc(typeItems.map(([key,v])=>(workerLabels[key]||key)+': '+v).join(', '))+'">'+types+'</div>','workerDirectory','Directory')+'</div><div class="ad-pair">'+panel('Appointment status','All recorded appointment requests',barItems(appt,a.total),'appointments','Review','All time')+panel('Care directory','Staff-maintained facilities only','<div class="ad-directory"><strong>'+number(f.active)+'</strong><span>Active facility listings</span><strong>'+number(f.diagnostic_centres)+'</strong><span>Labs & diagnostic centres</span></div>','labs','Find labs','Staff-maintained listings')+'</div><section class="ad-panel"><header><div><h3>Medical records & services</h3><p>'+responsiveCopy('All-time totals and new activity for the selected period.','Totals · selected-period activity')+'</p></div></header><div class="ad-record-grid">'+recordCards+'</div></section><div class="ad-pair">'+panel('Recent healthcare workers','Latest five registered staff accounts',recent(data.recent_workers,true),'workerDirectory','View all','Latest 5')+panel('Recent patients','Latest five registered patient accounts',recent(data.recent_patients,false),'users','View all','Latest 5')+'</div><div class="ad-pair">'+panel('Patient profile completeness','Recorded information only, not clinical risk',barItems([['Recorded conditions',p.with_conditions,'#4a90a4'],['Allergy information',p.with_allergies,'#9281bf'],['Emergency contact',p.with_emergency_contact,'#34a77d']],p.total)+(conditions.length?'<h4>Most recorded conditions</h4>'+barItems(conditions,p.total):''),null,null,'Recorded details, not clinical risk')+panel('Patient language distribution','Five most common preferred languages',languageItems.length?barItems(languageItems,p.total):'<p class="ad-empty">No language preferences recorded.</p>',null,null,'Top 5')+'</div><footer class="ad-footer">Updated '+esc(new Date(data.generated_at).toLocaleString())+' · '+responsiveCopy('All-time counts are independent of the activity period. No financial or external clinic data is assumed.','Totals: all time · Activity: selected period')+'</footer>';
    // Keep the filter itself mounted even when responses arrive, so an open
    // dropdown is never replaced and the user can change the period at any time.
    if(!existing)main.innerHTML='<section class="admin-dashboard">'+header+'<div class="ad-body"></div></section>';
    const page=main.querySelector('.admin-dashboard'),control=page.querySelector('#ad-period');
    page._dashboardData=data;
    page.querySelector('.ad-body').innerHTML=body;
    if(control.value!==String(data.days))control.value=String(data.days);
    page.querySelector('#ad-status').textContent='';
    page.querySelector('#ad-export').disabled=false;
    const reload=()=>render({main,api,esc,go,openPatient,openWorker,isCurrent,toast,langs,ico});
    control.onchange=()=>{days=Number(control.value);return reload();};
    page.querySelector('#ad-refresh').onclick=()=>{days=Number(control.value);return reload();};
    page.querySelector('#ad-export').onclick=()=>exportCSV(page._dashboardData);
    const review=page.querySelector('#ad-review');
    const buttons=page.querySelectorAll('[data-review]');
    let selection=0;
    buttons.forEach(button=>button.onclick=async()=>{
      const request=++selection, key=button.dataset.review;
      const show=button.getAttribute('aria-expanded')!=='true';
      buttons.forEach(b=>b.setAttribute('aria-expanded',String(show && b===button)));
      review.textContent=show?'Loading requests…':'';
      if(!show)return;
      try {
        const rows=await api(key==='reset'?'/admin/password-reset-requests':'/admin/registration-requests');
        if(!current() || request!==selection || !review.isConnected)return;
        review.innerHTML=key==='reset'?adminResetPanel(rows,true):adminRegistrationPanel(rows,key);
        review.scrollTop=0;
      } catch(error) {
        if(request===selection && review.isConnected)review.textContent='Could not load requests. Please refresh and try again.';
      }
    });
    page.querySelectorAll('[data-route]').forEach(b=>b.onclick=()=>go(b.dataset.route));
    page.querySelectorAll('[data-patient]').forEach(b=>b.onclick=()=>openPatient(Number(b.dataset.patient)));
    page.querySelectorAll('[data-worker]').forEach(b=>b.onclick=()=>openWorker(Number(b.dataset.worker),'workerProfiles'));
  }
  return {render,pct,csv};
})();
