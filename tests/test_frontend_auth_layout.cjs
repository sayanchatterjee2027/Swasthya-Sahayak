// Regression checks for the mobile login page showing the authenticated shell.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {test}=require('node:test');
const html=fs.readFileSync('frontend/index.html','utf8');

test('authenticated shell is initially hidden and responsive CSS respects hidden',()=>{
  assert.match(html,/<div id="app" hidden>/);
  assert.match(html,/<div id="auth">/);
  assert.match(html,/#app:not\(\[hidden\]\)\s*\{display:grid!important;/);
  assert.doesNotMatch(html,/#app\s*\{[^{}]*display\s*:\s*[^;}]*!important/);
  const lastStyles=html.slice(html.lastIndexOf('<style>',html.indexOf('</head>')),html.indexOf('</head>'));
  assert.match(lastStyles,/#auth\[hidden\],#app\[hidden\]\{display:none!important\}/);
  assert.match(lastStyles,/body:has\(#app\[hidden\]\) #sahajjo-widget\{display:none!important\}/);
  assert.match(html,/body:has\(#app:not\(\[hidden\]\)\.drawer-open\)\{overflow:hidden\}/);
});

test('sign-out closes drawer and hides portal and AI widget before showing login',()=>{
  const nodes={};
  for(const id of ['#auth','#app','#sahajjo-widget','#sahajjo-panel']){
    nodes[id]={hidden:id==='#auth',classList:{remove(...values){this.removed=values;}}};
  }
  let reset=false,stopped=false,tokenRemoved=false,screen;
  const body={classList:{remove(...values){this.removed=values;}}};
  const source=html.match(/function out\(\) \{[\s\S]*?\n\}/)[0];
  const result=vm.runInNewContext('let tok="token",me={id:1};'+source+'\nout(); ({tok,me})',{
    $:id=>nodes[id],
    window:{PortalNotifications:{stop(){stopped=true;}}},
    sessionStorage:{removeItem(key){tokenRemoved=key==='t';}},
    resetMenu(){reset=true;},
    document:{body},
    authForm(mode){screen=mode;assert.equal(nodes['#app'].hidden,true);assert.equal(nodes['#auth'].hidden,false);}
  });
  assert.equal(result.tok,null);
  assert.equal(result.me,null);
  assert.ok(reset&&stopped&&tokenRemoved);
  assert.equal(screen,'login');
  assert.equal(nodes['#sahajjo-widget'].hidden,true);
  assert.equal(nodes['#sahajjo-panel'].hidden,true);
  assert.deepEqual(nodes['#sahajjo-panel'].classList.removed,['is-open','is-closing']);
  assert.ok(body.classList.removed.includes('sahajjo-popup-open'));
});
