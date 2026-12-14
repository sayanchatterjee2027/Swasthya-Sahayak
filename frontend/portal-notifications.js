/* Private portal notification centre. No patient data is stored client-side. */
(() => {
  let observer, timer, session = 0, context = null, requestNumber = 0;
  const bell = () => document.getElementById('portal-notifications-bell');
  const badge = () => document.getElementById('portal-notification-badge');
  function setCount(count) {
    if (!badge() || !bell()) return;
    badge().textContent = count > 99 ? '99+' : String(count);
    badge().hidden = !count;
    const menu = document.querySelector('#nav button[data-v="notifications"]');
    if (menu) {
      if (count) menu.dataset.unread = badge().textContent;
      else delete menu.dataset.unread;
      menu.setAttribute('aria-label', count ? `Notifications, ${count} unread` : 'Notifications');
    }
    bell().setAttribute('aria-label', count ? `Notifications, ${count} unread` : 'Notifications');
  }
  async function refresh() {
    if (!context || document.hidden) return;
    const revision = session, request = ++requestNumber;
    try {
      const data = await context.api('/notifications/count', {timeout: 8000});
      if (revision === session && request === requestNumber) setCount(data.unread_count);
    } catch (_) { /* Leave the last known unread count when offline. */ }
  }
  function stop() {
    observer?.disconnect();
    session++;
    clearInterval(timer);
    context = null;
    if (bell()) bell().hidden = true;
    setCount(0);
  }
  function start(options) {
    stop();
    if (!options.enabled) return;
    context = options;
    bell().hidden = false;
    bell().onclick = () => options.go('notifications');
    refresh();
    timer = setInterval(refresh, 30000);
  }
  document.addEventListener('visibilitychange', refresh);
  const date = value => new Date(value).toLocaleString([], {dateStyle:'medium', timeStyle:'short'});
  const categories = {records:'Medical records', appointments:'Appointments', medication:'Medication', account:'Account & care team'};
  const symbols = {records:'▤', appointments:'▣', medication:'◷', account:'♙'};
  async function render(container, options) {
    const revision = session, {api, esc, open, active, toast} = options;
    let unreadOnly = false, skip = 0, busy = false;
    const page = document.createElement('section');
    page.className = 'notification-center';
    container.replaceChildren(page);
    page.innerHTML = `<header class="notification-heading"><div><span class="notification-kicker">YOUR PORTAL</span><h1>Notifications</h1><p>Visible notifications are marked as read automatically. Alerts remain for 7 days, even after reading.</p></div><button type="button" data-all>Mark all as read</button></header>
      <div class="notification-toolbar"><div class="notification-filters" aria-label="Filter notifications"><button type="button" data-filter="all" aria-pressed="true">All updates</button><button type="button" data-filter="unread" aria-pressed="false">Unread <span data-unread>0</span></button></div><button type="button" data-refresh>↻ Refresh</button></div>
      <div class="notification-list" aria-live="polite"></div><div class="notification-pages"><button type="button" data-prev hidden>Previous</button><button type="button" data-next hidden>Next</button></div>`;
    const q = selector => page.querySelector(selector);
    const current = () => revision === session && active() && page.isConnected;
    const keptUnread = new Set();
    let pending = Promise.resolve();
    function trackViews(items) {
      if (!window.IntersectionObserver) return;
      const watcher = new IntersectionObserver(entries => {
        const visible = entries.filter(entry => entry.isIntersecting && entry.intersectionRatio >= 0.5);
        if (!visible.length || !current() || observer !== watcher) return;
        const ids = visible.map(({target}) => {
          watcher.unobserve(target);
          return Number(target.dataset.notice);
        });
        pending = pending.then(async () => {
          if (revision !== session) return;
          const data = await api('/notifications/viewed', {method:'POST', json:{ids}});
          if (revision !== session) return;
          requestNumber++;
          setCount(data.unread_count);
          if (!current() || observer !== watcher) return;
          q('[data-unread]').textContent = data.unread_count;
          q('[data-all]').disabled = !data.unread_count;
          for (const item of items) {
            if (!ids.includes(item.id)) continue;
            item.read = true;
            const card = q('[data-notice="'+item.id+'"]');
            card.classList.remove('notification-unread');
            card.querySelector('.notification-new')?.remove();
            card.querySelector('[data-read]').textContent = 'Mark unread';
          }
        }).catch(() => {
          if (current()) toast('Could not save read status. Refresh to retry.', 1);
        });
      }, {threshold:0.5});
      observer = watcher;
      for (const item of items) {
        if (!item.read && !keptUnread.has(item.id)) watcher.observe(q('[data-notice="'+item.id+'"]'));
      }
    }
    async function load() {
      if (busy || !current()) return;
      busy = true;
      observer?.disconnect();
      observer = null;
      await pending;
      if (!current()) return;
      q('.notification-list').innerHTML = '<p class="empty">Loading notifications…</p>';
      try {
        const data = await api(`/notifications?skip=${skip}&limit=30&unread_only=${unreadOnly}`, {timeout:10000});
        if (!current()) return;
        requestNumber++;
        setCount(data.unread_count);
        q('[data-unread]').textContent = data.unread_count;
        q('[data-all]').disabled = data.unread_count === 0;
        q('[data-prev]').hidden = skip === 0;
        q('[data-next]').hidden = !data.has_more;
        q('.notification-list').innerHTML = data.items.length ? data.items.map(item => `
          <article data-notice="${item.id}" class="notification-item ${item.read ? '' : 'notification-unread'}">
            <span class="notification-symbol" aria-hidden="true">${symbols[item.category] || '•'}</span>
            <div class="notification-copy"><div class="notification-meta">${esc(categories[item.category] || 'Update')} · ${esc(date(item.created_at))}</div>
              <h3>${esc(item.title)} ${item.read ? '' : '<span class="notification-new">New</span>'}</h3>
              <p>${esc(item.message)}${item.patient_name ? ' Patient: '+esc(item.patient_name)+'.' : ''}</p>
              <small>Expires ${esc(date(item.expires_at))}</small></div>
            <div class="notification-actions"><button type="button" data-open="${item.id}">View update →</button><button type="button" data-read="${item.id}">${item.read ? 'Mark unread' : 'Mark read'}</button></div>
          </article>`).join('') : '<div class="empty notification-empty"><strong>'+(unreadOnly ? 'You’re all caught up!' : 'No notifications yet')+'</strong><p>'+ (unreadOnly ? 'No unread updates in the last 7 days.' : 'New record, appointment and account updates will appear here.')+'</p></div>';
        trackViews(data.items);
        for (const item of data.items) {
          q(`[data-read="${item.id}"]`).onclick = async e => {
            e.currentTarget.disabled = true;
            try {
              const read = !item.read;
              observer?.unobserve(q('[data-notice="'+item.id+'"]'));
              await pending;
              if (!current()) return;
              await api('/notifications/'+item.id+'/read', {method:'PATCH', json:{read}});
              if (read) keptUnread.delete(item.id);
              else keptUnread.add(item.id);
              if (current()) { if (unreadOnly) skip = 0; await load(); }
            } catch (error) { if(current()){toast(error.message,1); await load();} }
          };
          q(`[data-open="${item.id}"]`).onclick = async e => {
            e.currentTarget.disabled = true;
            try {
              await pending;
              if (!current()) return;
              if (!item.read) await api('/notifications/'+item.id+'/read', {method:'PATCH', json:{read:true}});
              if (current()) { refresh(); await open(item); }
            } catch (error) { if(current()){toast(error.message,1); await load();} }
          };
        }
      } catch (error) {
        if (current()) q('.notification-list').innerHTML = '<p class="empty">'+esc(error.message)+' Use Refresh to try again.</p>';
      } finally { busy = false; }
    }
    q('[data-all]').onclick = async () => {
      if (busy) return;
      q('[data-all]').disabled = true;
      try { await pending; if (!current()) return; await api('/notifications/read-all', {method:'POST'}); if (current()) {skip=0; await load();} }
      catch (error) { if(current()){toast(error.message,1);q('[data-all]').disabled=false;} }
    };
    page.querySelectorAll('[data-filter]').forEach(button => button.onclick = () => {
      if (busy) return;
      unreadOnly = button.dataset.filter === 'unread'; skip = 0;
      page.querySelectorAll('[data-filter]').forEach(b => b.setAttribute('aria-pressed', String(b === button)));
      load();
    });
    q('[data-refresh]').onclick = () => {skip=0; load();};
    q('[data-prev]').onclick = () => {if(!busy){skip=Math.max(0, skip-30);load();}};
    q('[data-next]').onclick = () => {if(!busy){skip+=30;load();}};
    await load();
  }
  window.PortalNotifications = {start, stop, render, refresh};
})();
