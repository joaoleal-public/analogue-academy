const fs=require('fs'),vm=require('vm'),assert=require('assert');
const code=fs.readFileSync('static/circuits.js','utf8')+'\nCircuitLab';const lab=vm.runInNewContext(code);
function near(actual,expected){assert(Math.abs(actual-expected)<1e-6,`${actual} != ${expected}`)}
const s=lab.calc('series',{v:12,r1:1,r2:2,r3:3});near(s[0][1],6);near(s[1][1],2);near(s[2][1]+s[3][1]+s[4][1],12);
const p=lab.calc('parallel',{v:12,r1:4,r2:12});near(p[0][1],3);near(p[1][1]+p[2][1],p[3][1]);
const d=lab.calc('divider',{v:12,r1:2,r2:4,rl:4});near(d[1][1],6);near(d[2][1],8);
near(lab.calc('ohm',{v:9,r:3})[0][1],3);
near(lab.calc('opamp',{v:.4,ri:2,rf:10})[1][1],-2);
const fc=1/(2*Math.PI*1000*100e-9);const rc=lab.calc('rc',{r:1,c:100,f:fc});near(rc[1][1],-3.01029995664);near(rc[2][1],-45);
console.log('All six circuit-model calculation checks passed.');
