// Simulated canvas context: verify a theme-only redraw uses the same geometry,
// circuit text and user parameters, not a reset or whole-page rerender.
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const dir=path.join(__dirname,"../static");
const data={theme:"original"},ops=[];
let counter=0;
const ctx={
  strokeStyle:"",fillStyle:"",
  clearRect(){ops.length=0;counter++;},
  beginPath(){},moveTo(...a){ops.push(["move",...a]);},lineTo(...a){ops.push(["line",...a]);},
  stroke(){ops.push(["stroke",this.strokeStyle]);},strokeRect(...a){ops.push(["rect",...a,this.strokeStyle]);},
  arc(...a){ops.push(["arc",...a]);},fill(){ops.push(["fill",this.fillStyle]);},
  fillText(...a){ops.push(["text",...a,this.fillStyle]);},
};
const canvas={getContext:()=>ctx};
const doc={documentElement:{dataset:data},querySelector:()=>null,querySelectorAll:s=>s==="canvas"?[canvas]:[]};
const context=vm.createContext({document:doc,getComputedStyle:()=>({
 getPropertyValue:key=>data.theme.startsWith("dark-")?(key==="--f13-circuit-stroke"?"#AD8AF1":"#F5EFFC"):""
})});
vm.runInContext(fs.readFileSync(path.join(dir,"theme.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(dir,"circuits.js"),"utf8"),context);
const geom=rows=>rows.map(row=>["stroke","fill","rect","text"].includes(row[0])?row.slice(0,-1):row);
for(const type of ["ohm","series","parallel","divider","rc","opamp"]){
 vm.runInContext('AcademyTheme.apply("original")',context);
 context.type=type;
 vm.runInContext('CircuitLab.draw(document.querySelectorAll("canvas")[0],type,Object.fromEntries(CircuitLab.conf[type].params.map(([id,,,min,max])=>[id,max])))',context);
 const baseline=JSON.parse(JSON.stringify(ops)),n=counter;
 assert.ok(baseline.some(r=>r[0]==="stroke"&&r.at(-1)==="#356657"));
 vm.runInContext('AcademyTheme.apply("dark-midnight-amethyst")',context);
 assert.equal(counter,n+1);
 assert.deepEqual(geom(ops),geom(baseline));
 assert.ok(ops.some(r=>r[0]==="stroke"&&r.at(-1)==="#AD8AF1"));
 assert.ok(ops.some(r=>r[0]==="text"&&r.at(-1)==="#F5EFFC"));
 vm.runInContext('AcademyTheme.apply("original")',context);
 assert.deepEqual(ops,baseline);
}
console.log("Six canvas models: live appearance redraw preserves geometry, units, polarity signs and user parameters (simulated canvas).");
