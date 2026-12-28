/* The Monthly page: sign-in, the frame, the address, and what its views share. Each view has a file of
   its own: app-create.js, app-history.js, app-setup.js and app-settings.js (one property's settings).
   engine.js reads the setup files, and shared.js has what the report page uses too. */

ICONS.redo="M4 4v5h5M20 20v-5h-5M5.6 15a7 7 0 0012.4 2M18.4 9A7 7 0 006 7";
/* A click on something with data-do runs the action of that name. */
const ACTIONS={theme:switchTheme,hush:()=>say("")};
/* name -> {title, open(query): draws the view and loads what it shows, seen(): the tab is in front again} */
const VIEWS={};
const app={properties:[],view:null,property:null,signedOut:false};
const nameOf=code=>app.properties.find(p=>p.code===code)?.name||code;

/* ---------- pieces ---------- */
/* Draws only what changed: a refresh every few seconds must not move the focus, scroll a table back or restart the progress bar.
   While a list is open, the focus is on one of its options. */
function redraw(el,markup){
  const text=asHtml(markup); if(el.drawn===text)return;
  const at=document.activeElement, focused=el.contains(at)&&(at.closest("select")||at).id, scrolled=$$(".scroll",el).map(s=>s.scrollLeft);
  el.drawn=text; el.innerHTML=text;
  $$(".scroll",el).forEach((s,i)=>{ s.scrollLeft=scrolled[i]||0; });
  if(focused)document.getElementById(focused)?.focus({preventScroll:true});
}
/* For screen readers. The same words are said once. */
function announce(text){ if($("#live").textContent!==text)$("#live").textContent=text; }
/* options: [value, text]. label: read out where no visible label stands next to it. The button only lets a long name end in dots. */
const select=(id,options,value,label)=>h`<span class="sel"><select id="${id}" ${label?h`aria-label="${label}"`:""}><button><selectedcontent></selectedcontent></button>${options.map(([v,t])=>h`<option value="${v}" ${String(v)===String(value)?h`selected`:""}>${t}</option>`)}</select>${icon("open")}</span>`;
const regionChip=region=>h`<span class="chip r-${region.split(".")[0]}">${region}</span>`;
const propertyCells=code=>{ const p=app.properties.find(x=>x.code===code); return h`<th scope="row" class="key">${p.name}</th><td class="l">${regionChip(p.region)}</td>`; };
const tryAgain=(message,action)=>h`<div class="empty" role="alert"><p>${sentence(message)}</p><button type="button" class="btn" id="try-again" data-do="${action}">Try again</button></div>`;
const loading=()=>h`<p class="empty">Loading</p>`;

/* ---------- days and times, in New York ---------- */
const inNewYork=(date,format)=>date.toLocaleString("en-US",{timeZone:"America/New_York",...format});
const thisYear=()=>inNewYork(new Date(),{year:"numeric"});
/* "Dec 24, 2026", or "Dec 24" for a day of this year. */
function dayOf(time,short){ const at=new Date(time); if(isNaN(at))return "";
  return inNewYork(at,{month:"short",day:"numeric",...(short&&inNewYork(at,{year:"numeric"})===thisYear()?{}:{year:"numeric"})}); }
const timeOf=time=>dayOf(time)&&`${dayOf(time,true)}, ${inNewYork(new Date(time),{hour:"numeric",minute:"2-digit"})}`;
/* The month reports are usually made for. */
function lastMonth(){ const year=+thisYear(), month=+inNewYork(new Date(),{month:"numeric"}); return month===1?ym(year-1,12):ym(year,month-1); }

/* ---------- opening and downloading a report ---------- */
const draftAddress=run=>`/api/monthly_report?run=${encodeURIComponent(run)}`;
const finalAddress=(code,month,version)=>`/api/monthly_report?final=${encodeURI(`${code}/${month}/${version}`)}`;
/* key: tells the buttons of a table apart. */
const openButton=(address,what,key)=>h`<a class="btn sm" id="open-${key}" data-do="open" href="${address}" aria-label="Open ${what}">Open</a>`;
const reportButtons=(address,what,key)=>h`<span class="acts tight"><button type="button" class="btn sm sq" id="get-${key}" data-do="download" data-address="${address}" data-name="${what}" aria-label="Download ${what}" title="Download">${icon("down")}</button>${openButton(address,what,key)}</span>`;
Object.assign(ACTIONS,{
  /* The link does the rest. An error comes back as a page of its own, with the way back here. */
  open(el,e){ if(!(e.ctrlKey||e.metaKey||e.shiftKey))el.textContent="Opening"; },
  async download(el){
    const {address,name}=el.dataset; el.disabled=true; say("Preparing the download.");
    try{ await download(`${address}&file=zip&download=1`,`${name}.zip`); say(""); }catch(e){ say(sentence(e.message),true); }
    el.disabled=false; if(document.activeElement===document.body)el.focus();
  },
});

/* ---------- the address: #create, #history?region=&property=&month=&year=, #setup, #setup/<code> ---------- */
function route(){
  const [,name,code,query]=location.hash.match(/^#([a-z]+)(?:\/([^?]*))?(?:\?(.*))?$/)||[], property=name==="setup"&&app.properties.find(p=>p.code===code);
  app.property=property||null; app.view=property?"settings":name!=="settings"&&VIEWS[name]?name:"create";
  const {title,open}=VIEWS[app.view], heading=property?property.name:title;
  document.title=heading===title?title:`${heading}, ${title}`; $("#title").textContent=heading;
  $("#meta").hidden=!property; $("#meta").textContent=property?title:""; $("#back").hidden=!property;
  for(const b of $$(".nav button"))b.dataset.to===(property?"setup":app.view)?b.setAttribute("aria-current","page"):b.removeAttribute("aria-current");
  say(""); scrollTo(0,0); open(query||"");
}
ACTIONS.go=el=>{ const to="#"+el.dataset.to; if(location.hash===to)route(); else location.hash=to; };
addEventListener("hashchange",()=>{ if(!$("#app").hidden){ route(); if(document.activeElement===document.body)$("#title").focus(); } });

/* ---------- events ---------- */
document.addEventListener("click",e=>{ const el=e.target.closest("[data-do]"); if(el&&ACTIONS[el.dataset.do])ACTIONS[el.dataset.do](el,e); });
const seen=()=>{ if(app.view)VIEWS[app.view].seen?.(); };
document.addEventListener("visibilitychange",()=>{ if(!document.hidden)seen(); });
/* The browser can bring this page back as it was left. */
addEventListener("pageshow",e=>{ if(!e.persisted)return; if(app.signedOut){ location.reload(); return; } for(const a of $$("[data-do=open]"))a.textContent="Open"; seen(); });

/* ---------- start ---------- */
async function start(){
  $("#trouble")?.remove();
  try{
    if(!(await (await request("/api/monthly_session")).json()).signedIn)await signIn(true);
    // the names, and which row and column of the setup files belong to each property
    app.properties=(await (await request("/monthly/properties.json")).json()).map(p=>({...p,eqName:p.eq_name,capexColumn:p.capex_column}));
  }catch(e){
    const box=document.createElement("div"); box.id="trouble"; box.className="wrap"; put(box,h`<section class="card">${tryAgain(e.message,"start")}</section>`); document.body.append(box); return;
  }
  $("#app").hidden=false; route();
}
ACTIONS.start=start;
document.addEventListener("DOMContentLoaded",start);
