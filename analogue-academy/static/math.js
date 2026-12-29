'use strict';
// No runtime TeX evaluation. Source-bound, allowlisted MathML AST only.
const AcademyMath=(()=>{
  const tags=new Set('math semantics mrow mi mn mo mfrac msqrt mroot msub msup msubsup munder mover munderover mtable mtr mtd mtext mspace mstyle mpadded mphantom menclose annotation'.split(' '));
  const attrs=new Set('display mathvariant stretchy fence form movablelimits columnalign rowalign columnspacing rowspacing linethickness width height depth mathsize scriptlevel displaystyle accent accentunder notation encoding lspace rspace largeop separator'.split(' '));
  const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function node(n,depth=0){
    if(typeof n==='string')return esc(n);
    if(!n||depth>80||!tags.has(n.tag)||!n.attrs||!Array.isArray(n.children))throw Error('Invalid MathML');
    const a=Object.entries(n.attrs).map(([k,v])=>{
      if(!attrs.has(k)||typeof v!=='string')throw Error('Invalid math attribute');
      return ' '+k+'="'+esc(v)+'"';
    }).join('');
    return '<'+n.tag+a+'>'+n.children.map(c=>node(c,depth+1)).join('')+'</'+n.tag+'>';
  }
  function render(value,map){
    const text=String(value??'');
    try{
      const parts=map&&Object.hasOwn(map,text)&&map[text];
      if(!Array.isArray(parts)||parts.map(p=>p.text).join('')!==text)return esc(text);
      return parts.map(p=>{
        if(typeof p.text!=='string')throw Error('Invalid text');
        if(!p.math)return esc(p.text);
        if(p.math.tag!=='math'||typeof p.display!=='boolean')throw Error('Invalid math root');
        return '<span class="math-expression '+(p.display?'math-display':'math-inline')+'"><span class="math-plain">'+esc(p.text)+'</span><span class="math-typeset">'+node(p.math)+'</span></span>';
      }).join('');
    }catch(_){return esc(text);}
  }
  let supported;
  async function supports(){
    if(supported!==undefined)return supported;
    try{
      if(!document.fonts||typeof MathMLElement==='undefined')return supported=false;
      const loaded=await document.fonts.load('1em "AA Math"');
      if(!loaded.length||!document.fonts.check('1em "AA Math"'))return supported=false;
      const probe=document.createElement('span');probe.className='math-probe';
      probe.innerHTML='<math><mfrac><mn>1</mn><mn>2</mn></mfrac></math>';
      document.body.append(probe);
      try{
        const [a,b]=probe.querySelectorAll('mn');
        supported=b.getBoundingClientRect().top>a.getBoundingClientRect().top+1;
      }finally{probe.remove();}
      return supported;
    }catch(_){return supported=false;}
  }
  function afterRender(){
    if(typeof window==='undefined')return;
    requestAnimationFrame(()=>{
      document.querySelectorAll('.math-typeset').forEach(el=>{
        if(el.scrollWidth>el.clientWidth+1&&el.clientWidth>0){
          el.tabIndex=0;
        }else el.removeAttribute('tabindex');
      });
    });
  }
  let pending=false;
  async function refresh(){
    if(pending)return;
    pending=true;
    try{
      const response=await fetch('/api/math',{cache:'no-store'});
      const data=response.ok?await response.json():{};
      document.documentElement.dataset.math=data.enabled===true&&await supports()?'on':'off';
    }catch(_){document.documentElement.dataset.math='off';}
    finally{pending=false;afterRender();}
  }
  function watch(){
    refresh();setInterval(refresh,2000);
    window.addEventListener('focus',refresh);
    window.addEventListener('resize',afterRender);
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
    document.addEventListener('toggle',afterRender,true);
  }
  return {render,watch,afterRender};
})();
if(typeof module!=='undefined')module.exports=AcademyMath;
