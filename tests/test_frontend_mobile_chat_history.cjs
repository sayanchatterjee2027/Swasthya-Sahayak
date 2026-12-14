// Run the real Sahayak view with an isolated fake DOM and private API fixture.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync('frontend/index.html','utf8');
const css=fs.readFileSync('frontend/mobile.css','utf8');
const source=html.slice(html.indexOf("  async sahajjo(target='#main',compact=false) {"),html.indexOf('\n  async prescriptions() {'));

function setup(api,compact){
  const attrs={},nodes={},classes=new Set(),calls=[];
  const makeNode=()=>({
    innerHTML:'',textContent:'',value:'',hidden:false,attributes:{},
    setAttribute(k,v){this.attributes[k]=v},removeAttribute(k){delete this.attributes[k]},
    getAttribute(k){return this.attributes[k]},focus(){},
    querySelectorAll(selector){
      const key=selector.match(/^\[data-([\w-]+)\]$/)?.[1];
      if(!key)return [];
      if(!this.items)this.items={};
      if(!this.items[key]||this.items[key].source!==this.innerHTML){
        const buttons=[...this.innerHTML.matchAll(new RegExp('data-'+key+'="([^"]+)"','g'))].map(m=>({dataset:{[key]:m[1]}}));
        this.items[key]={source:this.innerHTML,buttons};
      }
      return this.items[key].buttons;
    }
  });
  const layout={isConnected:true,classList:{toggle:(k,v)=>v?classes.add(k):classes.delete(k)},querySelector(selector){
    const id=selector.slice(1);
    if(!nodes[id])nodes[id]=makeNode();
    return nodes[id];
  }};
  const host={innerHTML:'',querySelector:()=>layout};
  const context={
    $:()=>host,me:{id:1,preferred_language:'en'},langs:[],lname:()=>'',esc:s=>String(s??'').replace(/</g,'&lt;'),
    ico:()=>'<svg viewBox="0 0 24 24"></svg>',mobileMenu:{matches:true},
    api:async(path,opts)=>{calls.push(path);return api(path,opts)},
    toast:()=>{},requestAnimationFrame:cb=>cb(),navHistory:[],go:()=>{},goBack:()=>{},mobileShortcutLinks:()=>[['dashboard']],
    stopVoiceOutput:()=>{},window:{}
  };
  const view=vm.runInNewContext('({'+source+'})',context);
  return {view,host,nodes,classes,calls,layout,toggleId:compact?'sahajjo-popup-history-toggle':'sahajjo-history-toggle',historyId:compact?'sahajjo-popup-history':'sahajjo-page-history'};
}
const saved=[{id:9,title:'Saved conversation',last_message:'Earlier question'}];
function mock(path){
  if(path==='/chat/conversations/9')return {id:9,title:'Saved conversation',language:'en',messages:[{role:'user',content:'Earlier question',created_at:'2026-12-14T10:00:00Z'}]};
  return saved;
}
for(const compact of [true,false])test(`mobile ${compact?'popup':'menu'} can open history, search, resume a conversation and start a new chat`,async()=>{
  const {view,host,nodes,classes,calls,toggleId,historyId}=setup(mock,compact);
  await view.sahajjo('#target',compact);
  assert.ok(host.innerHTML.includes('aria-controls="'+historyId+'"'));
  assert.equal(nodes[toggleId].getAttribute('aria-expanded'),'false');
  if(compact)assert.equal(nodes[historyId].hidden,true);
  await nodes[toggleId].onclick();
  assert.equal(nodes[toggleId].getAttribute('aria-expanded'),'true');
  assert.ok(classes.has('history-open'));
  if(compact)assert.equal(nodes[historyId].hidden,false);
  assert.match(nodes['sahajjo-list'].innerHTML,/Saved conversation/);
  nodes['sahajjo-search'].value='earlier question';
  await nodes['sahajjo-search'].oninput();
  assert.ok(calls.includes('/chat/conversations?q=earlier%20question'));
  await nodes['sahajjo-list'].querySelectorAll('[data-open]')[0].onclick();
  assert.ok(calls.includes('/chat/conversations/9'));
  assert.match(nodes['sahajjo-messages'].innerHTML,/Earlier question/);
  assert.equal(nodes[toggleId].getAttribute('aria-expanded'),'false');
  assert.ok(!classes.has('history-open'));
  await nodes[toggleId].onclick();
  await nodes['sahajjo-new'].onclick();
  assert.equal(nodes['sahajjo-title'].textContent,'New conversation');
  assert.ok(!classes.has('history-open'));
});

test('history load failure keeps the chat usable and provides a retry',async()=>{
  let fail=true;
  const {view,nodes,toggleId}=setup(path=>{if(fail)throw Error('offline');return mock(path)},true);
  await view.sahajjo('#target',true);
  assert.ok(nodes['sahajjo-messages'].innerHTML.includes('How can I help?'));
  await nodes[toggleId].onclick();
  assert.match(nodes['sahajjo-list'].innerHTML,/Chat history could not be loaded/);
  fail=false;
  await nodes['sahajjo-history-retry'].onclick();
  assert.match(nodes['sahajjo-list'].innerHTML,/Saved conversation/);
});

test('an older history search response cannot replace the latest results',async()=>{
  let resolveOld;
  const {view,nodes}=setup(path=>{
    if(path.endsWith('?q=old'))return new Promise(resolve=>resolveOld=resolve);
    if(path.endsWith('?q=new'))return [{id:12,title:'New search'}];
    return saved;
  },true);
  await view.sahajjo('#target',true);
  nodes['sahajjo-search'].value='old';const old=nodes['sahajjo-search'].oninput();
  nodes['sahajjo-search'].value='new';await nodes['sahajjo-search'].oninput();
  resolveOld([{id:13,title:'Old search'}]);await old;
  assert.match(nodes['sahajjo-list'].innerHTML,/New search/);
  assert.doesNotMatch(nodes['sahajjo-list'].innerHTML,/Old search/);
});

test('both mobile history panels slide from the left and keep the list scrollable',()=>{
  assert.match(css,/\.sahajjo-layout \.sahajjo-history\{[\s\S]*?width:min\(86%,320px\)!important/);
  assert.match(css,/\.sahajjo-layout\.history-open \.sahajjo-history\{[\s\S]*?transform:translateX\(0\)!important;visibility:visible/);
  assert.doesNotMatch(css,/\.sahajjo-layout\.history-open \.sahajjo-workspace\{display:none!important\}/);
  assert.match(css,/\.sahajjo-layout #sahajjo-search\{[\s\S]*?height:36px!important;min-height:36px!important/);
  assert.match(css,/\.sahajjo-layout\.history-open #sahajjo-list\{[\s\S]*?max-height:none!important;overflow:auto!important/);
  assert.match(css,/#sahajjo-panel #sahajjo-panel-body \.sahajjo-popup-history-bar\{\s*display:flex/);
  assert.match(css,/\.sahajjo-chat-menu\[open\] \.sahajjo-chat-menu-pop\{\s*display:flex!important/);
});

test('mobile history uses a hamburger and close control at the left of each chat header',async()=>{
  for(const compact of [true,false]){
    const {view,host,nodes,toggleId}=setup(mock,compact);
    await view.sahajjo('#target',compact);
    const header=host.innerHTML.match(/<header class="sahajjo-phone-header[^"]*">([^]*?)<\/header>/)[1];
    assert.match(header,new RegExp('^<button id="'+toggleId+'"'));
    await nodes[toggleId].onclick();assert.equal(nodes[toggleId].getAttribute('aria-label'),'Close chat history');
    await nodes[toggleId].onclick();assert.equal(nodes[toggleId].getAttribute('aria-label'),'Open chat history');
  }
  assert.match(source,/aria-label="Open chat history" title="Open chat history">'\+ico\('menu'\)/);
  assert.match(source,/historyToggle.innerHTML=ico\(open\?'close':'menu'\)/);
});
