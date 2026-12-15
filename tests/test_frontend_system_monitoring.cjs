const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const sm=require('../frontend/system-monitoring.js');
const index=fs.readFileSync('frontend/index.html','utf8');
const sw=fs.readFileSync('frontend/service-worker.js','utf8');
test('monitoring is a desktop and mobile admin menu route with cached static assets',()=>{
  const nav=index.slice(index.indexOf('const N = me.role'),index.indexOf('const widget=document.getElementById',index.indexOf('const N = me.role')));
  assert.equal((nav.match(/\['systemMonitoring','System Monitoring'\]/g)||[]).length,1);
  assert.match(nav,/\: \[\['stats','Admin Dashboard'\], \['systemMonitoring','System Monitoring'\]/);
  assert.match(index,/async systemMonitoring\(\) \{\s*if\(me.role !== 'admin'\)/);
  for(const path of ['system-monitoring.js','system-monitoring.css']){
    assert.ok(index.includes('/app/'+path));
    assert.ok(sw.includes('/app/'+path));
  }
});
test('monitoring distinguishes unknown data, provider configuration, stale check, and zero requests',()=>{
  const html=sm.content({performance:{hours:24,requests:0,server_errors:0,client_errors:0,server_error_rate:null,average_latency_ms:null,max_latency_ms:null},server:{status:'healthy',instance_uptime_seconds:70,mode:'serverless'},database:{status:'healthy',latency_ms:0},ai:{status:'not_checked',configured:true},notifications:{scheduler:{status:'stale',mode:'external'},web_push_configured:true,sms_configured:false,device_subscriptions:0},retention_days:7});
  assert.match(html,/No API requests recorded/);
  assert.match(html,/Check overdue/);
  assert.match(html,/Not checked/);
  assert.match(html,/Current instance uptime: 1m/);
  assert.match(html,/Configured/);
  assert.match(html,/Delivery not verified/);
  assert.match(html,/Serverless instance/);
  assert.doesNotMatch(html,/id="sm-check-ai" disabled/);
});
test('monitoring never renders unsafe text or claims missing metrics were zero',()=>{
  const html=sm.content({performance:null,ai:{status:'unavailable',detail:'<script>alert(1)</script>',configured:false},notifications:{},retention_days:7});
  assert.match(html,/Metrics unavailable/);
  assert.match(html,/&lt;script&gt;/);
  assert.doesNotMatch(html,/<script>/);
  assert.match(html,/id="sm-check-ai" disabled/);
  assert.match(sm.trend({requests:2,trend:[{requests:2,server_errors:1,start:'2026-12-15T00:00:00Z'}]}),/height:50%/);
});
