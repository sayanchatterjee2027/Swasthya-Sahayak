const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const logs = require('../frontend/activity-logs.js');

test('activity filters and pagination encode only selected metadata criteria', () => {
  const query = new URLSearchParams(logs.params({days:30,offset:50,event:'page_view',role:'patient',user_id:'5'}));
  assert.equal(query.get('days'),'30');
  assert.equal(query.get('offset'),'50');
  assert.equal(query.get('limit'),'50');
  assert.equal(query.get('event'),'page_view');
  assert.equal(query.get('role'),'patient');
  assert.equal(query.get('user_id'),'5');
  assert.equal(new URLSearchParams(logs.params({days:7,offset:0})).has('role'),false);
});

test('activity rows escape actor names, values and attributes and show anonymous visitor', () => {
  const html=logs.tableRows([{occurred_at:'2026-12-15T00:00:00Z',actor_name:'<img src=x onerror=alert(1)>',actor_id:5,actor_role:'patient',event_type:'page_view',action:'<b>test</b>',device:'Mobile',status_code:204},{event_type:'website_view',status_code:200}]);
  assert.ok(!html.includes('<img'));
  assert.ok(html.includes('&lt;img'));
  assert.ok(html.includes('&lt;b&gt;test&lt;/b&gt;'));
  assert.ok(html.includes('Public / unknown'));
  assert.equal(logs.statusLabel(403),'Rejected');
});

test('Users Authentication links to admin-only logs and service worker includes assets', () => {
  const source=fs.readFileSync('frontend/index.html','utf8');
  assert.match(source,/onclick="go\('activityLogs'\)"/);
  assert.match(source,/async activityLogs\(\)\s*\{\s*if\(me\?\.role!=='admin'\)/);
  assert.match(source,/finishPendingLogout\(previous\)/);
  const activity=fs.readFileSync('app/activity.py','utf8');
  assert.match(activity,/route == "\/auth\/logout"[\s\S]*?event, action = "logout", "Sign out"/);
  assert.match(source,/trackPortalActivity\('page_view',v\)/);
  const sw=fs.readFileSync('frontend/service-worker.js','utf8');
  assert.ok(sw.includes('/app/activity-logs.js') && sw.includes('/app/activity-logs.css'));
});

test('result badges display friendly labels and reveal HTTP codes only on expansion', () => {
  for (const [code,label,reason] of [[204,'Success','No Content'],[403,'Rejected','Forbidden'],[500,'Error','Internal Server Error']]) {
    const html = logs.statusDetails(code);
    assert.match(html, /^<details class="activity-result">/);
    assert.equal(html.match(/<summary[^>]*>(.*?)<\/summary>/)[1], label);
    assert.ok(html.includes('HTTP '+code+' · '+reason));
    assert.ok(!html.includes(' open'));
    assert.ok(!html.includes(label+' · '+code));
  }
  const row = logs.tableRows([{status_code:204}]);
  assert.match(row, /<summary[^>]*>Success<\/summary>/);
  assert.ok(!row.includes('Success · 204'));
});
