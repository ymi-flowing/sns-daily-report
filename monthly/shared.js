/* What the report and the Monthly page both use: light or dark, HTML, number formats, requests with
   sign-in, downloads and outside libraries. build_report.py puts it into the report before report.js;
   monthly.html loads it as it is. */

/* ---------- light or dark, set before anything is drawn ---------- */
const THEME_KEY="monthly-theme";
const setTheme=dark=>document.documentElement.classList.toggle("dark",dark);
try{ setTheme(localStorage.getItem(THEME_KEY)==="dark"); }catch(_){ /* storage is blocked: stay light */ }
function switchTheme(){ const dark=!document.documentElement.classList.contains("dark"); setTheme(dark); try{ localStorage.setItem(THEME_KEY,dark?"dark":"light"); }catch(_){ /* not remembered */ } }

/* ---------- HTML: h`...` escapes every value that is not itself h`...` ---------- */
class Markup{ constructor(text){ this.text=text; } toString(){ return this.text; } }
const ESCAPED={"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"};
function asHtml(v){
  if(v==null||v===false)return "";
  if(v instanceof Markup)return v.text;
  return Array.isArray(v)?v.map(asHtml).join(""):String(v).replace(/[&<>"']/g,c=>ESCAPED[c]);
}
const h=(parts,...values)=>new Markup(parts.reduce((out,part,i)=>out+asHtml(values[i-1])+part));
const put=(el,markup)=>{ el.innerHTML=asHtml(markup); return el; };
const $=(selector,root=document)=>root.querySelector(selector);
const $$=(selector,root=document)=>[...root.querySelectorAll(selector)];

const ICONS={
  sum:"M4 5h16v5H4zM4 14h7v5H4zM15 14h5v5h-5z", t12:"M4 5h16v14H4zM4 10h16M9 5v14", bva:"M12 4v16M5 8h14M5 8l-2 6h5L5 8zM19 8l-3 6h5l-2-6zM8 20h8",
  cash:"M3 7h18v10H3zM12 14a2 2 0 100-4 2 2 0 000 4zM6 10v.01M18 14v.01", chart:"M3 3v18h18M7 14l4-4 4 4 5-6",
  alert:"M12 9v2m0 4h.01M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z",
  down:"M4 16v2a2 2 0 002 2h12a2 2 0 002-2v-2M7 11l5 5 5-5M12 4v12", check:"M5 13l4 4L19 7", moon:"M20.354 15.354A9 9 0 018.646 3.646 9 9 0 1020.354 15.354z",
  right:"M9 6l6 6-6 6", open:"M6 9l6 6 6-6", back:"M15 18l-6-6 6-6", find:"M21 21l-5-5m2-6a8 8 0 11-16 0 8 8 0 0116 0z",
  full:"M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5", close:"M6 6l12 12M18 6L6 18", plus:"M12 5v14M5 12h14", minus:"M5 12h14",
  lock:"M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z",
  pen:"M4 20h4L19 9a2.8 2.8 0 00-4-4L4 16zM13.5 6.5l4 4",
  file:"M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h6l6 6v10a2 2 0 01-2 2z"};
const icon=name=>h`<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[name]}"/></svg>`;

/* ---------- formatting ---------- */
const WHOLE=new Intl.NumberFormat("en-US",{maximumFractionDigits:0}), CENTS=new Intl.NumberFormat("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
const missing=v=>v==null||!isFinite(v);
const MINUS="-\u00a0";   // "- $100", never broken over two lines
const amount=(v,text)=>(v<0&&/[1-9]/.test(text)?MINUS:"")+"$"+text;
/* In tables: a short dash for zero. The exact value goes along, for the sum of marked cells. */
function money(v,cents){ if(missing(v))return "—"; return h`<data value="${v}">${Math.abs(v)<0.005?"–":amount(v,(cents?CENTS:WHOLE).format(Math.abs(v)))}</data>`; }
function usd(v,cents){ return missing(v)?"—":amount(v,(cents?CENTS:WHOLE).format(Math.abs(v))); }
const signedUsd=v=>v<0?usd(v):"+\u00a0"+usd(v);
function pct(v,digits=1){ if(missing(v))return "—"; const s=(Math.abs(v)*100).toFixed(digits); return (v<0&&/[1-9]/.test(s)?"-":"")+s+"%"; }
/* For charts: $237K, $1.2M */
function kilo(v){ const a=Math.abs(v), s=a>=1e6?(a/1e6).toFixed(a>=1e7?0:1)+"M":a>=1e3?(a/1e3).toFixed(0)+"K":String(Math.round(a)); return amount(v,s); }
const onlyMonth=m=>FULL_MON[+m.slice(5)-1].replace(/^./,c=>c.toUpperCase());   // "2026-09" -> "September"
const longMonth=m=>`${onlyMonth(m)} ${m.slice(0,4)}`;
const shortMonth=m=>`${MON[+m.slice(5)-1]} ${m.slice(2,4)}`;
const plural=(n,word)=>`${n} ${word}${n===1?"":"s"}`;

const sentence=text=>/[.!?…]\s*$/.test(text)?text:text+".";
const versionName=v=>"v"+String(v).replace(/^v/i,"");

/* ---------- pieces of a page ---------- */
const section=(title,sub,body,tools)=>h`<section class="card clip"><div class="head"><h2 class="grow">${title}${sub?h` <span>${sub}</span>`:""}</h2>${tools}</div>${body}</section>`;
const scroller=(label,table)=>h`<div class="scroll" tabindex="0" role="region" aria-label="${label}">${table}</div>`;
const col=(text,cls="")=>h`<th scope="col" class="${cls}">${text}</th>`;
const cell=(text,cls="")=>h`<td class="${cls}">${text}</td>`;
/* A list to choose from. options: [value, text]. label: read out where no visible label stands next to it. The button only lets a long name end in dots. */
const select=(id,options,value,label)=>h`<span class="sel"><select id="${id}" ${label?h`aria-label="${label}"`:""}><button><selectedcontent></selectedcontent></button>${options.map(([v,t])=>h`<option value="${v}" ${String(v)===String(value)?h`selected`:""}>${t}</option>`)}</select>${icon("open")}</span>`;
/* A table that scrolls sideways cannot keep its own headings at the top of the page. While they are out of sight,
   a copy of them stands below the navigation, as wide as the table and scrolled along with it. */
const UNDER_NAV=10;
function freezeHeads(){
  const nav=$(".nav"), top=nav?nav.offsetHeight+8+UNDER_NAV:0;
  for(const box of $$(".scroll")){
    const head=$("thead",box), old=box.previousElementSibling?.matches(".frozen")?box.previousElementSibling:null; if(!head||box.closest("dialog"))continue;
    const table=box.firstElementChild, at=table.getBoundingClientRect();
    if(!at.height||at.top>=top||at.bottom<top+head.offsetHeight+30){ old?.remove(); continue; }
    const widths=[...head.rows[head.rows.length-1].cells].map(c=>c.getBoundingClientRect().width), key=widths.join(); let copy=old;
    if(!copy||copy.key!==key){
      copy=document.createElement("div"); copy.className="frozen"; copy.key=key; copy.setAttribute("aria-hidden","true"); copy.style.top=top+"px"; copy.style.setProperty("--above",top+"px");
      const inner=document.createElement("div"), twin=table.cloneNode(false), columns=document.createElement("colgroup"); twin.removeAttribute("id"); twin.style.cssText=`table-layout:fixed;width:${at.width}px`;
      for(const w of widths){ const c=document.createElement("col"); c.style.width=w+"px"; columns.append(c); }
      twin.append(columns,head.cloneNode(true)); for(const b of $$("button",twin))b.tabIndex=-1;
      inner.append(twin); copy.append(inner); old?.remove(); box.before(copy);
    }
    copy.firstElementChild.scrollLeft=box.scrollLeft;
  }
}
addEventListener("scroll",freezeHeads,{passive:true,capture:true}); addEventListener("resize",freezeHeads);
/* The short label of a button that is only a picture, from data-hint: below it, or above it at the bottom of the screen.
   Shows after a moment under the mouse, and at once with the keyboard. */
let hintOver=null, hintLater=0, tabbed=false;   // tabbed: the focus moves because of the Tab key, not because something was closed
function showHint(el){
  if(!el.isConnected)return; let box=$("#hint"); if(!box){ box=document.createElement("div"); box.id="hint"; box.popover="manual"; box.setAttribute("aria-hidden","true"); document.body.append(box); }
  hideHint(); box.textContent=el.dataset.hint; box.showPopover();
  const at=el.getBoundingClientRect(), wide=box.offsetWidth, tall=box.offsetHeight;
  box.style.left=Math.max(8,Math.min(at.left+(at.width-wide)/2,innerWidth-wide-8))+"px"; box.style.top=(at.bottom+8+tall+8<=innerHeight?at.bottom+8:at.top-tall-8)+"px";
}
function hideHint(){ clearTimeout(hintLater); const box=$("#hint"); if(box&&box.matches(":popover-open"))box.hidePopover(); }
document.addEventListener("pointerover",e=>{
  const el=e.pointerType==="touch"?null:e.target.closest("[data-hint]"); if(el===hintOver)return;
  hideHint(); hintOver=el; if(el)hintLater=setTimeout(showHint,350,el);
});
document.documentElement.addEventListener("pointerleave",()=>{ hintOver=null; hideHint(); });
document.addEventListener("keydown",e=>{ tabbed=e.key==="Tab"; },true);
document.addEventListener("focusin",e=>{ const el=e.target.closest("[data-hint]"); if(el&&tabbed)showHint(el); });
for(const kind of ["pointerdown","keydown","focusout","scroll"])document.addEventListener(kind,hideHint,{passive:true,capture:true});
/* The message box of the page; its Close button runs the action "hush". */
function say(text,bad){ const box=$("#message"); box.hidden=!text; box.classList.toggle("bad",!!bad); put(box,h`${bad?icon("alert"):""}<div class="grow">${text}</div><button type="button" class="link" data-do="hush">Close</button>`); }

/* ---------- requests ---------- */
/* A problem the person can read. status and body are what the server answered, if it did. */
function problem(message,status,body){ return Object.assign(new Error(message),{status,body:body||{}}); }
async function ask(path,body,seconds){
  const options={credentials:"same-origin",signal:AbortSignal.timeout(seconds*1000)};
  if(body)Object.assign(options,{method:"POST",headers:{"Content-Type":"application/json","X-Monthly":"1"},body:JSON.stringify(body)});
  try{ return await fetch(path,options); }catch(_){ throw problem("Could not reach the server. Check your connection and try again."); }
}
async function refusal(answer){
  const body=await answer.json().catch(()=>null);
  return problem(body&&body.error||`Something went wrong (${answer.status}). Try again.`,answer.status,body);
}
/* POST with a body, GET without. When the sign-in has expired, asks for the password and repeats the request once. */
async function request(path,body,seconds=30){
  let answer=await ask(path,body,seconds);
  if(answer.status===401){ await signIn(); answer=await ask(path,body,seconds); }
  if(!answer.ok)throw await refusal(answer);
  return answer;
}

/* ---------- sign in ---------- */
let signingIn=null;   // requests that wait at the same time share one box
function signIn(first){ return signingIn??=askPassword(first).finally(()=>{ signingIn=null; }); }
/* first: nothing is on the page yet, so there is nothing to go back to and the box cannot be closed. */
function askPassword(first=false){
  return new Promise((done,refuse)=>{
    const box=document.createElement("dialog"); box.id="gate"; box.className="gate"; box.setAttribute("aria-labelledby","gate-title");
    put(box,h`<form class="card"><div class="hd"><span class="lock">${icon("lock")}</span><div><h2 id="gate-title">SNS Monthly Reports</h2><p>${first?"Password required to view":"Your sign-in has expired. Nothing you typed is lost."}</p></div></div>
      ${first?"":h`<label class="lab" for="gate-password">Password</label>`}<input class="inp" type="password" id="gate-password" ${first?h`placeholder="Password" aria-label="Password"`:""} autocomplete="current-password" required>
      <p class="error" id="gate-error" role="alert"></p><button class="btn pri">Unlock</button>${first?"":h`<button type="button" class="link" id="gate-close">Not now</button>`}</form>`);
    document.body.append(box); first?box.show():box.showModal(); $("#gate-password").focus();
    let signedIn=false; $("#gate-close")?.addEventListener("click",()=>box.close());
    box.addEventListener("close",()=>{ box.remove(); signedIn?done():refuse(problem("You are not signed in.",401)); });
    $("form",box).addEventListener("submit",async e=>{
      e.preventDefault(); const field=$("#gate-password"), button=$(".btn",box), error=$("#gate-error"); button.disabled=true; error.textContent="";
      try{ const answer=await ask("/api/monthly_session",{password:field.value},30); if(!answer.ok)throw await refusal(answer); signedIn=true; box.close(); }
      catch(e2){ error.textContent=e2.message; button.disabled=false; field.select(); }
    });
  });
}

/* ---------- outside libraries and files ---------- */
const CDN="https://cdnjs.cloudflare.com/ajax/libs/";
const LIBRARIES={
  xlsx:{ready:()=>window.XLSX,src:"xlsx/0.18.5/xlsx.full.min.js",hash:"r22gChDnGvBylk90+2e/ycr3RVrDi8DIOkIGNhJlKfuyQM4tIRAI062MaV8sfjQKYVGjOBaZBOA87z+IhZE9DA=="},
  html2canvas:{ready:()=>window.html2canvas,src:"html2canvas/1.4.1/html2canvas.min.js",hash:"BNaRQnYJYiPSqHHDb58B0yaPfCu+Wgds8Gp/gU33kqBtgNS4tSPHuGibyoeqMV/TJlSKda6FXzoEyYGjTe+vXA=="},
  jspdf:{ready:()=>window.jspdf&&window.jspdf.jsPDF,src:"jspdf/2.5.1/jspdf.umd.min.js",hash:"qZvrmS2ekKPF2mSznTQsxqPgnpkI4DNTlrdUmTzrDgektczlKNRRhy5X5AAOnx5S09ydFYWWNSfcEqDTTHgtNA=="}};
/* Loads a library the first time it is needed. The hash makes the browser refuse a changed file. */
async function library(name){
  const {ready,src,hash}=LIBRARIES[name]; if(ready())return ready();
  await new Promise((done,refuse)=>{ const s=document.createElement("script"); s.src=CDN+src; s.integrity="sha512-"+hash; s.crossOrigin="anonymous"; s.onload=done;
    s.onerror=()=>{ s.remove(); refuse(new Error("This needs an internet connection. Connect and try again.")); }; document.head.append(s); });
  return ready();
}
/* Saves the browser's way. Inside Claude, where that is not possible, through Claude's own download prompt. */
async function saveFile(name,blob){
  if(window!==window.top&&window.claude&&window.claude.use){ const downloads=await window.claude.use("downloads"); if(downloads){ await downloads.save({filename:name,data:await blob.arrayBuffer()}); return; } }
  const a=document.createElement("a"); a.href=URL.createObjectURL(blob); a.download=name; document.body.append(a); a.click(); a.remove(); setTimeout(()=>URL.revokeObjectURL(a.href),10000);
}
/* Asks the app for a file and saves it under the name it comes with. Nothing is saved when the answer is an error. */
async function download(address,otherwise){
  const answer=await request(address,null,120), named=answer.headers.get("Content-Disposition")||"";
  const encoded=named.match(/filename\*=UTF-8''([^;]+)/i), plain=named.match(/filename="?([^";]+)"?/i);
  await saveFile(encoded?decodeURIComponent(encoded[1]):plain?plain[1]:otherwise,await answer.blob());
}
/* A workbook is {file, sheets:[{name, hidden, rows, cell(address)}]}, from an uploaded file or from what build_report.py put in the page. */
function wbFromSheetJS(XLSX,file,wb){
  const about=(wb.Workbook&&wb.Workbook.Sheets)||[];
  const rowsOf=ws=>{ if(!ws||!ws["!ref"])return []; const range=XLSX.utils.decode_range(ws["!ref"]); range.s={c:0,r:0}; return XLSX.utils.sheet_to_json(ws,{header:1,raw:true,defval:null,range}); };
  return {file,sheets:wb.SheetNames.map(name=>{ const ws=wb.Sheets[name], info=about.find(x=>x.name===name); return {name,hidden:!!(info&&info.Hidden),rows:rowsOf(ws),cell:a=>ws[a]?ws[a].v:undefined}; })};
}

/* ---------- the rows of the settings forms: where a value is kept, and its name ---------- */
const FORM_ROWS={
  projections:[["ops","ni","Budget, net income"],["ops","ni_capex","Budget, after CapEx"],["ops","ni_capex_principal","Budget, after CapEx and principal"],["inv","ni","Investor, net income"],["inv","ni_capex","Investor, after CapEx"],["inv","ni_capex_principal","Investor, after CapEx and principal"]],
  leasing:[["prospects","Prospects"],["applicants","Applicants"],["signed","Leases signed"],["renewals","Renewals"],["ntv","Notices to vacate"],["budgetOcc","Budget occupancy %"]]};
