// Verify the mobile presentation and role-aware navigation without patient data.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync('frontend/index.html','utf8');
const css=fs.readFileSync('frontend/mobile.css','utf8');
const sw=fs.readFileSync('frontend/service-worker.js','utf8');
const helpers=html.slice(html.indexOf('function recordNavigationItems('),html.indexOf('const NAT ='));
const rec=['timeline','prescriptions','discharge','reports','documents','history','reminders','emergency','medicationProgress'];

test('mobile-only styles are loaded and cached, and the shortcuts are in the authenticated portal',()=>{
  assert.match(html,/<link rel="stylesheet" href="\/app\/mobile\.css\?v=43">/);
  assert.match(sw,/'\/app\/mobile\.css\?v=43'/);
  assert.match(css,/\.mobile-welcome-heading\{display:none\}/);
  assert.match(html,/<span class="mobile-welcome-heading">Healthcare, made simpler\.<\/span>/);
  assert.match(css,/#auth:not\(\[hidden\]\)::before\s*\{[\s\S]*?grid-area:2\/1\/5\/-1/);
  assert.match(html,/<div id="app" hidden>[\s\S]*?<main id="main"><\/main>\s*<\/div>\s*<nav id="mobile-shortcuts"/);
  assert.match(html,/#app:not\(\[hidden\]\) #mobile-shortcuts:not\(:empty\)\s*\{[\s\S]*?position:fixed;inset:auto 0 0/);
  assert.match(html,/grid-template-columns:repeat\(5,minmax\(0,1fr\)\);grid-template-rows:1fr;grid-auto-flow:column/);
  assert.match(html,/#mobile-shortcuts \.quick-label\{[^}]*white-space:nowrap;overflow:hidden;text-overflow:ellipsis/);
  assert.match(css,/#app #main\{[^}]*padding-bottom:calc\(88px \+ env\(safe-area-inset-bottom\)\)/);
  assert.match(css,/body:has\(#app:not\(\[hidden\]\)\) #sahajjo-widget\{bottom:calc\(76px/);
  assert.match(css,/#app\.drawer-open #mobile-shortcuts[^}]*visibility:hidden/);
  assert.match(html,/\$\('#mobile-shortcuts'\)\.inert = open/);
  assert.match(css,/html\[data-theme=dark\] #mobile-shortcuts/);
});

test('all role shortcuts navigate through menu entry points, and the active state follows the current page',()=>{
  let buttons=[],navigated=[];
  const bar={
    setAttribute(k,v){this[k]=v},
    set innerHTML(markup){
      buttons=Array.from(markup.matchAll(/data-quick="([^"]+)"/g),m=>({
        dataset:{quick:m[1]},attributes:{},
        setAttribute(k,v){this.attributes[k]=v;},
        removeAttribute(k){delete this.attributes[k];}
      }));
    },
    querySelectorAll(){return buttons;}
  };
  const api=vm.runInNewContext(helpers+'\n({mobileShortcutLinks,mobileShortcutCurrent,renderMobileShortcuts,updateMobileShortcuts})',{
    REC:rec,$:()=>bar,ico:()=>'<svg></svg>',navigateMenu:v=>navigated.push(v)
  });
  for(const [role,expected,subview] of [
    ['patient',['dashboard','appointments','recordsHome','voice','profile'],'prescriptions'],
    ['healthcare_worker',['workerOverview','appointments','recordsHome','voice','profile'],'patient'],
    ['admin',['stats','users','appointments','recordsHome','workerRecordsHome','profile'],'patient']
  ]){
    assert.deepEqual(Array.from(api.mobileShortcutLinks(role),link=>link[0]),expected);
    assert.deepEqual(Array.from(api.mobileShortcutLinks(role),link=>link[1]),role==='admin'?['Admin Dashboard','Users Authentication','Appointment requests','Patient Records','Healthcare Worker Records','My Profile']:['Home','Appointments',role==='patient'?'My Records':'Patient Records','Voice Assistance','My Profile']);
    api.renderMobileShortcuts(role);
    assert.deepEqual(buttons.map(b=>b.dataset.quick),expected);
    for(const button of buttons)button.onclick();
    assert.deepEqual(navigated.slice(-expected.length),expected);
    api.updateMobileShortcuts(role,expected[0]);
    assert.equal(buttons[0].attributes['aria-current'],'page');
    api.updateMobileShortcuts(role,subview);
    assert.equal(buttons[0].attributes['aria-current'],undefined);
    assert.equal(buttons[expected.indexOf('recordsHome')].attributes['aria-current'],'page');
    for(let i=1;i<expected.length;i++){
      api.updateMobileShortcuts(role,expected[i]);
      assert.equal(buttons[i].attributes['aria-current'],'page');
      assert.equal(buttons.filter(b=>b.attributes['aria-current']==='page').length,1);
    }
    for(const route of rec){
      api.updateMobileShortcuts(role,route);
      assert.equal(buttons[expected.indexOf('recordsHome')].attributes['aria-current'],'page');
    }
    if(role==='admin'){
      api.updateMobileShortcuts(role,'activityLogs');assert.equal(buttons[1].attributes['aria-current'],'page');
      api.updateMobileShortcuts(role,'workerPermissions');assert.equal(buttons[4].attributes['aria-current'],'page');
      api.updateMobileShortcuts(role,'patientDirectory');assert.equal(buttons[3].attributes['aria-current'],'page');
    }
    api.updateMobileShortcuts(role,'notifications');
    assert.ok(buttons.every(b=>!b.attributes['aria-current']));
  }
  assert.match(html,/renderMobileShortcuts\(me\.role\)/);
  assert.match(html,/updateMobileShortcuts\(me\.role,v\)/);
  assert.match(html,/if\(mobileMenu\.matches&&changedView\)window\.scrollTo\(0,0\)/);
});


test('My Records opens all existing record sections with role-appropriate management links',()=>{
  let routes=[],navigated=[];
  const main={
    set innerHTML(markup){this.markup=markup;routes=Array.from(markup.matchAll(/data-record-route="([^"]+)"/g),m=>({dataset:{recordRoute:m[1]}}));},
    querySelectorAll(){return routes;}
  };
  const api=vm.runInNewContext(helpers+'\n({renderRecordsHome,recordNavigationItems})',{
    NAVI:Object.fromEntries([...rec,'patients','users','patientDirectory'].map(v=>[v,'folder'])),ico:()=>'<svg></svg>',go:v=>navigated.push(v)
  });
  const base=['prescriptions','discharge','reports','documents','history','reminders','timeline'];
  for(const [role,expected] of [
    ['patient',[...base,'emergency']],
    ['healthcare_worker',['patients',...base,'medicationProgress']],
    ['admin',['patientDirectory',...base,'medicationProgress']]
  ]){
    api.renderRecordsHome(main,role);
    assert.deepEqual(routes.map(b=>b.dataset.recordRoute),expected);
    if(role==='admin')assert.doesNotMatch(main.markup,/Users Authentication|data-record-route="users"/);
    for(const button of routes)button.onclick();
    assert.deepEqual(navigated.slice(-expected.length),expected);
  }
  assert.match(html,/recordsHome\(\) \{ renderRecordsHome\(\$\('#main'\),me.role\); \}/);
  assert.match(html,/const records = recordNavigationItems\(me.role\)/);
});

test('admin profile shortcut displays own account information without patient APIs',()=>{
  const esc=s=>String(s??'').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  const render=vm.runInNewContext(helpers+'\nrenderAdminOwnProfile',{esc});
  const main={innerHTML:''};
  render(main,{id:12,full_name:'Test <Admin>',email:'admin@example.test',phone:'1234',preferred_language:'en'},[{code:'en',name:'English'}]);
  assert.match(main.innerHTML,/Test &lt;Admin&gt;/);
  assert.match(main.innerHTML,/admin@example.test/);
  assert.match(main.innerHTML,/Account ID/);
  assert.match(main.innerHTML,/English/);
  assert.doesNotMatch(main.innerHTML,/Patient ID|<form|<Admin>/);
  assert.match(html,/if\(me.role==='admin'\)return renderAdminOwnProfile\(\$\('#main'\),me,langs\);\s*const p = await api\('\/patients\/me\/profile'\)/);
});

test('mobile chatbot launcher is larger and remains above the footer',()=>{
  assert.match(css,/@media\(max-width:700px\)\{\s*:root\{[^}]*--mobile-bot-size:88px/);
  assert.match(css,/#sahajjo-widget #sahajjo-launcher\{\s*width:var\(--mobile-bot-size\)!important;height:var\(--mobile-bot-size\)!important/);
  assert.match(css,/#sahajjo-widget #sahajjo-launcher img\{width:100%!important;height:100%!important/);
  assert.doesNotMatch(html,/#sahajjo-widget #sahajjo-launcher,#sahajjo-widget #sahajjo-launcher img\{width:56px/);
  assert.match(html,/\.sahajjo-launcher\{width:112px!important;height:112px!important\}/);
});

test('mobile Sahayak AI uses the visual viewport while keeping the portal header visible in the menu route',()=>{
  assert.match(css,/\.sahajjo-phone-header\{display:none\}/);
  assert.match(css,/#sahajjo-widget \.sahajjo-panel\{\s*position:fixed!important;inset:var\(--sahayak-viewport-top,0px\) 0 auto!important/);
  assert.match(css,/>div:has\(>#main\[data-view="sahajjo"\]\)\{\s*position:fixed!important;inset:var\(--sahayak-viewport-top,0px\) 0 auto!important/);
  assert.match(css,/#app:has\(#main\[data-view="sahajjo"\]\) \.top\{[^}]*visibility:visible/);
  assert.equal((css.match(/height:var\(--sahayak-viewport-height,100dvh\)!important/g)||[]).length,2);
  assert.match(css,/body\.sahajjo-popup-open #sahajjo-launcher\{visibility:hidden\}/);
  assert.match(css,/\.sahajjo-layout \.sahajjo-history\{[\s\S]*?transform:translateX\(-105%\)!important;visibility:hidden/);
  assert.match(html,/id="sahajjo-page-back"[^>]*aria-label="Back to portal"/);
  assert.match(html,/el\('sahajjo-page-back'\)\.onclick=\(\)=>historyOpen\?toggleHistory\(false\):navHistory.length\?goBack\(\):go\(/);
  assert.match(html,/await fresh\(!mobileMenu.matches\)/);
  assert.match(html,/window.visualViewport\?\.addEventListener\('resize',updateChatViewport\)/);
  assert.match(html,/document.getElementById\('sahajjo-panel-min'\).onclick=hideSahayak/);
  assert.match(html,/document.getElementById\('sahajjo-panel-close'\).onclick=hideSahayak/);
});
test('full-screen popup makes the background inert only while open on mobile',()=>{
  const src=html.slice(html.indexOf('function syncMobileSahayakOverlay()'),html.indexOf("mobileMenu.addEventListener('change',syncMobileSahayakOverlay)"));
  const panel={hidden:false,setAttribute(key,value){this[key]=value;}},app={inert:false};
  let open=true,mobileMenu={matches:true};
  const sync=vm.runInNewContext(src+'\nsyncMobileSahayakOverlay',{mobileMenu,$:id=>id==='#app'?app:panel,document:{body:{classList:{contains:()=>open}}}});
  sync();assert.equal(app.inert,true);assert.equal(panel['aria-modal'],'true');
  open=false;sync();assert.equal(app.inert,false);assert.equal(panel['aria-modal'],'false');
  open=true;mobileMenu.matches=false;sync();assert.equal(app.inert,false);
  mobileMenu.matches=true;panel.hidden=true;sync();assert.equal(app.inert,false);
});


test('each footer shortcut has a visible SVG, full accessible label and compact layout on narrow phones',()=>{
  const bar={innerHTML:'',setAttribute(k,v){this[k]=v},querySelectorAll(){return []}};
  const icons=html.slice(html.indexOf('const IC = {'),html.indexOf('function recordNavigationItems('));
  const render=vm.runInNewContext(icons+helpers+'\nrenderMobileShortcuts',{$:()=>bar,REC:rec});
  for(const role of ['patient','healthcare_worker','admin']){
    render(role);
    const count=role==='admin'?6:5;
    assert.equal((bar.innerHTML.match(/<button /g)||[]).length,count);
    assert.equal((bar.innerHTML.match(/<svg /g)||[]).length,count);
    assert.doesNotMatch(bar.innerHTML,/undefined|<svg[^>]*><\/svg>/);
    if(role==='admin'){
      assert.match(bar.innerHTML,/aria-label="Users Authentication"/);
      assert.match(bar.innerHTML,/aria-label="Appointment requests"/);
      assert.match(bar.innerHTML,/aria-label="Healthcare Worker Records"/);
    }else{
      assert.match(bar.innerHTML,/aria-label="Voice Assistance"[^>]*>[\s\S]*?quick-label-short" aria-hidden="true">Voice<\/span>/);
      assert.match(bar.innerHTML,/aria-label="Appointments"/);
    }
    assert.match(bar.innerHTML,/aria-label="My Profile"/);
    if(role==='healthcare_worker')assert.match(bar.innerHTML,/quick-label-short" aria-hidden="true">Records<\/span>/);
  }
  assert.match(html,/#app #mobile-shortcuts > button\{[\s\S]*?grid-row:1;display:flex;flex-direction:column/);
  assert.match(html,/#app #mobile-shortcuts \.quick-icon svg\{[\s\S]*?display:block;width:22px;height:22px/);
  assert.match(html,/@media\(max-width:480px\)\{\s*#app #mobile-shortcuts \.quick-label-full:has\(\+ \.quick-label-short\)\{display:none\}/);
});

test('root menu navigation resets Back, record sections retain their own parent, and detail chains unwind',()=>{
  const source=html.slice(html.indexOf('function sectionParent('),html.indexOf('// Stop the microphone'));
  const back={hidden:true},pick={hidden:true},select={innerHTML:''};
  const nodes=new Map([['#app-navigation-back',back],['#app-back',{}],['#pick',pick],['#pick select',select]]);
  const stub={classList:{toggle(){},remove(){}},setAttribute(){}};
  const ctx={
    REC:rec,me:{role:'admin'},pid:5,workerRecordId:null,workerPermissionsEditRequested:false,navCurrent:null,navHistory:[],view:null,
    workerNavigationItems:()=>[['workerDirectory'],['workerProfiles'],['workerAssignments'],['workerPermissions']],
    $:id=>nodes.get(id)||stub,mobileMenu:{matches:false},document:{body:stub,querySelectorAll:()=>[],querySelector:()=>null,getElementById:()=>null},
    window:{},pats:[],render(){},trackPortalActivity(){},updateMobileShortcuts(){},syncMobileSahayakOverlay(){},
  };
  const a=vm.runInNewContext(source+'\n({navigateMenu,go,goBack})',ctx);
  a.navigateMenu('stats');assert.equal(back.hidden,true);
  a.navigateMenu('appointments');assert.equal(back.hidden,true);
  a.navigateMenu('prescriptions');assert.equal(back.hidden,false);
  a.goBack();assert.equal(ctx.view,'recordsHome');assert.equal(back.hidden,true);
  a.navigateMenu('workerPermissions');a.goBack();assert.equal(ctx.view,'workerRecordsHome');assert.equal(back.hidden,true);
  a.navigateMenu('patientDirectory');ctx.pid=8;a.go('patient');a.goBack();assert.equal(ctx.view,'patientDirectory');a.goBack();assert.equal(ctx.view,'recordsHome');assert.equal(back.hidden,true);
  a.navigateMenu('users');ctx.pid=8;a.go('patient');a.go('reports');
  a.goBack();assert.equal(ctx.view,'patient');assert.equal(ctx.pid,8);
  a.goBack();assert.equal(ctx.view,'users');assert.equal(back.hidden,true);
  a.go('activityLogs');a.goBack();assert.equal(ctx.view,'users');assert.equal(back.hidden,true);
  a.navigateMenu('stats');a.go('documents');a.goBack();assert.equal(ctx.view,'recordsHome');assert.equal(back.hidden,true);
  a.navigateMenu('appointments');a.navigateMenu('sahajjo');a.goBack();assert.equal(ctx.view,'appointments');assert.equal(back.hidden,true);
  a.navigateMenu('reports');a.navigateMenu('profile');assert.equal(back.hidden,true);
});

test('left-edge swipes open only for deliberate horizontal movement, not vertical scroll',()=>{
  const src=html.slice(html.indexOf('function isDrawerSwipe('),html.indexOf('let drawerSwipe=null'));
  const swipe=vm.runInNewContext(src+'\nisDrawerSwipe');
  assert.equal(swipe({x:12,y:160},{clientX:105,clientY:170}),true);
  assert.equal(swipe({x:40,y:160},{clientX:150,clientY:164}),false);
  assert.equal(swipe({x:12,y:160},{clientX:100,clientY:300}),false);
  assert.equal(swipe({x:12,y:160},{clientX:35,clientY:161}),false);
  assert.equal(swipe({x:12,y:160},{clientX:0,clientY:160}),false);
  assert.equal(swipe(null,null),false);
  assert.match(html,/view!=='sahajjo'&&!document.body.classList.contains\('sahajjo-popup-open'\)&&\$\('#viewer'\).hidden/);
  assert.match(html,/document.addEventListener\('touchcancel'/);
});

test('theme switch remains in mobile header and provides accessible, reduced-motion animation',()=>{
  assert.match(html,/mobileSettings.append\(preferences\[0\],preferences\[2\]\);headerTools.append\(preferences\[1\]\)/);
  assert.match(html,/b.setAttribute\('aria-pressed',String\(dark\)\)/);
  assert.match(css,/theme-knob[^}]*transition:transform/);
  assert.match(css,/prefers-reduced-motion:reduce/);
  assert.match(css,/#app \.top \.r \.theme-label\{display:none\}/);
});

test('prescription selector is persistent and enlarged, with no list-view button',()=>{
  const rx=html.slice(html.indexOf('  async prescriptions() {'),html.indexOf('  async voice() {'));
  assert.doesNotMatch(rx,/List view|id="rx-back"/);
  assert.match(rx,/rows.length\?'<div class="rx-selected-menu rx-after-add"/);
  assert.match(rx,/id="rx-switcher" aria-label="All prescriptions"/);
  assert.match(rx,/option value="">Choose a prescription/);
  assert.match(css,/\.rx-selected-menu select\{[^}]*min-height:54px/);
  assert.match(css,/html\[data-theme=dark\] #main \.rx-page>details.add\[open\]>summary/);
  const records=fs.readFileSync('frontend/record-center.js','utf8');
  assert.match(records,/kind==='discharge'\?'':'\+ '\)\+'Add \/ upload/);
});

test('admin auth record-style cards expose request counts and pair each button with one panel',()=>{
  const src=html.slice(html.indexOf('function adminAuthActionCards('),html.indexOf('function adminResetPanel('));
  const states=['add','registration','reset'].map(key=>({
    dataset:{authAction:key},attributes:{'aria-controls':'admin-auth-'+key+'-panel'},
    getAttribute(name){return this.attributes[name]},
    setAttribute(name,value){this.attributes[name]=value},
    after(panel){this.followingPanel=panel},
    scrollIntoView(){this.scrolled=true}
  }));
  const panels=Object.fromEntries(states.map(b=>['#'+b.getAttribute('aria-controls'),{hidden:true,open:false}]));
  const mock={querySelectorAll:()=>states,querySelector:selector=>panels[selector]};
  const f=vm.runInNewContext(src+'\n({adminAuthActionCards,bindAdminAuthActions})',{ico:()=>'<svg></svg>',matchMedia:()=>({matches:true})});
  const markup=f.adminAuthActionCards({patients:[{},{}],workers:[{}]},[{}]);
  assert.match(markup,/Add user/);
  assert.match(markup,/New registration requests[\s\S]*?aria-label="3 pending"/);
  assert.match(markup,/Pending password reset requests[\s\S]*?aria-label="1 pending"/);
  assert.equal((markup.match(/records-home-arrow admin-auth-action-chevron" aria-hidden="true">›/g)||[]).length,3);
  f.bindAdminAuthActions(mock,'registration');
  states.forEach(b=>assert.equal(b.followingPanel,panels['#'+b.getAttribute('aria-controls')]));
  assert.equal(panels['#admin-auth-registration-panel'].open,true);
  assert.equal(panels['#admin-auth-add-panel'].hidden,true);
  states[0].onclick();
  assert.equal(states[0].getAttribute('aria-expanded'),'true');
  assert.equal(states[0].scrolled,true);
  assert.equal(panels['#admin-auth-add-panel'].open,true);
  assert.equal(panels['#admin-auth-registration-panel'].hidden,true);
  states[0].onclick();
  assert.ok(Object.values(panels).every(p=>p.hidden&&!p.open));
  assert.match(css,/\.admin-auth-actions\{[^}]*grid-template-columns:repeat\(3,minmax\(0,1fr\)\)/);
  assert.match(css,/\.admin-auth-action-chevron\{transform:rotate\(90deg\)/);
  assert.match(css,/\.admin-auth-panel\[open\]\{\s*grid-column:1\/-1;grid-row:2/);
  assert.match(css,/\.admin-auth-panel\[open\]\{grid-row:auto;grid-column:1/);
  assert.match(sw,/swasthya-app-shell-v45/);
});

test('theme label reports the current mode, while accessibility text names the switching action',()=>{
  const src=html.slice(html.indexOf('const themeSwitchMarkup='),html.indexOf("document.querySelectorAll('.theme').forEach(b => b.onclick"));
  const label={textContent:''},attrs={},button={
    querySelector:selector=>selector==='.theme-label'?label:null,
    setAttribute:(name,value)=>attrs[name]=value
  };
  const root={dataset:{}};
  const toggle=vm.runInNewContext(src+'\ntheme',{document:{documentElement:root,querySelectorAll:()=>[button]},localStorage:{setItem(){}}});
  toggle('light');
  assert.equal(label.textContent,'Light mode');
  assert.equal(button.title,'Switch to dark mode');
  assert.equal(attrs['aria-pressed'],'false');
  toggle('dark');
  assert.equal(label.textContent,'Dark mode');
  assert.equal(button.title,'Switch to light mode');
  assert.equal(attrs['aria-pressed'],'true');
});
