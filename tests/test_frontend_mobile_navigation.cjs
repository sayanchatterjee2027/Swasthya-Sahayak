// Verify the mobile presentation and role-aware navigation without patient data.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync('frontend/index.html','utf8');
const css=fs.readFileSync('frontend/mobile.css','utf8');
const sw=fs.readFileSync('frontend/service-worker.js','utf8');
const helpers=html.slice(html.indexOf('function mobileShortcutLinks('),html.indexOf('const NAT ='));
const rec=['timeline','prescriptions','discharge','reports','documents','history','reminders','emergency','medicationProgress'];

test('mobile-only styles are loaded and cached, and the shortcuts are in the authenticated portal',()=>{
  assert.match(html,/<link rel="stylesheet" href="\/app\/mobile\.css">/);
  assert.match(sw,/'\/app\/mobile\.css'/);
  assert.match(css,/\.mobile-welcome-heading,#mobile-shortcuts\{display:none\}/);
  assert.match(html,/<span class="mobile-welcome-heading">Healthcare, made simpler\.<\/span>/);
  assert.match(css,/#auth:not\(\[hidden\]\)::before\s*\{[\s\S]*?grid-area:2\/1\/5\/-1/);
  assert.match(html,/<div id="app" hidden>[\s\S]*?<main id="main"><\/main>\s*<\/div>\s*<nav id="mobile-shortcuts"/);
  assert.match(css,/#app:not\(\[hidden\]\) #mobile-shortcuts:not\(:empty\)\s*\{[\s\S]*?position:fixed;inset:auto 0 0/);
  assert.match(css,/#app #main\{[^}]*padding-bottom:calc\(92px \+ env\(safe-area-inset-bottom\)\)/);
  assert.match(css,/body:has\(#app:not\(\[hidden\]\)\) #sahajjo-widget\{bottom:calc\(78px/);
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
    ['patient',['dashboard','appointments','labs','timeline'],'prescriptions'],
    ['healthcare_worker',['workerOverview','appointments','labs','patients'],'patient'],
    ['admin',['stats','appointments','labs','users'],'patient']
  ]){
    assert.deepEqual(Array.from(api.mobileShortcutLinks(role),link=>link[0]),expected);
    api.renderMobileShortcuts(role);
    assert.deepEqual(buttons.map(b=>b.dataset.quick),expected);
    for(const button of buttons)button.onclick();
    assert.deepEqual(navigated.slice(-4),expected);
    api.updateMobileShortcuts(role,expected[0]);
    assert.equal(buttons[0].attributes['aria-current'],'page');
    api.updateMobileShortcuts(role,subview);
    assert.equal(buttons[0].attributes['aria-current'],undefined);
    assert.equal(buttons[3].attributes['aria-current'],'page');
    api.updateMobileShortcuts(role,'notifications');
    assert.ok(buttons.every(b=>!b.attributes['aria-current']));
  }
  assert.match(html,/renderMobileShortcuts\(me\.role\)/);
  assert.match(html,/updateMobileShortcuts\(me\.role,v\)/);
  assert.match(html,/if\(mobileMenu\.matches&&changedView\)window\.scrollTo\(0,0\)/);
});
