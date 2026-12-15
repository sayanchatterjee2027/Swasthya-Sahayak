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
  let reset=false,stopped=false,tokenRemoved=false,shortcutsCleared=false,screen;
  nodes['#mobile-shortcuts']={replaceChildren(){shortcutsCleared=true;}};
  nodes['#main']={replaceChildren(){}};nodes['#who']={replaceChildren(){}};nodes['#sahajjo-panel-body']={replaceChildren(){}};
  const body={classList:{remove(...values){this.removed=values;}}};
  const source=html.match(/function out\(\) \{[\s\S]*?\n\}/)[0];
  const result=vm.runInNewContext('let tok="token",me={id:1},authEpoch=0,restoreWhenOnline=true;'+source+'\nout(); ({tok,me})',{
    $:id=>nodes[id],
    window:{PortalNotifications:{stop(){stopped=true;}}},
    sessionStorage:{removeItem(key){tokenRemoved=key==='t';}},
    resetMenu(){reset=true;},closeV(){},
    document:{body},
    authForm(mode){screen=mode;assert.equal(nodes['#app'].hidden,true);assert.equal(nodes['#auth'].hidden,false);}
  });
  assert.equal(result.tok,null);
  assert.equal(result.me,null);
  assert.ok(reset&&stopped&&tokenRemoved&&shortcutsCleared);
  assert.equal(screen,'login');
  assert.equal(nodes['#sahajjo-widget'].hidden,true);
  assert.equal(nodes['#sahajjo-panel'].hidden,true);
  assert.deepEqual(nodes['#sahajjo-panel'].classList.removed,['is-open','is-closing']);
  assert.ok(body.classList.removed.includes('sahajjo-popup-open'));
});

test('mobile welcome content is visible above the sign-in form, at full width',()=>{
  const lastStyles=html.slice(html.lastIndexOf('<style>',html.indexOf('</head>')),html.indexOf('</head>'));
  assert.match(lastStyles,/#auth \.hero\{display:contents\}/);
  assert.match(lastStyles,/#auth \.hero \.brand\{grid-area:1\/1;/);
  assert.match(lastStyles,/#auth \.atop\{grid-area:1\/2;/);
  assert.match(lastStyles,/#auth \.hero \.tag\{grid-area:2\/1\/3\/-1;display:block;/);
  assert.match(lastStyles,/#auth \.hero \.chips\{grid-area:3\/1\/4\/-1;display:flex;/);
  assert.match(lastStyles,/#auth \.hero \.points\{grid-area:4\/1\/5\/-1;display:grid;/);
  assert.match(lastStyles,/#auth \.panel[^{}]*\{grid-area:5\/1\/6\/-1;/);
  assert.doesNotMatch(html,/#auth \.hero[^{}]*\{[^{}]*display:none[^{}]*\}/);
  assert.match(html,/<span>Welcome<\/span>/);
});

test('allow native mobile pull-to-refresh at the page root',()=>{
  assert.match(html,/html\{[^{}]*overscroll-behavior-y:auto/);
  assert.doesNotMatch(html,/(?:^|\n)\s*(?:html|body|:root)\s*\{[^{}]*overscroll-behavior(?:-y)?:\s*(?:contain|none)/);
});

test('refresh revalidates the app shell without caching API traffic',async()=>{
  const source=fs.readFileSync('frontend/service-worker.js','utf8');
  const listeners={}, fetchCalls=[], puts=[];
  const response={ok:true,clone(){return this;}};
  let offline=false;
  vm.runInNewContext(source,{
    self:{location:{origin:'https://example.test'},addEventListener(type,callback){listeners[type]=callback;}},
    URL,Response,
    fetch:async(request,options)=>{fetchCalls.push({request,options});if(offline)throw new Error('offline');return response;},
    caches:{open:async()=>({put:async(path)=>puts.push(path)}),match:async(path)=>path==='/app/'?'cached shell':null}
  });
  function navigate(path){
    let result;
    listeners.fetch({request:{method:'GET',url:'https://example.test'+path,mode:'navigate'},respondWith(promise){result=promise;}});
    return result;
  }
  assert.equal(await navigate('/app/'),response);
  assert.equal(fetchCalls[0].options.cache,'no-cache');
  assert.deepEqual(puts,['/app/']);
  offline=true;
  assert.equal(await navigate('/app/'),'cached shell');
  assert.equal(navigate('/api/v1/auth/me'),undefined);
  assert.equal(fetchCalls.length,2);
});


test('brand icon has a contrasting teal square, white cross and shadow on desktop and mobile',()=>{
  const brand=html.match(/#app \.app-sidebar \.brand \.logo\{width:36px[^}]*\}/)[0];
  assert.match(brand,/height:36px/);
  assert.match(brand,/background:linear-gradient\(145deg,#0b897f,#075f59\)/);
  assert.match(brand,/box-shadow:0 3px 5px/);
  assert.match(html,/#app aside \.logo:before,#app aside \.logo:after\{background:#fff\}/);
  assert.match(html,/aside \.logo:before\{width:20px;height:5px\}aside \.logo:after\{width:5px;height:20px\}/);
  const dark=html.match(/html\[data-theme="dark"\] #app \.app-sidebar \.brand \.logo\s*\{[^}]*\}/)[0];
  assert.match(dark,/background:linear-gradient\(145deg,#0b897f,#075f59\)!important/);
  assert.match(dark,/box-shadow:/);
  assert.match(fs.readFileSync('frontend/mobile.css','utf8'),/#auth \.hero \.brand \.logo\{box-shadow:/);
});

test('registration grid aligns wrapped field labels and equal-height input boxes',()=>{
  assert.match(html,/const field = .*?<label><span class="field-caption">/);
  assert.match(html,/#auth #af \.g2>label\{display:grid;grid-template-rows:1fr auto;gap:5px;min-width:0;align-self:stretch\}/);
  assert.match(html,/#auth #af \.g2>label>\.fl\{margin-top:0;min-width:0\}/);
  assert.match(html,/#auth #af \.g2>label>\.fl :is\(input,select\)\{height:max\(44px,calc\(1.6em \+ 22px\)\)/);
  assert.match(html,/#auth \.panel \.g2\{display:grid;grid-template-columns:minmax\(0,1fr\)\}/);
});
