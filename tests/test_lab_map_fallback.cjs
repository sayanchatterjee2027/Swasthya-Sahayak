// Exercise the isolated map frame with mocked MapLibre and browser APIs.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('frontend/lab-map.html','utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
assert.ok(!html.includes('tile.openstreetmap.org'));
assert.ok(html.includes('https://tiles.openfreemap.org/styles/liberty'));
function setup(library=true){
  const elements={},events={},maps=[],parent={};
  const get=id=>elements[id]??=( {hidden:false,textContent:'',href:'',onclick:null} );
  class FakeMap{
    constructor(options){this.options=options;this.handlers={};maps.push(this);}
    addControl(){} addSource(id,source){this.source={data:source.data,setData(data){this.data=data;}};} getSource(){return this.source;} addLayer(){} on(name,fn){this.handlers[name]=fn;} fitBounds(){} easeTo(){this.focused=true;} remove(){this.removed=true;}
  }
  class Marker{
    setLngLat(x){this.xy=x;return this;}setPopup(p){this.popup=p;return this;}addTo(){return this;}
    remove(){}getLngLat(){return this.xy;}getPopup(){return this.popup;}togglePopup(){this.popup.open=true;}
  }
  class Popup{setDOMContent(){return this;}isOpen(){return !!this.open;}}
  class Bounds{constructor(){this.count=0;}extend(){this.count++;}isEmpty(){return !this.count;}}
  const maplibregl=library?{Map:FakeMap,NavigationControl:class{},Marker,Popup,LngLatBounds:Bounds}:undefined;
  const context={parent,window:{maplibregl,addEventListener:(name,fn)=>events[name]=fn},maplibregl,document:{getElementById:get,createElement:()=>({})},location:{origin:'https://example.test',reload(){this.reloaded=true;}},setTimeout:()=>1,clearTimeout:()=>{}};
  vm.runInNewContext(script,context);
  return {get,maps,context,send:data=>events.message({source:parent,origin:'https://example.test',data})};
}
const origin={latitude:23,longitude:88};
const points=[{id:'one',name:'Lab',latitude:23.01,longitude:88.01}];
let s=setup(false);
s.send({type:'labs-data',points,origin});
assert.equal(s.get('status-title').textContent,'Map temporarily unavailable');
assert.equal(s.get('fallback-actions').hidden,false);
assert.ok(s.get('external-map').href.includes('mlat=23&mlon=88'));
s.send({type:'labs-focus',id:'one'});
assert.ok(s.get('external-map').href.includes('mlat=23.01&mlon=88.01'));
s=setup();
s.send({type:'labs-data',points,origin});
assert.equal(s.maps[0].options.style,'https://tiles.openfreemap.org/styles/liberty');
s.maps[0].handlers.load();
assert.equal(s.get('status').hidden,true);
assert.equal(s.maps[0].source.data.geometry.type,'Polygon');
s.send({type:'labs-data',points,origin,radius:25});
assert.ok(s.maps[0].source.data.geometry.coordinates[0][0][1]>23.2);
s.send({type:'labs-focus',id:'one'});
assert.equal(s.maps[0].focused,true);
s.maps[0].handlers.error({error:{status:403}});
assert.equal(s.maps[0].removed,true);
assert.equal(s.get('status').hidden,false);
assert.equal(s.get('fallback-actions').hidden,false);
s.get('retry-map').onclick();
assert.equal(s.maps.length,2);
s.maps[1].handlers.load();
assert.equal(s.get('status').hidden,true);
console.log('Map provider, markers, 403 fallback, external directions and retry checks passed.');
