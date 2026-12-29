// Lightweight DOM contract harness for the shipped UI controller, real HTTP API.
// No layout/visual/clipboard-engine claims: only JS state and action integration.
const fs=require("fs"), vm=require("vm"), assert=require("assert/strict"), path=require("path");
const base=process.argv[2];
if(!base) throw new Error("Run via PYTHONPATH=. python tests/check_manager_ui.py");
class Element {
  constructor(tag){this.tagName=tag;this.children=[];this.dataset={};this.attributes={};this._text="";this.disabled=false;this.hidden=false;this.value="";this.checked=false;}
  set textContent(x){this._text=String(x);this.children=[];}
  get textContent(){return this._text+this.children.map(c=>c.textContent).join(" ");}
  append(...xs){this.children.push(...xs);}
  replaceChildren(...xs){this.children=xs;this._text="";}
  setAttribute(k,v){this.attributes[k]=v;}
  addEventListener(name,fn){if(name==="click")this.onclick=fn;}
  focus(){}
  select(){}
}
const assets=path.join(__dirname,"..","manager","assets");
const html=fs.readFileSync(path.join(assets,"index.html"),"utf8");
const nodes=Object.fromEntries([...html.matchAll(/<([a-z0-9]+)[^>]*\sid="([^"]+)"/g)].map(m=>[m[2],new Element(m[1])]));
function flatten(el){return [el,...el.children.flatMap(flatten)];}
const document={
  documentElement:{dataset:{}},
  createElement:tag=>new Element(tag),getElementById:id=>nodes[id]||null,
  querySelectorAll:()=>[...flatten(nodes.detail),...flatten(nodes.features),...flatten(nodes["appearance-control"]),...["queue-candidates","queue-draft","queue-review","queue-items"].flatMap(id=>flatten(nodes[id])),nodes["copy-queue"],nodes["queue-handoff"]].filter(x=>["button","input","textarea","select"].includes(x.tagName))
};
let confirmation=true, clipboard="";
const context=vm.createContext({document,window:{confirm:()=>confirmation},
  navigator:{clipboard:{writeText:async t=>{clipboard=t;}}},
  fetch:(p,args)=>fetch(base+p,args),setInterval:()=>0,console});
vm.runInContext(fs.readFileSync(path.join(__dirname,"..","static","theme.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(assets,"manager.js"),"utf8"),context);
async function until(test,label){
  for(let i=0;i<160;i++){if(test())return;await new Promise(r=>setTimeout(r,50));}
  throw Error("Timeout: "+label);
}
function button(text){const b=[...flatten(nodes.detail),...flatten(nodes.features)].find(x=>x.tagName==="button"&&x.textContent.includes(text));assert.ok(b,text);return b;}
function input(tag){const item=flatten(nodes.detail).find(x=>x.tagName===tag);assert.ok(item,tag);return item;}
async function act(b,done,label){assert.equal(b.disabled,false,label);await b.onclick();await until(done,label);}
(async()=>{
  await until(()=>nodes.installed.textContent==="8 / 15","initial render");
  button("F14").onclick();
  assert.ok(nodes.detail.textContent.includes("Infrastructure"));
  assert.ok(!nodes.detail.textContent.includes("Activate feature"));
  button("F15").onclick();
  const seed=await (await fetch(base+"/api/state")).json();
  assert.equal(seed.features.find(f=>f.id==="F15").installed,true);
  assert.equal(seed.online_updates.settings.enabled,false);
  assert.equal(nodes["software-updates"].hidden,false);
  assert.equal(nodes["updates-check"].disabled,true);
  assert.ok(nodes.detail.textContent.includes("Infrastructure"));
  button("F01").onclick();
  assert.ok(nodes.detail.textContent.includes("Manager settings"));
  assert.equal(nodes.start.disabled,false);
  // A declined confirmation causes no mutation.
  confirmation=false; await button("Deactivate feature").onclick();
  assert.equal(nodes.start.disabled,false); confirmation=true;
  await act(button("Deactivate feature"),()=>nodes.start.disabled,"activate off");
  await act(button("Activate feature"),()=>!nodes.start.disabled,"activate on");
  // Use ephemeral settings from test server, since the course default may be busy.
  // Choose port by borrowing a free local listener and then closing it.
  const net=require("net");const sock=net.createServer();
  await new Promise(resolve=>sock.listen(0,"127.0.0.1",resolve)); const port=sock.address().port;
  await new Promise(resolve=>sock.close(resolve));
  input("input").value=String(port);
  await act(button("Save settings"),()=>nodes.notice.textContent.includes("Saved F01 settings"),"save settings");
  await act(nodes.start,()=>nodes["course-status"].textContent==="RUNNING","start");
  assert.equal(nodes.open.hidden,false);
  await act(nodes.restart,()=>nodes.notice.textContent.includes("health check passed"),"restart");
  assert.ok(nodes["backup-result"].textContent.includes("Progress and settings saved"));
  // F08 theme selection while the owned course is running; same child PID.
  const beforeTheme=(await (await fetch(base+"/api/state")).json()).course.pid;
  assert.equal(document.documentElement.dataset.theme,"original");
  const choose=()=>flatten(nodes["appearance-control"]).find(e=>e.tagName==="select");
  const apply=()=>flatten(nodes["appearance-control"]).find(e=>e.tagName==="button"&&e.textContent==="Apply theme");
  assert.equal(choose().children.length,8);
  const managerDraft=input("input");managerDraft.value="18888";
  choose().value="purple";choose().onchange();
  assert.ok(nodes["appearance-preview"].textContent.includes("Purple Light"));
  confirmation=false; await apply().onclick(); confirmation=true;
  assert.equal(document.documentElement.dataset.theme,"original");
  await act(apply(),()=>document.documentElement.dataset.theme==="purple","apply Purple");
  assert.equal(managerDraft.value,"18888");
  assert.equal(input("input"),managerDraft);
  const themeState=await (await fetch(base+"/api/state")).json();
  assert.equal(themeState.course.pid,beforeTheme);
  assert.equal((await (await fetch(themeState.course.url+"api/theme")).json()).theme,"purple");
  for(const id of ["dark-midnight-amethyst","dark-royal-aubergine","dark-indigo-dusk","dark-plum-noir","dark-smoky-lavender","dark-electric-violet"]){
    choose().value=id;choose().onchange();assert.equal(nodes["appearance-preview"].children[0].dataset.preview,id);
    await act(apply(),()=>document.documentElement.dataset.theme===id,"apply "+id);
    assert.equal((await (await fetch(themeState.course.url+"api/theme")).json()).theme,id);
    assert.equal(input("input"),managerDraft);
    assert.equal((await (await fetch(base+"/api/state")).json()).course.pid,beforeTheme);
  }
  choose().value="original";choose().onchange();
  await act(apply(),()=>document.documentElement.dataset.theme==="original","restore Original");
  assert.equal((await (await fetch(themeState.course.url+"api/theme")).json()).theme,"original");
  // F09 on/off updates the same running course without a restart.
  button("F09").onclick();
  await act(button("Use plain-text equations"),()=>nodes.detail.textContent.includes("Enable equation typesetting"),"plain text preference");
  assert.equal((await (await fetch(themeState.course.url+"api/math")).json()).enabled,false);
  await act(button("Enable equation typesetting"),()=>nodes.detail.textContent.includes("Use plain-text equations"),"enable equation typesetting");
  assert.equal((await (await fetch(themeState.course.url+"api/math")).json()).enabled,true);
  assert.equal((await (await fetch(base+"/api/state")).json()).course.pid,beforeTheme);
  button("F01").onclick();
  await act(nodes.stop,()=>nodes["course-status"].textContent==="STOPPED","stop");
  await act(nodes.backup,()=>nodes.notice.textContent==="Backup created and checked.","backup");
  button("F03").onclick();
  assert.equal(button("Approve F03 only").disabled,true);
  button("F02").onclick();
  input("textarea").value="Test-only plan clarification";
  await act(button("Save planning note"),()=>nodes.notice.textContent.includes("Planning note saved"),"planning");
  await act(button("Prepare proposal"),()=>nodes.notice.textContent.includes("Proposal ready"),"proposal");
  await act(button("Approve F02 only"),()=>nodes.approval.textContent==="F02","approval");
  assert.ok(!nodes.detail.textContent.includes("Activate feature"));
  await act(button("Copy approved build request"),()=>clipboard.includes("I approve F02"),"handover");
  assert.ok(clipboard.includes("Test-only plan clarification"));
  assert.ok(clipboard.includes("Do not implement any subsequent feature"));
  await act(button("Record build start"),()=>nodes.notice.textContent.includes("in progress"),"build start");
  const select=input("select");select.value="PARTIAL";
  const report=flatten(nodes.detail).filter(x=>x.tagName==="textarea").at(-1);
  report.value="Test-only observation";
  await act(button("Save outcome"),()=>nodes.notice.textContent.includes("Recorded PARTIAL"),"outcome");
  // Test state is isolated: no real feature approval, installation or activation.
  assert.equal(nodes.approval.textContent,"None");
  assert.equal(nodes.installed.textContent,"8 / 15");
  const roadmap=await (await fetch(base+"/api/roadmap.json")).json();
  roadmap.revision+=1;
  roadmap.features.push({id:"F99",title:"Test-only imported proposal",status:"AWAITING APPROVAL",activation:"not installed",
    body:"Estimate: 1k tokens.\nScope: disposable metadata.\nDependencies: F01."});
  const raw=JSON.stringify(roadmap);
  nodes["roadmap-file"].files=[{size:Buffer.byteLength(raw),text:async()=>raw}];
  nodes["roadmap-file"].onchange();
  await act(nodes["preview-roadmap"],()=>nodes["roadmap-preview"].textContent.includes("1 added"),"preview import");
  assert.equal(nodes["import-roadmap"].disabled,false);
  confirmation=false; await nodes["import-roadmap"].onclick(); confirmation=true;
  assert.equal(nodes["feature-count"].textContent,"15 features");
  await act(nodes["import-roadmap"],()=>nodes["feature-count"].textContent==="16 features","confirm import");
  button("F99").onclick();
  assert.equal(button("Approve F99 only").disabled,false);
  assert.ok(!nodes.detail.textContent.includes("Activate feature"));
  assert.deepEqual(await (await fetch(base+"/api/roadmap.json")).json(),roadmap);
  assert.ok((await (await fetch(base+"/api/Features.txt")).text()).includes("F99 — Test-only imported proposal"));
  await act(nodes["copy-updater"],()=>clipboard.includes("Update-Windows.bat"),"updater handoff");
  // F12: preview selected independently, require confirmation and preserve order.
  const queueNodes=()=>["queue-candidates","queue-draft","queue-review","queue-items"].flatMap(id=>flatten(nodes[id]));
  const qb=text=>{const b=queueNodes().find(x=>x.tagName==="button"&&x.textContent===text);assert.ok(b,text);return b;};
  const selectQueue=fid=>{const l=nodes["queue-candidates"].children.find(x=>x.textContent.includes(fid+" ·"));assert.ok(l,fid);
    const c=flatten(l).find(x=>x.tagName==="input");c.checked=true;c.onchange();};
  selectQueue("F04");selectQueue("F05");
  await act(qb("Review selected proposals"),()=>nodes["queue-review"].textContent.includes("Scope SHA-256"),"queue preview");
  confirmation=false;await qb("Approve 2 selected features").onclick();confirmation=true;
  assert.equal(nodes["queue-count"].textContent,"0 queued");
  await act(qb("Approve 2 selected features"),()=>nodes["queue-count"].textContent==="2 queued","batch approval");
  assert.equal(nodes.approval.textContent,"None");
  await act(nodes["copy-queue"],()=>clipboard.includes("Do NOT implement the entire batch"),"batch summary");
  assert.ok(clipboard.includes("F04")&&clipboard.includes("F05"));
  await act(qb("Move F05 up"),()=>nodes["queue-items"].textContent.includes("1. F05"),"queue reorder");
  await act(qb("Prepare next build"),()=>nodes.approval.textContent==="F05","prepare queue head");
  assert.equal(nodes["queue-count"].textContent,"1 queued");
  button("F05").onclick();
  await act(button("Copy approved build request"),()=>clipboard.includes("I approve F05"),"single next handover");
  assert.ok(clipboard.includes("Batch approval reference"));
  assert.ok(clipboard.includes("Do not implement any subsequent feature"));
  await act(button("Withdraw approval"),()=>nodes.approval.textContent==="None","withdraw active");
  await act(qb("Withdraw F04"),()=>nodes["queue-count"].textContent==="0 queued","withdraw queued");
  console.log("Manager UI-controller/HTTP contract checks passed, including theme selection, batch preview/approval/reorder/prepare/withdraw, registry import/export and updater handoff (no browser rendering).");
})().catch(err=>{console.error(err);process.exitCode=1;});
