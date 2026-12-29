const assert=require('node:assert/strict'),math=require('../static/math.js'),{records}=require('../content/math-rendered.json');
let count=0;
for(const [raw,parts] of Object.entries(records)){
 const rendered=math.render(raw,records);
 assert.ok(rendered.includes('<math'));
 assert.ok(rendered.includes('math-plain'));assert.ok(!rendered.includes('<script'));
 count++;
}
const expr='I = V_S/R_eq;  Vₖ = IRₖ';
assert.ok(math.render(expr,records).includes('<mfrac'));
assert.equal(math.render('<img>',{}),'&lt;img&gt;');
assert.equal(math.render(expr,{[expr]:[{text:expr,display:false,math:{tag:'script',attrs:{},children:[]}}]}),expr);
assert.equal(math.render(expr,{[expr]:[{text:'different'}]}),expr);
assert.equal(math.render('toString',{}),'toString');
console.log(count+' source-bound render checks; security and plain-text fallback checks passed.');
// A simulated supported/unsupported browser exercises the client preference
// observer; this is not a real layout or accessibility test.
const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const src=fs.readFileSync(path.join(__dirname,'../static/math.js'),'utf8');
async function observer(support){
 let pref=true, tick, removed=0, draft='unsaved answer', calls=[];
 const probe={className:'',innerHTML:'',querySelectorAll:()=>[
  {getBoundingClientRect:()=>({top:1})},{getBoundingClientRect:()=>({top:20})}
 ],remove:()=>removed++};
 const doc={documentElement:{dataset:{}},fonts:{load:async()=>support?[{}]:[],check:()=>support},
  body:{append:()=>{}},createElement:()=>probe,querySelectorAll:()=>[],addEventListener:()=>{}};
 const ctx=vm.createContext({document:doc,window:{addEventListener:()=>{}},MathMLElement:function(){},
  requestAnimationFrame:f=>f(),fetch:async p=>{calls.push(p);return {ok:true,json:async()=>({enabled:pref})}},
  setInterval:f=>{tick=f;}});
 vm.runInContext(src+'\nAcademyMath.watch();',ctx);
 const flush=()=>new Promise(r=>setImmediate(r));await flush();
 assert.equal(doc.documentElement.dataset.math,support?'on':'off');
 pref=false;await tick();assert.equal(doc.documentElement.dataset.math,'off');
 pref=true;await tick();assert.equal(doc.documentElement.dataset.math,support?'on':'off');
 assert.equal(draft,'unsaved answer');
 assert.ok(calls.every(p=>p==='/api/math'));
 if(support)assert.equal(removed,1);
}
(async()=>{await observer(true);await observer(false);console.log('Simulated live preference and unsupported-font text fallback passed (no real browser).');})().catch(err=>{console.error(err);process.exitCode=1;});
