/* Admin operational monitoring. Only aggregate values are rendered. */
(function(root) {
  'use strict';
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const num = v => v == null ? '—' : Number(v).toLocaleString('en-IN',{maximumFractionDigits:2});
  const time = v => v && !Number.isNaN(+new Date(v)) ? new Date(v).toLocaleString('en-IN',{dateStyle:'medium',timeStyle:'short'}) : 'Not checked';
  const statusLabels = {healthy:'Healthy',unavailable:'Unavailable',stale:'Check overdue',not_checked:'Not checked',not_configured:'Not configured',demo:'Demo mode',unknown:'Unknown',configured:'Configured'};
  const badge = status => '<span class="sm-badge sm-'+(status==='healthy'?'ok':status==='unavailable'?'bad':status==='configured'?'info':'warn')+'">'+esc(statusLabels[status]||'Unknown')+'</span>';
  function duration(seconds) {
    if (seconds == null) return '—';
    const s=Math.max(0,Math.floor(seconds)), d=Math.floor(s/86400), h=Math.floor(s%86400/3600), m=Math.floor(s%3600/60);
    return (d?d+'d ':'')+(d||h?h+'h ':'')+(d||h||m?m+'m':s+'s');
  }
  function metric(label,value,detail) {
    return '<article class="sm-metric"><span>'+esc(label)+'</span><strong>'+esc(value)+'</strong><small>'+esc(detail)+'</small></article>';
  }
  function service(label,state,body,meta='') {
    return '<article class="sm-service"><div class="sm-service-top"><h3>'+esc(label)+'</h3>'+badge(state)+'</div><p>'+esc(body)+'</p>'+(meta?'<small>'+esc(meta)+'</small>':'')+'</article>';
  }
  function trend(performance) {
    if (!performance || !performance.requests) return '<p class="sm-empty">No API requests recorded in this period.</p>';
    const items=performance.trend||[], max=Math.max(1,...items.map(x=>Number(x.requests)||0));
    return '<div class="sm-chart" role="img" aria-label="API request volume by interval; red segments are server errors">'+items.map(item=>{
      const requests=Math.max(0,Number(item.requests)||0), errors=Math.min(requests,Math.max(0,Number(item.server_errors)||0));
      const title=time(item.start)+': '+num(requests)+' requests, '+num(errors)+' server errors';
      return '<div class="sm-chart-col" title="'+esc(title)+'"><div class="sm-chart-rail"><div class="sm-chart-bar" style="height:'+(100*requests/max)+'%"><i style="height:'+(requests?100*errors/requests:0)+'%"></i></div></div><span>'+num(requests)+'</span></div>';
    }).join('')+'</div><div class="sm-chart-labels"><span>'+esc(time(items[0]?.start))+'</span><span>'+esc(time(items.at(-1)?.start))+'</span></div><div class="sm-legend"><span><i></i> Requests</span><span><i></i> Server errors</span></div>';
  }
  function content(data) {
    const p=data.performance, s=data.server||{}, db=data.database||{}, ai=data.ai||{}, n=data.notifications||{}, scheduler=n.scheduler||{};
    const aiDetail=ai.detail|| (ai.status==='demo'?'External AI is not enabled.':ai.configured?'Run an AI model access check.':'AI credentials are missing.');
    const scheduleDetail=scheduler.detail|| (scheduler.mode==='external'?'Waiting for an external scheduler run.':'Waiting for the first scheduled run.');
    return '<div class="sm-metrics">'+
      metric('API requests',num(p?.requests),'Selected period')+
      metric('Mean response time',p?.average_latency_ms==null?'—':num(p.average_latency_ms)+' ms',p?.max_latency_ms==null?'No measurements':'Max '+num(p.max_latency_ms)+' ms')+
      metric('Server error rate',p?.server_error_rate==null?'—':num(p.server_error_rate)+'%',num(p?.server_errors)+' server errors (5xx)')+
      metric('Client errors',num(p?.client_errors),'4xx responses')+'</div>'+
      '<section class="sm-panel"><header><h3>API traffic</h3><small>'+esc(p?(p.hours===1?'Last hour':p.hours===168?'Last 7 days':'Last '+p.hours+' hours'):'Metrics unavailable')+'</small></header>'+trend(p)+'</section>'+
      '<section class="sm-panel"><header><h3>Service health</h3></header><div class="sm-services">'+
      service('Application server',s.status,s.mode==='serverless'?'Serverless instance':'Always-on instance','Current instance uptime: '+duration(s.instance_uptime_seconds))+
      service('Database',db.status,db.status==='healthy'?'Connection query succeeded.':'Connection check failed.',db.latency_ms==null?'':num(db.latency_ms)+' ms check latency')+
      service('AI service',ai.status,aiDetail,'Last check: '+time(ai.checked_at))+
      service('Reminder scheduler',scheduler.status,scheduleDetail,(scheduler.mode==='external'?'External cron':'Local scheduler')+' · '+time(scheduler.checked_at))+
      service('Web Push',n.web_push_configured?'configured':'not_configured',num(n.device_subscriptions)+' registered subscriptions','Delivery not verified')+
      service('Caregiver SMS',n.sms_configured?'configured':'not_configured',n.sms_configured?'SMS provider credentials set.':'SMS provider credentials missing.','Delivery not verified')+
      '</div><div class="sm-actions"><button type="button" id="sm-check-ai"'+(!ai.configured?' disabled':'')+'>Test AI connection</button><button type="button" id="sm-activity">View activity logs</button></div></section>'+
      '<details class="sm-scope"><summary>About these measurements</summary><p>API traffic is counted across instances sharing this database, starting when monitoring is enabled. Requests that cannot be recorded during database outages and errors before the app receives a request are not counted. Response time measures application processing to response headers. Uptime is for the answering instance, not deployment-wide availability. AI checks model access only; they do not test generation or quota. Scheduler checks become overdue after five minutes. Push and SMS configuration does not confirm delivery.</p><p>Anonymous minute totals are retained for up to '+esc(data.retention_days)+' days. No request content, patient data, or credentials are stored.</p></details>';
  }
  async function render({main,api,isCurrent,go}) {
    main.innerHTML='<section class="sm-page"><header class="sm-heading"><div><h2>System Monitoring</h2><p id="sm-updated" role="status">Checking system…</p></div><div class="sm-controls"><label>Period<select id="sm-period"><option value="1">Last hour</option><option value="24" selected>Last 24 hours</option><option value="168">Last 7 days</option></select></label><button type="button" id="sm-refresh" class="pri">↻ Refresh</button></div></header><p class="err" id="sm-error" role="alert" hidden></p><div id="sm-body"><p class="empty">Loading system measurements…</p></div></section>';
    const page=main.querySelector('.sm-page'), q=id=>page.querySelector('#sm-'+id);
    let generation=0, timer=null, probing=false;
    const active=()=>isCurrent()&&page.isConnected;
    function schedule() { clearTimeout(timer); if(active()) timer=setTimeout(()=>{if(!active())return;if(document.hidden||probing){schedule();return;}load();},30000); }
    async function load() {
      clearTimeout(timer);
      const version=++generation, hours=q('period').value;
      q('refresh').disabled=true;
      q('error').hidden=true;
      q('updated').textContent='Checking system…';
      try {
        const data=await api('/admin/system-monitoring?hours='+encodeURIComponent(hours),{timeout:15000});
        if(!active()||version!==generation)return;
        q('body').innerHTML=content(data);
        q('updated').textContent='Updated '+time(data.checked_at);
        q('activity').onclick=()=>go('activityLogs');
        q('check-ai').onclick=async()=>{
          if(probing)return;
          probing=true;clearTimeout(timer);
          const button=q('check-ai');button.disabled=true;button.textContent='Checking…';
          try {
            const result=await api('/admin/system-monitoring/check-ai',{method:'POST',timeout:15000});
            if(active()){ await load(); const err=q('error'); if(result.status==='unavailable'){err.textContent=result.detail;err.hidden=false;} }
          } catch(error) {if(active()){q('error').textContent=error.message||'AI check failed.';q('error').hidden=false;}}
          finally {probing=false;if(active()&&button.isConnected){button.disabled=false;button.textContent='Test AI connection';}schedule();}
        };
      } catch(error) {
        if(!active()||version!==generation)return;
        q('body').innerHTML='<p class="empty">Current system status is unavailable. Retry when the server is reachable.</p>';
        q('updated').textContent='Unable to refresh';
        q('error').textContent=error.message||'System monitoring is unavailable.';
        q('error').hidden=false;
      } finally {if(active()&&version===generation){q('refresh').disabled=false;schedule();}}
    }
    q('refresh').onclick=load;q('period').onchange=load;
    await load();
  }
  const exports={render,content,trend,duration};
  if(typeof module!=='undefined'&&module.exports)module.exports=exports;
  else root.SystemMonitoring=exports;
})(typeof window!=='undefined'?window:globalThis);
