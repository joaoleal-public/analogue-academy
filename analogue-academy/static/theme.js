/* F08 local appearance only. No external storage, no route/form rerender. */
"use strict";
const AcademyTheme=(()=>{
  const themes = new Set(["original","purple","dark-midnight-amethyst","dark-royal-aubergine","dark-indigo-dusk","dark-plum-noir","dark-smoky-lavender","dark-electric-violet"]);
  const listeners = new Set();
  function onChange(listener){listeners.add(listener);return ()=>listeners.delete(listener);}
  function apply(value){
    const theme=themes.has(value)?value:"original";
    if(document.documentElement && document.documentElement.dataset.theme!==theme){
      document.documentElement.dataset.theme=theme;
      const meta=typeof document.querySelector==="function"?document.querySelector('meta[name="color-scheme"]'):null;
      if(meta)meta.content=theme.startsWith("dark-")?"dark":"light";
      for(const listener of listeners){try{listener(theme);}catch(_){/* Other appearance consumers continue. */}}
    }
  }
  function watch(){
    let pending=false;
    const sync=async()=>{
      if(pending)return;
      pending=true;
      try{
        const response=await fetch("/api/theme",{cache:"no-store"});
        if(response.ok){const data=await response.json();apply(data.theme);}
      }catch(_){/* Keep last valid appearance during a transient local disconnect. */}
      finally{pending=false;}
    };
    sync();
    setInterval(sync,2000);
    window.addEventListener("focus",sync);
    document.addEventListener("visibilitychange",()=>{if(!document.hidden)sync();});
  }
  return {apply,watch,onChange};
})();
