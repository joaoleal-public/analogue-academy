/* Accurate, local ideal circuit visualisations. All UI input values carry labelled units. */
const CircuitLab = (() => {
const conf={
ohm:{name:'Ohm’s law',params:[['v','Source voltage','V',1,24,1,9],['r','Resistance','kΩ',.5,10,.5,3]]},
series:{name:'Series network',params:[['v','Source voltage','V',1,24,1,12],['r1','R₁','kΩ',.5,10,.5,1],['r2','R₂','kΩ',.5,10,.5,2],['r3','R₃','kΩ',.5,10,.5,3]]},
parallel:{name:'Parallel network',params:[['v','Source voltage','V',1,24,1,12],['r1','R₁','kΩ',.5,10,.5,4],['r2','R₂','kΩ',.5,12,.5,12]]},
divider:{name:'Loaded voltage divider',params:[['v','Source voltage','V',1,24,1,12],['r1','Upper R₁','kΩ',.5,10,.5,2],['r2','Lower R₂','kΩ',.5,10,.5,4],['rl','Load R_L','kΩ',.5,20,.5,4]]},
rc:{name:'RC low-pass',params:[['r','Resistance','kΩ',.5,10,.5,1],['c','Capacitance','nF',10,1000,10,100],['f','Input frequency','Hz',50,10000,50,1000]]},
opamp:{name:'Inverting amplifier',params:[['v','Input voltage','V',-1,1,.1,.4],['ri','Input R_in','kΩ',1,10,1,2],['rf','Feedback R_f','kΩ',1,20,1,10]]}
};
const fmt=v=>Math.abs(v)>=1000?v.toFixed(0):v.toFixed(2).replace(/\.00$/,'');
function calc(type,z){
let v=z.v,r,i,o;switch(type){
case 'ohm':return [['Current',v/z.r,'mA'],['Power',v*v/z.r,'mW']];
case 'series':r=z.r1+z.r2+z.r3;i=v/r;return [['R_eq',r,'kΩ'],['Current',i,'mA'],['V₁',i*z.r1,'V'],['V₂',i*z.r2,'V'],['V₃',i*z.r3,'V'],['Power',v*i,'mW']];
case 'parallel':r=z.r1*z.r2/(z.r1+z.r2);return [['R_eq',r,'kΩ'],['I₁',v/z.r1,'mA'],['I₂',v/z.r2,'mA'],['Total current',v/r,'mA'],['Branch voltage',v,'V'],['Power',v*v/r,'mW']];
case 'divider':r=z.r2*z.rl/(z.r2+z.rl);o=v*r/(z.r1+r);return [['Lower equivalent',r,'kΩ'],['Loaded output',o,'V'],['Unloaded output',v*z.r2/(z.r1+z.r2),'V'],['Source current',v/(z.r1+r),'mA'],['Load current',o/z.rl,'mA']];
case 'rc':{let fc=1/(2*Math.PI*z.r*1000*z.c*1e-9),ratio=z.f/fc,g=1/Math.sqrt(1+ratio*ratio);return [['Cutoff',fc,'Hz'],['Gain',20*Math.log10(g),'dB'],['Phase',-Math.atan(ratio)*180/Math.PI,'°']];}
case 'opamp':return [['Gain',-z.rf/z.ri,'V/V'],['Ideal output',-v*z.rf/z.ri,'V'],['Input current',v/z.ri,'mA']];
}}
const drawn=new WeakMap();
function draw(canvas,type,z={}){
drawn.set(canvas,{type,z:{...z}});
const css=typeof getComputedStyle==='function'?getComputedStyle(canvas):null;
const stroke=css?.getPropertyValue('--f13-circuit-stroke').trim()||'#356657';
const labelColor=css?.getPropertyValue('--f13-circuit-text').trim()||'#28584b';
const ctx=canvas.getContext('2d');canvas.width=650;canvas.height=285;ctx.clearRect(0,0,650,285);ctx.strokeStyle=stroke;ctx.fillStyle=stroke;ctx.lineWidth=2.7;ctx.lineJoin='round';ctx.lineCap='round';
const line=(...p)=>{ctx.beginPath();for(let j=0;j<p.length;j+=2)j===0?ctx.moveTo(p[j],p[j+1]):ctx.lineTo(p[j],p[j+1]);ctx.stroke()};
const text=(txt,x,y,size=15,align='center',color=labelColor)=>{ctx.font=size+'px system-ui';ctx.textAlign=align;ctx.fillStyle=color;ctx.fillText(txt,x,y);ctx.fillStyle=stroke};
const dot=(x,y)=>{ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill()};
const res=(x1,y1,x2,y2,label,val)=>{let horiz=y1===y2;let x=(x1+x2)/2,y=(y1+y2)/2;let l=62; if(horiz){line(x1,y,x-l/2,y);ctx.strokeRect(x-l/2,y-10,l,20);line(x+l/2,y,x2,y);text(label,x,y-18,15);if(val!==undefined)text(fmt(val)+' kΩ',x,y+32,14)}else{line(x,y1,x,y-l/2);ctx.strokeRect(x-10,y-l/2,20,l);line(x,y+l/2,x,y2);text(label,x+22,y-5,15,'left');if(val!==undefined)text(fmt(val)+' kΩ',x+22,y+15,14,'left')}};
const source=(x,top,bottom,val)=>{let y=(top+bottom)/2;line(x,top,x,y-23);ctx.beginPath();ctx.arc(x,y,23,0,Math.PI*2);ctx.stroke();text('+',x,y-6,17);text('−',x,y+13,17);line(x,y+23,x,bottom);text(val,x-33,y+4,15,'right')};
const ground=(x,y)=>{line(x,y,x,y+12);line(x-13,y+12,x+13,y+12);line(x-8,y+18,x+8,y+18);line(x-3,y+24,x+3,y+24)};
if(type==='series'||type==='ohm'){let rs=type==='series'?[z.r1,z.r2,z.r3]:[z.r];const x=120,y=70,b=220,end=550;source(x,y,b,fmt(z.v)+' V');let nodes=rs.map((_,i)=>x+(end-x)*i/rs.length);rs.forEach((v,i)=>res(nodes[i],y,x+(end-x)*(i+1)/rs.length,y,'R'+(i+1),v));line(end,y,end,b,x,b);ground(x,b);line(270,127,345,127,334,120);line(345,127,334,134);text('I',307,153,16);text('Single current path',335,260,14)}
else if(type==='parallel'){source(105,50,225,fmt(z.v)+' V');line(105,50,510,50);line(105,225,510,225);res(305,50,305,225,'R₁',z.r1);res(510,50,510,225,'R₂',z.r2);dot(305,50);dot(305,225);ground(105,225)}
else if(type==='divider'){source(105,40,230,fmt(z.v)+' V');line(105,40,325,40);res(325,40,325,135,'R₁',z.r1);res(325,135,325,230,'R₂',z.r2);line(325,135,515,135);res(515,135,515,230,'R_L',z.rl);line(105,230,515,230);dot(325,135);dot(325,230);text('V_out',470,117,15);ground(105,230)}
else if(type==='rc'){let x=96,b=220;source(x,65,b,'AC');res(x,65,390,65,'R',z.r);line(390,65,390,132);line(370,132,410,132);line(370,143,410,143);line(390,143,390,b,x,b);line(390,65,530,65);dot(390,65);text('V_out',530,51);text('C = '+fmt(z.c)+' nF',462,142);ground(x,b)}
else if(type==='opamp'){line(320,82,320,188,425,135,320,82);text('−',332,112,19);text('+',332,177,19);res(95,105,320,105,'R_in',z.ri);text('V_in',85,94,15);line(320,165,280,165,280,205);ground(280,205);line(250,105,250,42);res(250,42,480,42,'R_f',z.rf);line(480,42,480,135,425,135);line(480,135,565,135);dot(250,105);dot(480,135);text('V_out',568,120,15)}
}
function mount(parent,type){
let cfg=conf[type];parent.innerHTML='<div class="lab-panel"><div class="schematic"><canvas aria-label="Circuit schematic" role="img"></canvas></div><div class="controls">'+cfg.params.map(([id,label,unit,min,max,step,value])=>'<div class="control"><label for="lab-'+id+'">'+label+' <b data-val="'+id+'"></b></label><input id="lab-'+id+'" data-param="'+id+'" type="range" min="'+min+'" max="'+max+'" step="'+step+'" value="'+value+'"></div>').join('')+'</div></div><div class="metrics"></div><p class="caption">Ideal analytical model; not a full SPICE simulator. Resistance controls use kΩ.</p>';
const update=()=>{let z={};cfg.params.forEach(([id,label,unit])=>{z[id]=+parent.querySelector('[data-param="'+id+'"]').value;parent.querySelector('[data-val="'+id+'"]').textContent=fmt(z[id])+' '+unit});draw(parent.querySelector('canvas'),type,z);parent.querySelector('.metrics').innerHTML=calc(type,z).map(([label,val,unit])=>'<div class="metric"><span>'+label+'</span><b>'+fmt(val)+' '+unit+'</b></div>').join('')};parent.addEventListener('input',update);update();}
if(typeof AcademyTheme!=="undefined") AcademyTheme.onChange(()=>{
  document.querySelectorAll("canvas").forEach(canvas=>{
    const saved=drawn.get(canvas);if(saved)draw(canvas,saved.type,saved.z);
  });
});
return {conf,calc,draw,mount};
})();
