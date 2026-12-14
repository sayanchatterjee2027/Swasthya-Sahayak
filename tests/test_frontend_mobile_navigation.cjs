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
  assert.match(html,/<link rel="stylesheet" href="\/app\/mobile\.css\?v=37">/);
  assert.match(sw,/'\/app\/mobile\.css\?v=37'/);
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

test('all role shortcuts navigate through go(), and the active state follows the current page',()=>{
  let buttons=[],navigated=[];
  const bar={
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
    REC:rec,$:()=>bar,ico:()=>'<svg></svg>',go:v=>navigated.push(v)
  });
  for(const [role,expected,subview] of [
    ['patient',['dashboard','appointments','recordsHome','voice','profile'],'prescriptions'],
    ['healthcare_worker',['workerOverview','appointments','recordsHome','voice','profile'],'patient'],
    ['admin',['stats','appointments','recordsHome','voice','profile'],'patient']
  ]){
    assert.deepEqual(Array.from(api.mobileShortcutLinks(role),link=>link[0]),expected);
    assert.deepEqual(Array.from(api.mobileShortcutLinks(role),link=>link[1]),['Home','Appointments',role==='patient'?'My Records':'Patient Records','Voice Assistance','My Profile']);
    api.renderMobileShortcuts(role);
    assert.deepEqual(buttons.map(b=>b.dataset.quick),expected);
    for(const button of buttons)button.onclick();
    assert.deepEqual(navigated.slice(-5),expected);
    api.updateMobileShortcuts(role,expected[0]);
    assert.equal(buttons[0].attributes['aria-current'],'page');
    api.updateMobileShortcuts(role,subview);
    assert.equal(buttons[0].attributes['aria-current'],undefined);
    assert.equal(buttons[2].attributes['aria-current'],'page');
    for(let i=1;i<expected.length;i++){
      api.updateMobileShortcuts(role,expected[i]);
      assert.equal(buttons[i].attributes['aria-current'],'page');
      assert.equal(buttons.filter(b=>b.attributes['aria-current']==='page').length,1);
    }
    for(const route of rec){
      api.updateMobileShortcuts(role,route);
      assert.equal(buttons[2].attributes['aria-current'],'page');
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
    NAVI:Object.fromEntries([...rec,'patients','users'].map(v=>[v,'folder'])),ico:()=>'<svg></svg>',go:v=>navigated.push(v)
  });
  const base=['prescriptions','discharge','reports','documents','history','reminders','timeline'];
  for(const [role,expected] of [
    ['patient',[...base,'emergency']],
    ['healthcare_worker',['patients',...base,'medicationProgress']],
    ['admin',['users',...base,'medicationProgress']]
  ]){
    api.renderRecordsHome(main,role);
    assert.deepEqual(routes.map(b=>b.dataset.recordRoute),expected);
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

test('both mobile Sahayak AI entry points use the full visual viewport with safe exit controls',()=>{
  assert.match(css,/\.sahajjo-phone-header\{display:none\}/);
  assert.match(css,/#sahajjo-widget \.sahajjo-panel\{\s*position:fixed!important;inset:var\(--sahayak-viewport-top,0px\) 0 auto!important/);
  assert.match(css,/#main\[data-view="sahajjo"\]\{\s*position:fixed!important;inset:var\(--sahayak-viewport-top,0px\) 0 auto!important/);
  assert.equal((css.match(/height:var\(--sahayak-viewport-height,100dvh\)!important/g)||[]).length,2);
  assert.match(css,/body\.sahajjo-popup-open #sahajjo-launcher\{visibility:hidden\}/);
  assert.match(css,/\.sahajjo-layout:not\(\.history-open\) \.sahajjo-history\{display:none!important\}/);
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
  const bar={innerHTML:'',querySelectorAll(){return []}};
  const icons=html.slice(html.indexOf('const IC = {'),html.indexOf('function recordNavigationItems('));
  const render=vm.runInNewContext(icons+helpers+'\nrenderMobileShortcuts',{$:()=>bar,REC:rec});
  for(const role of ['patient','healthcare_worker','admin']){
    render(role);
    assert.equal((bar.innerHTML.match(/<button /g)||[]).length,5);
    assert.equal((bar.innerHTML.match(/<svg /g)||[]).length,5);
    assert.doesNotMatch(bar.innerHTML,/undefined|<svg[^>]*><\/svg>/);
    assert.match(bar.innerHTML,/aria-label="Voice Assistance"[^>]*>[\s\S]*?quick-label-short" aria-hidden="true">Voice<\/span>/);
    assert.match(bar.innerHTML,/aria-label="Appointments"/);
    assert.match(bar.innerHTML,/aria-label="My Profile"/);
    if(role!=='patient')assert.match(bar.innerHTML,/quick-label-short" aria-hidden="true">Records<\/span>/);
  }
  assert.match(html,/#app #mobile-shortcuts > button\{[\s\S]*?grid-row:1;display:flex;flex-direction:column/);
  assert.match(html,/#app #mobile-shortcuts \.quick-icon svg\{[\s\S]*?display:block;width:22px;height:22px/);
  assert.match(html,/@media\(max-width:480px\)\{\s*#app #mobile-shortcuts \.quick-label-full:has\(\+ \.quick-label-short\)\{display:none\}/);
});
