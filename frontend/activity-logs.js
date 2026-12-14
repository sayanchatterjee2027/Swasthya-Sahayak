/* Admin activity explorer. Activity metadata only; no medical records. */
(function (root) {
  'use strict';
  const events = {
    website_view: 'Website visit', page_view: 'Page view', login_success: 'Sign-in success',
    login_failed: 'Sign-in failed', logout: 'Sign out', account: 'Account activity',
    operation: 'Portal operation', access_denied: 'Access denied'
  };
  const roles = {admin:'Admin', patient:'Patient', healthcare_worker:'Healthcare worker', anonymous:'Public / unknown'};
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const number = value => Number(value || 0).toLocaleString();
  const options = (values, first) => '<option value="">' + first + '</option>' +
    Object.entries(values).map(([key,name]) => '<option value="'+key+'">'+name+'</option>').join('');
  const params = state => {
    const query = new URLSearchParams({days:state.days, limit:50, offset:state.offset});
    for (const key of ['event','role','user_id']) if (state[key]) query.set(key,state[key]);
    return query.toString();
  };
  function statusLabel(code) {
    return code >= 200 && code < 400 ? 'Success' : code >= 400 && code < 500 ? 'Rejected' : 'Error';
  }
  function statusDetails(code) {
    const label = statusLabel(code);
    const descriptions = {200:'OK',201:'Created',202:'Accepted',204:'No Content',304:'Not Modified',400:'Bad Request',401:'Unauthorized',403:'Forbidden',404:'Not Found',409:'Conflict',422:'Unprocessable Content',429:'Too Many Requests',500:'Internal Server Error',502:'Bad Gateway',503:'Service Unavailable',504:'Gateway Timeout'};
    const description = descriptions[code] || '';
    return '<details class="activity-result"><summary class="activity-status '+(label==='Success'?'ok':'bad')+'" title="View HTTP status" aria-label="'+label+' — view HTTP status">'+label+'</summary>'+
      '<small class="activity-http-status">HTTP '+escape(code ?? '—')+(description?' · '+escape(description):'')+'</small></details>';
  }
  function tableRows(items) {
    return items.map(item => {
      const date = new Date(item.occurred_at);
      const timestamp = Number.isNaN(+date) ? '—' : date.toLocaleString('en-IN', {dateStyle:'medium',timeStyle:'medium'});
      const name = item.actor_name || (item.actor_role ? 'Deleted / unavailable account' : 'Public / unknown');
      return '<tr><td><time datetime="'+escape(item.occurred_at)+'">'+escape(timestamp)+'</time></td>'+
        '<td><strong>'+escape(name)+'</strong><small>'+ (item.actor_id ? 'ID '+escape(item.actor_id) : '—')+'</small></td>'+
        '<td>'+escape(roles[item.actor_role] || 'Public / unknown')+'</td>'+
        '<td><span class="activity-event">'+escape(events[item.event_type] || 'Activity')+'</span></td>'+
        '<td>'+escape(item.action)+'</td><td>'+escape(item.device)+'</td>'+
        '<td>'+statusDetails(item.status_code)+'</td></tr>';
    }).join('');
  }
  async function render({main, api, isCurrent, go}) {
    main.innerHTML = `<section class="activity-page">
      <div class="activity-heading"><div><h2>Activity logs</h2><p>Monitor website usage, authentication and portal activity.</p></div><button type="button" id="activity-users">Users Authentication</button></div>
      <div class="activity-metrics" aria-label="Activity overview">
        ${[['website_view','Website visits'],['page_view','Portal page views'],['login_success','Successful sign-ins'],['login_failed','Failed sign-ins'],['account','Account activity']].map(([key,label])=>'<div class="card activity-metric"><span>'+label+'</span><strong data-metric="'+key+'">—</strong></div>').join('')}
      </div>
      <section class="card activity-controls"><form id="activity-filter" class="activity-filters">
        <label>Activity period<select name="days"><option value="1">Last 24 hours</option><option value="7" selected>Last 7 days</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option></select></label>
        <label>Activity type<select name="event">${options(events,'All activity')}</select></label>
        <label>Account role<select name="role">${options(roles,'All roles')}</select></label>
        <label>User ID<input name="user_id" type="number" min="1" step="1" placeholder="Any user"></label>
        <button class="pri" type="submit">Apply filters</button><button type="button" id="activity-refresh">↻ Refresh</button>
      </form></section>
      <section class="activity-list card"><div class="activity-list-heading"><h3>Recent activity</h3><span id="activity-count" role="status" aria-live="polite"></span></div>
      <p id="activity-error" class="err" hidden></p>
      <div class="activity-table-wrap"><table class="activity-table"><thead><tr><th>Date & time</th><th>Account</th><th>Role</th><th>Event</th><th>Action / page</th><th>Device</th><th>Result</th></tr></thead><tbody id="activity-rows"></tbody></table></div>
      <p id="activity-empty" class="empty" hidden>No activity matches your filters.</p>
      <div class="activity-pager"><button type="button" id="activity-prev" disabled>Previous</button><span id="activity-range"></span><button type="button" id="activity-next" disabled>Next</button></div>
      </section>
      <p class="activity-note">Logs cover activity recorded after this feature is enabled and are retained for up to 90 days. Website visits count HTML requests reaching the server, not unique people; cached or offline visits may be missing. Page views and sign-outs are reported by the portal. Select a result badge to view its HTTP status. No passwords, medical content, IP addresses or exact location are collected.</p>
    </section>`;
    const page = main.querySelector('.activity-page');
    const q = id => page.querySelector('#activity-'+id);
    const state = {days:7,event:'',role:'',user_id:'',offset:0};
    let generation = 0;
    function applyFilters() {
      const form = q('filter');
      if (!form.reportValidity()) return;
      for (const key of ['days','event','role','user_id']) state[key] = form.elements.namedItem(key).value;
      state.offset = 0;
      load();
    }
    async function load() {
      const version = ++generation;
      q('error').hidden = true;
      q('empty').hidden = true;
      q('count').textContent = 'Loading…';
      q('rows').innerHTML = '';
      q('range').textContent = '';
      q('prev').disabled = q('next').disabled = true;
      try {
        const data = await api('/admin/activity-logs?'+params(state),{timeout:15000});
        if (!isCurrent() || version !== generation || !page.isConnected) return;
        for (const node of page.querySelectorAll('[data-metric]')) node.textContent = number(data.counts[node.dataset.metric]);
        q('count').textContent = number(data.total)+' events';
        q('rows').innerHTML = tableRows(data.items);
        q('empty').hidden = data.items.length > 0;
        q('range').textContent = data.items.length ? number(data.offset+1)+'–'+number(data.offset+data.items.length)+' of '+number(data.total) : 'No events';
        q('prev').disabled = state.offset === 0;
        q('next').disabled = state.offset+data.items.length >= data.total || !data.items.length;
      } catch (error) {
        if (!isCurrent() || version !== generation || !page.isConnected) return;
        q('count').textContent = 'Could not load';
        q('error').textContent = error.message || 'Could not load activity logs.';
        q('error').hidden = false;
      }
    }
    q('users').onclick = () => go('users');
    q('filter').onsubmit = event => {event.preventDefault();applyFilters();};
    q('refresh').onclick = applyFilters;
    for (const name of ['days','event','role']) q('filter').elements.namedItem(name).onchange = applyFilters;
    q('prev').onclick = () => {state.offset = Math.max(0,state.offset-50);load();};
    q('next').onclick = () => {state.offset += 50;load();};
    await load();
  }
  const helpers = {render,params,tableRows,statusLabel,statusDetails};
  root.ActivityLogs = helpers;
  if (typeof module !== 'undefined' && module.exports) module.exports = helpers;
})(typeof window === 'undefined' ? globalThis : window);
