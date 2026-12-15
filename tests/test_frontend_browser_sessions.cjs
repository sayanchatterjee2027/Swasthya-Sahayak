const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const {test}=require('node:test');
const html=fs.readFileSync('frontend/index.html','utf8');
const source=html.slice(html.indexOf('async function refreshAccess('),html.indexOf('async function finishPendingLogout('));
const response=(status,body={})=>({status,ok:status>=200&&status<300,json:async()=>body});
function setup(fetch){
  return vm.runInNewContext(`const API='/api/v1';let tok='old',authEpoch=0,refreshRequest=null,outs=0;
    function out(){tok=null;authEpoch++;outs++;}
    ${source}
    ({authenticatedFetch,token:()=>tok,outs:()=>outs})`,
  {fetch,AbortController,setTimeout,clearTimeout});
}

test('concurrent expired requests share one renewal, then retry with the new bearer token',async()=>{
  let refreshes=0,old=0,fresh=0,resolve;
  const pending=new Promise(r=>resolve=r);
  const session=setup(async(url,options)=>{
    assert.equal(options.credentials,'same-origin');
    assert.equal(options.cache,'no-store');
    if(url.endsWith('/auth/refresh')){
      refreshes++;assert.equal(options.headers.Authorization,'Bearer old');
      await pending;return response(200,{access_token:'new'});
    }
    if(options.headers.Authorization==='Bearer old'){old++;return response(401);}
    fresh++;assert.equal(options.headers.Authorization,'Bearer new');return response(200);
  });
  const a=session.authenticatedFetch('/reports'), b=session.authenticatedFetch('/documents');
  await new Promise(r=>setImmediate(r));
  assert.equal(refreshes,1);resolve();
  assert.equal((await a).status,200);assert.equal((await b).status,200);
  assert.equal(old,2);assert.equal(fresh,2);assert.equal(session.token(),'new');assert.equal(session.outs(),0);
});
test('temporary refresh outage keeps the session intact; revoked session clears it',async()=>{
  let networkError=true;
  const session=setup(async(url)=>{
    if(url.endsWith('/auth/refresh')&&networkError)throw new Error('offline');
    return response(401);
  });
  await assert.rejects(session.authenticatedFetch('/reports'),/offline/);
  assert.equal(session.token(),'old');assert.equal(session.outs(),0);
  networkError=false;
  assert.equal((await session.authenticatedFetch('/reports')).status,401);
  assert.equal(session.token(),null);assert.equal(session.outs(),1);
});
test('startup restores from the HttpOnly cookie; no access token is written to browser storage',()=>{
  assert.match(html,/let tok = null, me = null/);
  assert.doesNotMatch(html,/(?:localStorage|sessionStorage)\.setItem\(['"]t['"]/);
  assert.match(html,/name="remember_me" checked/);
  assert.match(html,/params\.set\('remember_me',String\(d\.remember_me==='on'\)\)/);
  assert.match(html,/authForm\('login'\);\s*restoreSession\(\);/);
  assert.match(html,/markPendingLogout\(true\);out\(\);/);
});
