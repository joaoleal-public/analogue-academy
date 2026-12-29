// Test the course live observer without pretending to render a browser.
const assert=require("assert/strict"),fs=require("fs"),path=require("path"),vm=require("vm");
const timers=[],events={},docEvents={};let response="original",calls=[],failure=false;
const draft={value:"Unsaved solution, do not reset."};
const document={documentElement:{dataset:{theme:"original"}},hidden:false,
  addEventListener:(name,fn)=>{docEvents[name]=fn;}};
const context=vm.createContext({document,window:{addEventListener:(name,fn)=>{events[name]=fn;}},
  setInterval:(fn,delay)=>{timers.push({fn,delay});},fetch:async(url,options)=>{
    calls.push({url,options});if(failure)throw Error("temporary offline");
    return {ok:true,json:async()=>({theme:response})};
  }});
vm.runInContext(fs.readFileSync(path.join(__dirname,"..","static","theme.js"),"utf8")+"\nAcademyTheme.watch();",context);
const idle=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  await idle();
  assert.equal(document.documentElement.dataset.theme,"original");
  assert.equal(timers.length,1);assert.equal(timers[0].delay,2000);
  response="purple";await timers[0].fn();
  assert.equal(document.documentElement.dataset.theme,"purple");
  failure=true;await timers[0].fn();
  assert.equal(document.documentElement.dataset.theme,"purple");
  failure=false;response="original";await events.focus();
  assert.equal(document.documentElement.dataset.theme,"original");
  response="purple";await docEvents.visibilitychange();await idle();
  assert.equal(document.documentElement.dataset.theme,"purple");
  const darks=["dark-midnight-amethyst","dark-royal-aubergine","dark-indigo-dusk","dark-plum-noir","dark-smoky-lavender","dark-electric-violet"];
  const eventsSeen=[];context.themeEvents=eventsSeen;vm.runInContext("AcademyTheme.onChange(t=>{themeEvents.push(t);})",context);
  for(const id of darks){response=id;await timers[0].fn();assert.equal(document.documentElement.dataset.theme,id);}
  assert.deepEqual(eventsSeen,darks);
  response="not-a-theme";await timers[0].fn();
  assert.equal(document.documentElement.dataset.theme,"original");
  assert.equal(draft.value,"Unsaved solution, do not reset.");
  assert.ok(calls.every(c=>c.url==="/api/theme"&&c.options.cache==="no-store"));
  console.log("Course theme observer: local polling, focus, visibility, reversible selection and transient disconnect passed (no rendered browser).");
})().catch(err=>{console.error(err);process.exitCode=1;});
