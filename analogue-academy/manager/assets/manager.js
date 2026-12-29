"use strict";
const $ = id => document.getElementById(id);
let state = null, selected = "F01", busy = false, importDraft = null, queueDraft = [], queueReview = null;

function el(tag, text, cls) {
  const x = document.createElement(tag);
  if (text !== undefined) x.textContent = text;
  if (cls) x.className = cls;
  return x;
}
function append(parent, ...items) { parent.append(...items); return parent; }
function pill(status) {
  const type = ["COMPLETE","RUNNING","ACTIVE"].includes(status) ? "good" :
    ["AWAITING APPROVAL","APPROVED","IN PROGRESS","PARTIAL","PORT BUSY","QUEUED"].includes(status) ? "warn" :
    ["BLOCKED","UNHEALTHY"].includes(status) ? "bad" : "";
  return el("span", status, "pill " + type);
}
function notify(text, error = false) {
  const n = $("notice");
  n.textContent = text; n.hidden = false; n.className = error ? "error" : "";
}
async function request(path, body) {
  const response = await fetch(path, body === undefined ? {cache:"no-store"} : {
    method:"POST", headers:{"Content-Type":"application/json","X-Manager-Token":state.token},
    body:JSON.stringify(body), cache:"no-store"
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Request failed.");
  return result;
}
async function refresh(full = true) {
  if (busy) return;
  try {
    const next = await request("/api/state");
    if (busy) return;
    AcademyTheme.apply(next.theme);
    if (full || !state) {state = next; render();}
    else if (next.revision === state.revision) {
      state.course = next.course; state.last_backup = next.last_backup; state.updater=next.updater; state.online_updates=next.online_updates; renderOnlineUpdates(false); renderCourse(); renderBackup(); renderUpdater();
      if(JSON.stringify(state.queue)!==JSON.stringify(next.queue)){state.queue=next.queue;queueReview=null;renderQueue();}
    } else {
      notify("Registry changed in another tab. Refresh to review the latest state before making a change.", true);
    }
  } catch (e) {notify(e.message,true);}
}
function locked(flag) {
  busy = flag;
  $("refresh").disabled = flag;
  for (const id of ["start","stop","restart","backup","preview-roadmap","roadmap-file","copy-updater"]) $(id).disabled = flag;
  for (const node of document.querySelectorAll("#detail button, #detail input, #detail textarea, #detail select, #features button, #queue-panel button, #queue-panel input, #queue-panel textarea, #appearance-panel select, #appearance-panel button, #software-updates button, #software-updates input, #software-updates select")) {
    if (flag) {node.dataset.prevDisabled = String(node.disabled); node.disabled = true;}
    else if (node.dataset.prevDisabled !== undefined) {node.disabled = node.dataset.prevDisabled === "true"; delete node.dataset.prevDisabled;}
  }
  $("import-roadmap").disabled = flag || !importDraft || importDraft.preview.identical;
  if (!flag && state) renderCourse();
}
async function mutate(path, body, confirmation) {
  if (busy || !state) return;
  if (!window.confirm(confirmation)) return;
  locked(true);
  try {
    const response = await request(path, {...body, confirm:true});
    locked(false);
    state = response.state; render(); notify(response.message);
  } catch (e) {
    locked(false); notify(e.message, true);
  }
}
function change(feature, action, fields, confirmation) {
  return mutate("/api/change", {feature, action, revision:state.revision, ...fields}, confirmation);
}
function operate(action, confirmation) {
  return mutate("/api/operate", {action}, confirmation);
}
function actionButton(label, fn, primary=false, disabled=false) {
  const b = el("button",label,primary ? "primary" : "secondary");
  b.type="button"; b.disabled=disabled; b.addEventListener("click",fn); return b;
}
function renderCourse() {
  const c = state.course, mgr = state.features.find(x=>x.id==="F01");
  const status = pill(c.state.replaceAll("_"," ").toUpperCase());
  $("course-status").className = status.className; $("course-status").textContent = status.textContent;
  $("course-message").textContent = c.message;
  $("course-address").textContent = c.url || "Course port: "+c.port;
  $("health-detail").textContent = c.owned ? (c.healthy ? "Owned child · health check passed · PID "+c.pid : "Owned child · health check failed") : "No owned course process";
  $("start").disabled = busy || !mgr.enabled || c.state!=="stopped";
  $("stop").disabled = busy || !c.owned;
  $("restart").disabled = busy || !mgr.enabled || !c.owned;
  $("backup").disabled=busy;
  $("open").hidden=!c.url; if (c.url) $("open").href=c.url;
}
function renderBackup() {
  const node=$("backup-result"), result=state.last_backup;
  node.textContent=result ? "Latest backup: "+result.path+" · "+(result.progress_present?"Progress and settings saved.":"No progress database existed; settings saved.") : "No backup recorded in this installation yet.";
}
function render() {
  AcademyTheme.apply(state.theme);
  renderCourse(); renderBackup(); renderUpdater(); renderQueue(); renderAppearance(); renderOnlineUpdates();
  $("roadmap-revision").textContent="Roadmap revision "+state.roadmap_revision;
  if(importDraft && importDraft.preview.local_revision!==state.revision) clearPreview();
  const fs=state.features;
  $("installed").textContent=fs.filter(f=>f.installed).length+" / "+fs.length;
  $("remaining").textContent=fs.filter(f=>!f.installed).length;
  $("approval").textContent=fs.find(f=>["APPROVED","IN PROGRESS"].includes(f.status))?.id || "None";
  $("feature-count").textContent=fs.length+" features";
  renderFeatures();
  renderDetail(fs.find(f=>f.id===selected)||fs[0]);
  renderActivity();
}
let updateRenderKey = "";
async function updateAction(action, fields, explanation) {
  if (busy || !state || !window.confirm(explanation)) return;
  locked(true);
  try {
    const response=await request("/api/updates",{action,confirm:true,...fields});
    locked(false);state=response.state;render();notify(response.message);
    if(response.handoff) {
      const field=el("textarea",undefined,"handover");field.readOnly=true;
      field.setAttribute("aria-label","Verified F10 handoff");field.value=response.handoff;
      $("updates-review").append(field);field.focus();field.select();
    }
    if(response.roadmap) $("updates-review").append(el("pre",JSON.stringify(response.roadmap,null,2),"spec"));
  } catch(e) {locked(false);notify(e.message,true);await refresh();}
}
function renderOnlineUpdates(full=true) {
  const u=state.online_updates, panel=$("software-updates");
  if(!panel)return;
  panel.hidden=!u?.available;if(panel.hidden)return;
  const key=JSON.stringify(u);
  if(!full && key===updateRenderKey)return;
  updateRenderKey=key;
  if(full) {
    $("updates-repo").value=u.settings.repository;
    $("updates-enabled").checked=u.settings.enabled;
    $("updates-launch").checked=u.settings.on_launch;
    $("updates-prerelease").checked=u.settings.prerelease;
  }
  $("updates-state").textContent=u.busy?"Checking…":u.settings.enabled?"Online enabled":"Offline";
  $("updates-installed").textContent="Source: "+(u.current.release||"Unidentified")+
    " · "+u.current.identity+" · SHA-256 "+(u.current.fingerprint||"Unavailable");
  $("updates-last").textContent="Last successful check: "+(u.last_success||"Never");
  $("updates-message").textContent=u.message;
  $("updates-check").disabled=busy||u.busy||!u.settings.enabled;
  $("updates-save").disabled=busy||u.busy;
  const review=$("updates-review");review.replaceChildren();
  const c=u.candidate;
  if(!c){review.append(el("p","No reviewed compatible update selected. For a different baseline, back up and use the exact sequential bundle or a separate full installation.","explain"));return;}
  const m=c.manifest, fields={release:m.release,manifest_sha256:c.manifest_sha256};
  append(review,el("h3",m.release+(c.prerelease?" · Prerelease":" · Stable")),
    el("p","Feature "+m.feature_id+" · Approved revision "+m.approved_revision+" · Roadmap "+m.roadmap_revision,"small"),
    el("p","Scope SHA-256: "+m.scope_sha256,"path-text"),el("p","Reviewed commit: "+m.commit+" · CI run "+m.ci_run_id+" / "+m.ci_run_attempt,"path-text"),
    el("p","Exact base "+m.base_release+" · "+m.base_fingerprint,"path-text"),
    el("p","Target SHA-256: "+m.target_fingerprint,"path-text"),
    el("p","Archive SHA-256: "+c.bundle.sha256+" · "+Math.ceil(c.bundle.size/1024)+" KiB","path-text"));
  const notes=el("details"),checks=el("details");
  append(notes,el("summary","Release notes"),el("pre",c.notes,"spec"));
  append(checks,el("summary","Linux / Windows validation and limitations"));
  for(const [os,results] of Object.entries(c.validation)) {
    checks.append(el("h3",os));
    for(const [name,value] of Object.entries(results))checks.append(el("p",name+" · "+value.status,"small"),el("pre",value.detail,"spec"));
  }
  append(review,notes,checks,actionButton("Download and verify",()=>updateAction("download",fields,"Download and verify this exact reviewed release? No installation."),true,busy||u.busy));
  if(m.files["features.json"])review.append(actionButton("Preview release roadmap",()=>updateAction("roadmap",fields,"Preview only; keep private roadmap and approvals intact?"),false,busy||u.busy));
  const v=u.verified;
  if(v) {
    const delta=el("details");append(delta,el("summary","Verified F10 preview · "+v.preview.changes.length+" file changes"),el("p",v.preview.description),el("pre",v.preview.changes.map(x=>x.op.toUpperCase()+" "+x.path+"\n"+(x.before||"—")+" → "+(x.after||"—")).join("\n"),"spec"));
    append(review,el("p","Verified staging path: "+v.path,"path-text"),delta,
      actionButton("Prepare F10 handoff",()=>updateAction("handoff",{...fields,sha256:v.sha256},"Confirm handoff of this exact verified bundle to the standalone updater? You must still close both apps and confirm Apply in F10."),true,busy||u.busy));
  }
}
$("updates-save").onclick=()=>updateAction("configure",{settings:{repository:$("updates-repo").value,enabled:$("updates-enabled").checked,on_launch:$("updates-launch").checked,prerelease:$("updates-prerelease").checked}},"Save these online update settings? No check or installation starts now.");
$("updates-check").onclick=()=>updateAction("check",{},"Check the configured public GitHub release feed now?");
function themeName(id){
  return state.appearance_options?.find(t=>t.id===id)?.name||(id==="purple"?"Purple Light":"Original");
}
function activationName(f){
  if(f.id==="F08")return f.settings.theme==="purple"?"Purple Light":"Original";
  if(f.id==="F13")return f.enabled?themeName(f.settings.theme):"Dark themes available";
  if(f.id==="F14"||f.id==="F15")return "Infrastructure";
  return f.enabled?"Active":"Inactive";
}
function renderFeatures(){
  const fs=state.features;
  const list=$("features"); list.replaceChildren();
  for (const f of fs) {
    const b=el("button",undefined,"feature-button"+(f.id===selected?" selected":""));
    b.type="button"; b.setAttribute("aria-pressed",String(f.id===selected));
    const content=append(el("div"),el("span",f.id,"feature-id"),el("span",f.title,"feature-name"),
      el("span",(f.installed?"v"+f.version+" · "+activationName(f):(f.id==="F10"?(state.updater.available?"Standalone v"+state.updater.version+" found":"Standalone utility not found"):"Not installed"))+(f.queued?" · QUEUED":f.status!==f.development_status?" · Local: "+f.status:""),"feature-meta"));
    append(b,content,pill(f.queued?"QUEUED":f.development_status)); b.onclick=()=>{selected=f.id;render();}; list.append(b);
  }
}
function renderActivity(){
  const activity=$("activity");activity.replaceChildren();
  for (const event of [...state.log].reverse()) {
    const body=append(el("div"),el("div",event.action,"activity-name"),el("div",event.note,"activity-note"),el("div",event.at,"activity-time"));
    activity.append(append(el("div",undefined,"activity-item"),el("span",event.feature,"activity-feature"),body));
  }
}
function renderAppearance(){
  const panel=$("appearance-panel"), choices=state.appearance_options||[];
  panel.hidden=choices.length!==8;
  if(panel.hidden)return;
  $("appearance-current").textContent=themeName(state.theme);
  const control=$("appearance-control"); control.replaceChildren();
  const choice=el("select");choice.setAttribute("aria-label","Theme for course and Feature Manager");
  for(const t of choices){const option=el("option",t.name);option.value=t.id;choice.append(option);}
  choice.value=state.theme;
  field(control,"Theme for course and Feature Manager",choice);
  const apply=actionButton("Apply theme",()=>applyAppearance(choice.value),true);
  const show=()=>{renderAppearancePreview(choices.find(t=>t.id===choice.value)||choices[0]);apply.disabled=choice.value===state.theme;};
  choice.onchange=show;
  control.append(el("p","Preview any palette, then apply it to both interfaces. Open course pages follow within a few seconds. Your current theme stays selected until you apply a different one.","explain"));
  control.append(apply);
  show();return choice;
}
function renderAppearancePreview(t){
  const node=$("appearance-preview");node.replaceChildren();
  const preview=el("div",undefined,"appearance-preview");
  preview.dataset.preview=t.id;
  const legend=el("div",undefined,"appearance-swatches");
  for(const [i,name] of ["Background","Surface","Accent","Text","Secondary"].entries()){
    const item=el("div",undefined,"appearance-swatch");
    const swatch=el("span");swatch.setAttribute("aria-hidden","true");
    const label=el("small",t.colors[i]);label.setAttribute("aria-label",name+" "+t.colors[i]);
    append(item,swatch,el("small",name,"swatch-role"),label);legend.append(item);
  }
  append(preview,el("h3",t.name),
    append(el("div",undefined,"appearance-example"),el("strong","Series circuits"),el("p","Equivalent resistance · R_eq = Σ Rₖ"),
      el("span","Continue lesson","sample-action")),legend);
  node.append(preview);
}
async function applyAppearance(choice){
  if(busy||!state||!state.appearance_options.some(t=>t.id===choice))return;
  if(choice===state.theme)return;
  if(!window.confirm("Apply "+themeName(choice)+" to both interfaces?"))return;
  locked(true);
  try{
    const response=await request("/api/change",{feature:"F13",action:"theme",revision:state.revision,theme:choice,confirm:true});
    locked(false);state=response.state;AcademyTheme.apply(state.theme);
    // Theme changes never discard unrelated unsaved manager text/fields.
    const chooser=renderAppearance();renderFeatures();renderActivity();
    if(chooser)chooser.focus();
    if(selected==="F08"||selected==="F13")renderDetail(state.features.find(f=>f.id===selected));
    if(importDraft && importDraft.preview.local_revision!==state.revision)clearPreview();
    if(queueReview){queueReview=null;renderQueue();}
    notify(response.message);
  }catch(e){locked(false);notify(e.message,true);}
}
function metric(label,value) {return append(el("div"),el("span",label),el("strong",value));}
function section(parent,title) {const s=append(el("div",undefined,"divided"),el("h3",title));parent.append(s);return s;}
function field(parent,label,input) {
  const wrap=el("div",undefined,"field"), l=el("label",label);
  input.id="input-"+parent.children.length+"-"+label.replace(/[^a-z]/gi,"").toLowerCase();
  l.htmlFor=input.id;append(wrap,l,input);parent.append(wrap);return input;
}
function check(parent,label,value) {
  const l=el("label",undefined,"check"), input=el("input");input.type="checkbox";input.checked=value;
  append(l,input,el("span",label));parent.append(l);return input;
}
function renderDetail(f) {
  const panel=$("detail");panel.replaceChildren();
  const heading=el("h2",f.title);heading.id="detail-title";
  append(panel,append(el("div",undefined,"detail-title"),append(el("div"),el("div",f.id,"eyebrow"),heading),pill(f.status)));
  append(panel,append(el("div",undefined,"meta-grid"),
    metric("Installed version",f.id==="F10"?(state.updater.available?"Standalone v"+state.updater.version+" (declared)":"Standalone not found"):(f.version||"Not installed")),metric("Activation",f.id==="F10"?"Standalone":f.installed?activationName(f):"Unavailable"),
    metric("Initial estimate",f.estimate),metric("Dependencies",f.dependencies.join(", ")||"None"),
    metric("Development status",f.development_status), metric("Local workflow",f.queued?"QUEUED · "+f.status:f.status)));
  if (f.unmet.length && !f.installed) panel.append(el("p","Complete required dependencies first: "+f.unmet.join(", ")+".","alert"));
  const scope=el("details");scope.open=!f.installed;
  append(scope,el("summary","Agreed scope & acceptance criteria"),el("pre",f.spec,"spec"));panel.append(scope);
  if (f.installed && f.status==="COMPLETE" && f.managed_activation) {
    const s=section(panel,"Activation");
    s.append(el("p",f.id==="F01"?"Disabling F01 prevents managed start/restart. The control panel remains available for reactivation and safe stopping. A running course is not interrupted.":f.id==="F09"?"Switch textbook-style equations on or off. The course updates live; your answers, notes and progress are unchanged. Plain text remains available.":"Activation applies to installed integration code only.","explain"));
    s.append(actionButton(f.id==="F09"?(f.enabled?"Use plain-text equations":"Enable equation typesetting"):(f.enabled?"Deactivate feature":"Activate feature"),()=>change(f.id,"activate",{enabled:!f.enabled},
      (f.enabled?"Deactivate ":"Activate ")+f.id+"?"),!f.enabled));
  }
  if ((f.id==="F08" || f.id==="F13") && f.installed && f.status==="COMPLETE"
      && state.appearance_options?.length===8) {
    const s=section(panel,"Application appearance");
    s.append(el("p","Use the Application appearance panel above to preview and select any of the eight installed themes. Your current theme is "+themeName(state.theme)+".","explain"));
    const link=el("a","Go to appearance selector","button secondary");
    link.href="#appearance-panel";s.append(link);
  } else if (f.id==="F08" && f.installed && f.status==="COMPLETE") {
    const s=section(panel,"Application appearance");
    const choice=el("select");
    for(const [id,label] of [["original","Original"],["purple","Purple"]]){
      const option=el("option",label);option.value=id;choice.append(option);
    }
    choice.value=state.theme;
    field(s,"Theme for course and Feature Manager",choice);
    s.append(el("p","Original is the default. Purple changes colours only. Open course pages follow the selection within a few seconds; no restart or loss of draft answers.","explain"));
    s.append(actionButton("Apply theme",()=>change("F08","theme",{theme:choice.value},"Apply "+(choice.value==="purple"?"Purple":"Original")+" to both interfaces?"),true));
  }
  if (f.id==="F01") {
    const s=section(panel,"Manager settings");
    const port=el("input");port.type="number";port.min=1024;port.max=65535;port.value=f.settings.course_port;
    field(s,"Course port (change while stopped)",port);
    const open=check(s,"Open course in browser after a managed start",f.settings.open_on_start);
    const backup=check(s,"Back up progress before a managed restart",f.settings.backup_on_restart);
    s.append(el("p","Changes take effect on the next relevant operation. No automatic course restart.","explain"));
    s.append(actionButton("Save settings",()=>change(f.id,"settings",{settings:{course_port:Number(port.value),open_on_start:open.checked,backup_on_restart:backup.checked}},"Save these manager settings?"),true));
  }
  if(f.id==="F10" && f.development_status==="COMPLETE"){
    append(section(panel,"Standalone deployment"),el("p","Use the Project Updater panel below. This utility is not installed or activated through the course manifest.","explain"));
    return;
  }
  if(f.queued && !["APPROVED","IN PROGRESS"].includes(f.status)){
    const row=state.queue.items.find(x=>x.feature===f.id), q=section(panel,"Queued approval");
    q.append(el("p","Position "+row.position+" · Approval "+row.approval.id,"small"),
      el("p",row.hold||"Scope and clarification locked. Use Development queue to prepare, reorder or withdraw this item.","explain"),
      el("pre",row.approval.spec,"spec"),
      el("p","Saved clarification: "+(row.approval.planning_note||"(none)"),"report"));
    return;
  }
  if(f.development_status==="COMPLETE" && !f.installed && !["APPROVED","IN PROGRESS"].includes(f.status)){
    append(section(panel,"Installation pending"),el("p","Development is recorded complete. Apply the compatible approved release with the standalone updater. Importing a roadmap does not install code.","explain"));
    return;
  }
  if (f.status==="COMPLETE") {
    const s=section(panel,"Release record");
    s.append(el("p",f.report||"No report recorded.","report"));
    if(f.approval)s.append(el("p","Approval: "+f.approval.source+" · "+f.approval.at,"small"));
    return;
  }
  const s=section(panel,"Planning & approval");
  const active=["APPROVED","IN PROGRESS"].includes(f.status);
  const note=el("textarea");note.value=f.planning_note;note.maxLength=4000;note.disabled=active;
  field(s,"Planning note (included in the handover)",note);
  if (!active) {
    append(s,el("p","Save any scope clarification before approval. Approval does not install or activate anything.","explain"),
      actionButton("Save planning note",()=>change(f.id,"planning",{note:note.value},"Save this planning note?")));
    const row=el("div",undefined,"action-row divided");
    if(f.status!=="AWAITING APPROVAL") row.append(actionButton("Prepare proposal",()=>change(f.id,"propose",{},"Mark "+f.id+" as awaiting approval?")));
    const other=state.features.some(x=>["APPROVED","IN PROGRESS"].includes(x.status));
    row.append(actionButton("Approve "+f.id+" only",()=>{
      if(note.value!==f.planning_note){notify("Save the planning note before approving the exact scope.",true);return;}
      change(f.id,"approve",{scope_hash:f.scope_hash},"Approve "+f.id+" only, for the displayed scope and saved note? This records local approval but does not build anything.");
    },true,Boolean(f.unmet.length||other||state.queue.items.length)));
    if(f.status!=="DEFERRED")row.append(actionButton("Defer",()=>change(f.id,"defer",{},"Defer "+f.id+"?")));
    s.append(row);
    if(other)s.append(el("p","Another feature is approved or in progress. Resolve it first.","alert"));
    else if(state.queue.items.length)s.append(el("p","Use the development queue to add this proposal or prepare the next feature in order.","explain"));
  } else {
    s.append(el("p","Scope is locked under approval "+f.approval.id+". Copy the request into ChatGPT; this tool does not send it.","explain"));
    const handover=el("textarea",undefined,"handover");handover.readOnly=true;handover.hidden=true;handover.setAttribute("aria-label","Approved ChatGPT build request");
    const copy=actionButton("Copy approved build request",async()=>{
      try{
        const r=await request("/api/handover",{feature:f.id});
        handover.value=r.text;handover.hidden=false;handover.focus();handover.select();
        try {await navigator.clipboard.writeText(r.text);notify("Approved request copied. Paste it into ChatGPT.");}
        catch {notify("Request displayed and selected. Press Ctrl+C (or use your browser copy command).");}
      }catch(e){notify(e.message,true);}
    },true);
    append(s,copy,handover);
    const row=el("div",undefined,"action-row divided");
    if(f.status==="APPROVED") {
      row.append(actionButton("Record build start",()=>change(f.id,"start_build",{},"Record that the external build of "+f.id+" has started?")));
      row.append(actionButton("Withdraw approval",()=>change(f.id,"withdraw",{},"Withdraw approval for "+f.id+"?")));
    }
    s.append(row);
    const r=section(panel,"Record external build outcome");
    const outcome=el("select");
    for(const a of ["PARTIAL","BLOCKED","COMPLETE"]){const o=el("option",a);o.value=a;o.disabled=a==="COMPLETE"&&(!f.installed||f.status!=="IN PROGRESS");outcome.append(o);}
    field(r,"Outcome",outcome);
    const report=el("textarea");report.maxLength=4000;field(r,"Tests, resource estimates and limitations",report);
    r.append(el("p","Complete requires a declared installed version and an in-progress build. Record only results you have verified; local reporting does not edit the source register.","explain"),
      actionButton("Save outcome",()=>change(f.id,"report",{status:outcome.value,note:report.value},"Record "+outcome.value+" for "+f.id+"?")));
  }
  if(f.report)append(section(panel,"Previous outcome"),el("p",f.report,"report"));
}

function queueEligible(f){
  return !f.queued && !f.installed && f.development_status!=="COMPLETE" &&
    ["PLANNED","AWAITING APPROVAL","DEFERRED","PARTIAL","BLOCKED"].includes(f.status);
}
function queueChange(action, fields, confirmation){
  return mutate("/api/queue/change",{action,revision:state.revision,...fields},confirmation);
}
function moveOrder(order, index, step){
  const next=[...order]; [next[index],next[index+step]]=[next[index+step],next[index]]; return next;
}
function totalText(totals){
  return Object.values(totals).join(" · ");
}
function renderQueue(){
  $("queue-panel").hidden=!state.queue_available;
  if(!state.queue_available)return;
  const q=state.queue, eligible=state.features.filter(queueEligible);
  queueDraft=queueDraft.filter(fid=>eligible.some(f=>f.id===fid));
  if(queueReview && queueReview.revision!==state.revision) queueReview=null;
  $("queue-count").textContent=q.items.length+" queued";
  $("queue-active").textContent="Active approval: "+(q.active||"None")+". "+(q.active?"Finish or explicitly withdraw it before preparing another.":"Prepare the first eligible item manually.");
  const candidates=$("queue-candidates"); candidates.replaceChildren();
  if(!eligible.length)candidates.append(el("p","No eligible proposals.","small"));
  for(const f of eligible){
    const l=el("label",undefined,"check queue-check"), c=el("input");
    c.type="checkbox"; c.checked=queueDraft.includes(f.id);
    c.onchange=()=>{
      if(busy)return;
      queueDraft=c.checked?[...queueDraft,f.id]:queueDraft.filter(id=>id!==f.id);
      queueReview=null; renderQueueDraft();
    };
    append(l,c,append(el("span"),el("strong",f.id+" · "+f.title),el("span",f.estimate+" · Requires "+(f.dependencies.join(", ")||"none"),"queue-sub")));
    candidates.append(l);
  }
  renderQueueDraft();
  const items=$("queue-items");items.replaceChildren();
  if(!q.items.length)items.append(el("p","No queued approvals yet.","small"));
  const order=q.items.map(x=>x.feature);
  for(const [index,row] of q.items.entries()){
    const details=el("details"), a=row.approval;
    append(details,el("summary","Locked approval & full scope"),
      el("p","Approval: "+a.id+" · Batch: "+a.batch_id+" · Revision "+a.roadmap_revision,"queue-hash"),
      el("p","SHA-256: "+a.scope_hash,"queue-hash"),el("pre",a.spec,"spec"),
      el("p","Saved clarification: "+(a.planning_note||"(none)"),"report"));
    const actions=el("div",undefined,"action-row");
    if(index===0)actions.append(actionButton("Prepare next build",()=>queueChange("prepare",{feature:row.feature,approval_id:a.id},"Make "+row.feature+" the sole active approval? This does not start a build. Copy the individual handover afterwards."),true,!row.can_prepare));
    actions.append(actionButton("Move "+row.feature+" up",()=>queueChange("reorder",{features:moveOrder(order,index,-1)},"Move "+row.feature+" up in the queue?"),false,index===0),
      actionButton("Move "+row.feature+" down",()=>queueChange("reorder",{features:moveOrder(order,index,1)},"Move "+row.feature+" down in the queue?"),false,index===order.length-1),
      actionButton("Withdraw "+row.feature,()=>queueChange("withdraw",{feature:row.feature,approval_id:a.id},"Withdraw only the queued approval for "+row.feature+"? Dependent items may be blocked.")));
    append(items,append(el("div",undefined,"queue-row"),append(el("div",undefined,"queue-heading"),el("strong",row.position+". "+row.feature+" · "+row.title),pill(row.hold?"BLOCKED":"QUEUED")),
      el("p",row.estimate,"small"),row.hold?el("p",row.hold,"alert"):el("p","Approved; awaiting explicit preparation.","small"),details,actions));
  }
  $("queue-totals").textContent=q.items.length?"Queue estimate: "+totalText(q.totals):"";
  const history=$("queue-history");history.replaceChildren();
  if(q.history_count){
    const archived=el("details");
    append(archived,el("summary","Queue history · "+q.history_count+" archived approval"+(q.history_count===1?"":"s")),
      el("p","Latest 10 records; all snapshots are retained in the local registry and backups.","small"));
    for(const entry of q.recent_history){
      const a=entry.item.approval,d=el("details");
      append(d,el("summary",entry.item.feature+" · "+entry.outcome),
        el("p",entry.at+" · Approval "+a.id+" · Batch "+a.batch_id,"queue-hash"),
        el("p","SHA-256: "+a.scope_hash,"queue-hash"),el("pre",a.spec,"spec"),
        el("p","Saved clarification: "+(a.planning_note||"(none)"),"report"));archived.append(d);
    }
    history.append(archived);
  }
  $("copy-queue").disabled=busy||!q.items.length;
  $("queue-handoff").hidden=true;
}
function renderQueueDraft(){
  const draft=$("queue-draft");draft.replaceChildren();
  const review=$("queue-review");review.replaceChildren();review.hidden=true;
  if(!queueDraft.length)return;
  draft.append(el("h3","Review selection order"));
  for(const [i,fid] of queueDraft.entries()){
    const f=state.features.find(x=>x.id===fid);
    append(draft,append(el("div",undefined,"queue-draft-row"),
      el("span",(i+1)+". "+fid+" · "+f.title),
      append(el("div",undefined,"action-row"),
        actionButton("Move "+fid+" earlier",()=>{queueDraft=moveOrder(queueDraft,i,-1);queueReview=null;renderQueueDraft();},false,i===0),
        actionButton("Move "+fid+" later",()=>{queueDraft=moveOrder(queueDraft,i,1);queueReview=null;renderQueueDraft();},false,i===queueDraft.length-1))));
  }
  draft.append(actionButton("Review selected proposals",async()=>{
    if(busy)return;
    const ids=[...queueDraft], revision=state.revision;
    locked(true);
    try{
      const data=await request("/api/queue/preview",{features:ids,revision});
      queueReview=data;locked(false);renderQueueDraft();
    }catch(e){locked(false);queueReview=null;renderQueueDraft();notify(e.message,true);}
  },true));
  if(!queueReview)return;
  review.hidden=false;
  append(review,el("h3","Confirm exact scopes"),el("p","Review each scope, exclusions, dependencies and saved notes. This approves only the selected items in the queue, not simultaneous work.","explain"),
    el("p","Combined estimate: "+totalText(queueReview.totals),"queue-totals"));
  for(const row of queueReview.items){
    const d=el("details");d.open=true;
    append(d,el("summary",row.position+". "+row.feature+" · "+row.title),
      el("p","Estimate: "+row.estimate,"small"),
      el("p","Dependencies: "+(row.dependencies.join(", ")||"none")+(row.waiting_for.length?" · Wait for installation of "+row.waiting_for.join(", "):""),"small"),
      el("p","Scope SHA-256: "+row.scope_hash,"queue-hash"),el("pre",row.spec,"spec"),
      el("p","Saved clarification: "+(row.planning_note||"(none)"),"report"));
    review.append(d);
  }
  review.append(actionButton("Approve "+queueReview.items.length+" selected feature"+(queueReview.items.length===1?"":"s"),()=>{
    const r=queueReview, features=r.items.map(x=>x.feature);
    return mutate("/api/queue/change",{action:"approve",features,digest:r.digest,revision:r.revision},"Approve only "+features.join(", ")+" with these exact scopes and in this order? Nothing will build automatically.");
  },true));
}
$("copy-queue").onclick=async()=>{
  if(!state||busy)return;
  try{
    const result=await request("/api/queue/summary",{revision:state.revision});
    const node=$("queue-handoff");node.value=result.text;node.hidden=false;node.focus();node.select();
    try{await navigator.clipboard.writeText(node.value);notify("Queue summary copied. This is a planning record, not a build request.");}
    catch{notify("Queue summary displayed and selected; use your browser copy command.");}
  }catch(e){notify(e.message,true);}
};

function clearPreview(){
  importDraft=null; $("roadmap-preview").replaceChildren(); $("roadmap-preview").hidden=true;
  $("import-roadmap").disabled=true;
}
function renderUpdater(){
  const u=state.updater;
  $("updater-status").textContent=u.available?"v"+u.version+" · files found":"Updater not found";
  $("updater-status").className=u.available?"pill good":"pill warn";
  $("updater-location").textContent=u.folder;
  $("updater-note").textContent=u.history_note;
  const list=$("updater-history"); list.replaceChildren();
  if(!u.transactions.length) list.append(el("p","No recorded transactions to display.","small"));
  for(const t of u.transactions){
    list.append(append(el("div",undefined,"updater-row"),append(el("div"),
      el("strong",t.update_id+" · "+t.direction),el("div",t.feature_id+" · "+t.date,"small")),pill(t.status)));
  }
}
$("roadmap-file").onchange=clearPreview;
$("preview-roadmap").onclick=async()=>{
  if(busy||!state)return;
  clearPreview();
  const file=$("roadmap-file").files?.[0];
  if(!file){notify("Choose a roadmap JSON file first.",true);return;}
  if(file.size>256*1024){notify("Roadmap exceeds the 256 KiB limit.",true);return;}
  locked(true);
  try{
    const raw=await file.text();
    const preview=await request("/api/roadmap/preview",{document:raw,revision:state.revision});
    const document=JSON.parse(raw);
    importDraft={document:raw,preview};
    const panel=$("roadmap-preview");panel.hidden=false;
    panel.append(el("strong","Revision "+preview.roadmap_revision+" · "+preview.added.length+" added / "+preview.changed.length+" changed"));
    panel.append(el("p",preview.identical?"Already current.":"Review changed entries. Import does not grant approval or install code.","small"));
    if(preview.document_changed) panel.append(el("p","Roadmap introduction or build log also changed.","small"));
    for(const f of preview.details){
      const d=el("details"),item=document.features.find(x=>x.id===f.id);
      append(d,el("summary",f.id+" · "+f.title+" · "+f.status),
        el("p",(f.scope_changed?"New or changed scope":"Metadata-only change")+(f.previous_status?" · Previous: "+f.previous_status:"")+" · "+f.delivery_note,"small"),
        el("pre",item.body,"spec"));panel.append(d);
    }
    locked(false);
  }catch(e){locked(false);clearPreview();notify(e.message,true);}
};
$("import-roadmap").onclick=async()=>{
  if(!importDraft||busy)return;
  const draft=importDraft;
  if(!window.confirm("Import the previewed roadmap revision "+draft.preview.roadmap_revision+"? No approval or installation will be granted."))return;
  locked(true);
  try{
    const r=await request("/api/roadmap/import",{document:draft.document,digest:draft.preview.digest,revision:draft.preview.local_revision,confirm:true});
    clearPreview();locked(false);state=r.state;render();notify(r.message);
  }catch(e){locked(false);notify(e.message,true);}
};
$("copy-updater").onclick=async()=>{
  if(!state||busy)return;
  const node=$("updater-handoff");node.value=state.updater.handoff;node.hidden=false;node.focus();node.select();
  try{await navigator.clipboard.writeText(node.value);notify("Updater instructions copied.");}
  catch{notify("Updater instructions selected; copy them using your browser.");}
};
$("refresh").onclick=()=>refresh(true);
$("start").onclick=()=>operate("start","Start the course as a new manager-owned process?");
$("stop").onclick=()=>operate("stop","Stop only the course process started by this manager?");
$("restart").onclick=()=>operate("restart","Restart only the manager-owned course process? Save any unsaved lesson drafts first.");
$("backup").onclick=()=>operate("backup","Create a local snapshot of progress and settings?");
refresh(true);
setInterval(()=>refresh(false),4000);
