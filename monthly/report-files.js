/* The stand-alone page: files dropped on the page, several properties and months, and settings, all kept in this browser.
   Nothing here runs when the report carries the app's state. */

/* ---------- what the browser keeps ---------- */
const SETTINGS_KEY="roicap-report-settings-v1", BUDGET_KEY="roicap-capex-budget-v1", PROPS_KEY="roicap-property-book-v1", LAST_KEY="roicap-last-set";
function stored(key){ try{ return localStorage.getItem(key); }catch(_){ return null; } }
function store(key,text){ try{ localStorage.setItem(key,text); }catch(_){ /* full or blocked: it lasts until the page closes */ } }
const storedJson=key=>{ try{ return JSON.parse(stored(key)); }catch(_){ return null; } };
/* Reports by property and month, in the browser's database. */
const reportStore={
  open(){ return this.db??=new Promise((done,refuse)=>{ const r=indexedDB.open("roicap-reports",1); r.onupgradeneeded=()=>r.result.createObjectStore("sets"); r.onsuccess=()=>done(r.result); r.onerror=()=>refuse(r.error); }); },
  async run(mode,work){ try{ const db=await this.open(); return await new Promise((done,refuse)=>{ const t=db.transaction("sets",mode); work(t.objectStore("sets")); t.oncomplete=()=>done(); t.onerror=()=>refuse(t.error); }); }catch(_){ /* blocked: the page works without it */ } },
  put(key,set){ return this.run("readwrite",s=>{ s.put(set,key); }); },
  remove(key){ return this.run("readwrite",s=>{ s.delete(key); }); },
  async all(){ const out={}; await this.run("readonly",s=>{ s.openCursor().onsuccess=e=>{ const at=e.target.result; if(at){ out[at.key]=at.value; at.continue(); } }; }); return out; }
};
const files={sets:{},current:null,example:false,message:"",bad:false,news:"",removing:false,waiting:{}};   // waiting: setup data read before its property is known
let allSettings={}, capexBook=null, propBook=null;
const saveSettings=()=>store(SETTINGS_KEY,JSON.stringify(allSettings));
const splitKey=key=>{ const i=key.lastIndexOf("|"); return [key.slice(0,i),key.slice(i+1)]; };
const propertyName=()=>["t12","bv","dq","cfs","gl"].map(k=>data[k]&&data[k].data.property).find(Boolean)||null;
const capexFileNames=()=>capexBook?capexBook.names:{};

/* ---------- settings per property ---------- */
/* Which column of the CapEx budget file belongs to which property. */
const CAPEX_ALIASES={"49TH":["49th"],ORT:["ortega"],TV:["vista"],MOC:["morgan"],MUSO:["mustang"],SJ:["san jose","sanjose"],AP:["arbor"],ROP:["riverside"],EAST:["eastpointe","east pointe"],MP:[]};
function guessCapexColumn(name){ const n=name.toLowerCase(); return Object.keys(capexBook.columns).find(c=>(CAPEX_ALIASES[c.toUpperCase()]||[c.toLowerCase()]).some(a=>n.includes(a)))||null; }
function applyCapexBook(name,S){ const column=S.capexCol||guessCapexColumn(name); if(!column||!capexBook.columns[column])return false; useCapexColumn(S,capexBook,column); return true; }
function settingsFor(name){
  const S=allSettings[name]??=copyOf(BLANK_SETTINGS); if(name===EXAMPLE)return S;
  if(capexBook&&S.capexBookStamp!==capexBook.stamp&&!S.capexColNone&&applyCapexBook(name,S))saveSettings();
  if(propBook&&S.propBookStamp!==propBook.stamp){ S.propBookStamp=propBook.stamp; const row=propBook.props.find(p=>namesMatch(p.name,name)); if(row)useEqRow(S,row); saveSettings(); }
  return S;
}

/* ---------- reading files ---------- */
/* A workbook is {file, sheets:[{name, hidden, rows, cell(address)}]}, from an uploaded file or from what build_report.py put in the page. */
function wbFromSheetJS(XLSX,file,wb){
  const about=(wb.Workbook&&wb.Workbook.Sheets)||[];
  const rowsOf=ws=>{ if(!ws||!ws["!ref"])return []; const range=XLSX.utils.decode_range(ws["!ref"]); range.s={c:0,r:0}; return XLSX.utils.sheet_to_json(ws,{header:1,raw:true,defval:null,range}); };
  return {file,sheets:wb.SheetNames.map(name=>{ const ws=wb.Sheets[name], info=about.find(x=>x.name===name); return {name,hidden:!!(info&&info.Hidden),rows:rowsOf(ws),cell:a=>ws[a]?ws[a].v:undefined}; })};
}
async function handleFiles(list){
  const workbooks=[], problems=[]; let XLSX;
  try{ XLSX=await library("xlsx"); }catch(e){ tell(e.message,true); return; }
  for(const f of list)try{ workbooks.push(wbFromSheetJS(XLSX,f.name,XLSX.read(await f.arrayBuffer(),{type:"array",cellDates:true}))); }catch(_){ problems.push(`${f.name} could not be read.`); }
  await processWorkbooks(workbooks,problems);
}
/* Setup data on a sheet goes to the property of the same upload, so it waits until that is known. */
function readSetup(kind,sheet,file){
  const rows=sheet.rows, w=files.waiting, found=[];
  if(kind==="propbook"){ const props=parsePropertyBook(rows); if(props){ propBook={props,file,stamp:Date.now()}; store(PROPS_KEY,JSON.stringify(propBook)); found.push("equity, units and pref"); } }
  if(kind==="capexbudget"){ const book=parseCapexBudget(rows); if(book&&Object.keys(book.columns).length){ capexBook={...book,file,stamp:Date.now()}; store(BUDGET_KEY,JSON.stringify(capexBook)); found.push("CapEx budgets"); } }
  if(kind==="coc"){ w.projections=parseCOC(rows); found.push("projections"); }
  if(kind==="leasing"){ w.leasing=parseLeasing(rows); found.push("leasing figures"); }
  if(kind==="conversion"){ w.conversion=parseConversion(rows); found.push("applicants"); }
  if(/renew/i.test(sheet.name)){ const targets=parseRenewTargets(rows); if(targets.prior!=null||targets.budget!=null){ w.renewals=targets; found.push("renewal targets"); } }
  if(/Twelve Month Profit/i.test(rows.slice(0,6).flat().map(str).join(" "))){ const equity=sheet.cell("F163"), units=sheet.cell("U2"); if(typeof equity==="number"&&typeof units==="number")w.facts={equity,units}; }
  return found;
}
async function processWorkbooks(workbooks,problems=[]){
  const found=[], reports=[];
  for(const wb of workbooks){
    const best={}; let known=false;   // one report of each kind per file: a visible tab beats a hidden copy
    for(const sheet of wb.sheets)try{
      const report=readSheet(wb,sheet), setup=readSetup(detect(sheet.rows),sheet,wb.file); known=known||!!report||setup.length>0; found.push(...setup);
      if(report&&(!best[report.kind]||report.size>best[report.kind].size))best[report.kind]=report;
    }catch(_){ problems.push(`${wb.file}, tab ${sheet.name}: this looked like a report but could not be read.`); known=true; }
    reports.push(...Object.values(best)); if(!known)problems.push(`${wb.file}: no ResMan report found in it.`);
  }
  const touched=await sortIntoSets(reports,problems), show=touched.find(k=>files.sets[k].t12)||touched[0];
  if(show)useSet(show);
  applyWaiting();
  found.unshift(...new Set(reports.map(r=>KINDS[r.kind].name)));
  const missing=show?needed().required.map(n=>n.label):[], [name,month]=show?splitKey(show):[];
  tell([found.length&&`Loaded: ${[...new Set(found)].join(", ")}.`,touched.length>1&&`${touched.length} months of reports.`,...problems,missing.length&&`Still missing for ${name}, ${longMonth(month)}: ${missing.join(", ")}.`].filter(Boolean).join(" "),!found.length);
}
/* Groups the reports by property and month. Returns the sets that changed. */
async function sortIntoSets(reports,problems){
  const names=()=>[...new Set(Object.keys(files.sets).map(k=>splitKey(k)[0]))], known=n=>names().find(x=>namesMatch(x,n))||n;
  const order=["t12","bv","cfs","gl","dq","capex"], [shownName,shownMonth]=files.current?splitKey(files.current):[null,null], months={}, best={}, touched=[];
  reports.sort((a,b)=>order.indexOf(a.kind)-order.indexOf(b.kind));
  const named=reports.find(r=>r.data.property), usual=named?known(named.data.property):shownName, nameOf=r=>known(r.data.property||usual);
  for(const r of reports)if(!["dq","capex"].includes(r.kind))months[nameOf(r)]??=reportMonth(r.kind,r.data);
  for(const r of reports){
    const name=nameOf(r); if(!name){ problems.push(`${r.file}: add it together with a ResMan report, so the page knows its property.`); continue; }
    // The Delinquency is a snapshot of a later day, and belongs to the month of the other reports.
    const own=r.kind==="capex"?null:reportMonth(r.kind,r.data), month=["dq","capex"].includes(r.kind)?months[name]||own||(name===shownName?shownMonth:null):own||months[name];
    if(!month){ problems.push(`${r.file}: its month is not clear.`); continue; }
    const key=`${name}|${month}`, slot=`${key}#${r.kind}`; if(best[slot]>=r.size)continue; best[slot]=r.size;
    (files.sets[key]??={})[r.kind]={data:r.data,file:r.file,sheet:r.sheet}; if(!touched.includes(key))touched.push(key);
    if(r.kind==="cfs"){ const S=settingsFor(name), spent={}; r.data.lines.filter(isInvesting).forEach(l=>{ spent[l.code]=-l.month; }); (S.cfHistory??={})[month]=spent;
      S.capexNames={...S.capexNames,...Object.fromEntries(r.data.lines.filter(l=>/^1750/.test(l.code||"")).map(l=>[l.code,l.name]))}; saveSettings(); }
  }
  for(const key of touched)await reportStore.put(key,files.sets[key]);
  return touched;
}
function applyWaiting(){
  const name=propertyName(); if(!name)return;
  const S=settingsFor(name), w=files.waiting, news=[], L=S.leasing??={months:{},prior:null,budget:null}; files.waiting={};
  const month=data.t12?data.t12.data.months.at(-1):null, year=month?+month.slice(0,4):new Date().getFullYear();
  if(w.projections){ for(const which of ["ops","inv"])if(w.projections[which])S.projections[which]={...S.projections[which],...w.projections[which]}; news.push("projections"); }
  if(w.leasing){ for(const [m,v] of Object.entries(w.leasing.months))L.months[m]={...L.months[m],...v}; if(w.leasing.equity&&!S.equity&&!w.facts){ S.equity=w.leasing.equity; news.push("equity"); } news.push("leasing figures"); }
  if(w.conversion){ for(const [n,v] of Object.entries(w.conversion)){ const m=ym(+n>(month?+month.slice(5):12)?year-1:year,+n), at=L.months[m]={...L.months[m],applicants:v.applicants}; at.prospects??=v.prospects; at.signed??=v.signed; } news.push("applicants"); }
  if(w.renewals){ L.prior=w.renewals.prior??L.prior; L.budget=w.renewals.budget??L.budget; news.push("renewal targets"); }
  if(w.facts&&!S.propBookName){ Object.assign(S,w.facts); news.push("equity and units"); }   // the EQ file always wins
  if(data.capex&&!files.example&&!S.capexCol&&Object.keys(data.capex.data.budget).length){ S.capexBudget={...data.capex.data.budget}; S.capexNames=Object.fromEntries(Object.entries(data.capex.data.accounts).map(([k,v])=>[k,v.name])); news.push("CapEx budgets"); }
  saveSettings(); files.news=news.length?`Settings updated from your workbook: ${news.join(", ")}.`:"";
}
/* Another property or month on screen. A note panel that is still open belongs to the one before; its text stays on that one's shelf. */
function useSet(key){ closeSide(false); Object.assign(files,{current:key,example:false,news:"",removing:false}); for(const kind in data)data[kind]=files.sets[key][kind]||null; store(LAST_KEY,key); }
function showSet(key){ useSet(key); render(); }
function tell(message,bad=false){ Object.assign(files,{message,bad}); render(); }

/* ---------- property and month ---------- */
function switcher(){
  const keys=Object.keys(files.sets); if(!keys.length)return "";
  const [name,month]=files.example||!files.current?[null,null]:splitKey(files.current), names=[...new Set(keys.map(k=>splitKey(k)[0]))].sort((a,b)=>a.localeCompare(b));
  const months=keys.filter(k=>splitKey(k)[0]===name).map(k=>splitKey(k)[1]).sort().reverse();
  const pick=(id,label,options,value)=>h`<span class="sel"><select id="${id}" aria-label="${label}">${options.map(([v,t])=>h`<option value="${v}" ${v===value?h`selected`:""}>${t}</option>`)}</select>${icon("open")}</span>`;
  return h`${names.length>1||!name?pick("pick-property","Property",[...(name?[]:[["","Choose a property"]]),...names.map(n=>[n,n])],name||""):""}${months.length>1?pick("pick-month","Month",months.map(m=>[m,longMonth(m)]),month):""}`;
}
document.addEventListener("change",e=>{
  if(e.target.id==="pick-property"&&e.target.value)showSet(Object.keys(files.sets).filter(k=>splitKey(k)[0]===e.target.value).sort().at(-1));
  if(e.target.id==="pick-month")showSet(`${splitKey(files.current)[0]}|${e.target.value}`);
  if(e.target.id==="file-input"&&e.target.files.length)handleFiles([...e.target.files]);
});

/* ---------- Files tab ---------- */
/* What is still needed for the property and month on screen. */
function needed(){
  const name=propertyName(), S=settingsFor(name), month=data.t12?data.t12.data.months.at(-1):null, leasing=(S.leasing&&S.leasing.months)||{};
  const use={t12:"the T12, Summary and Charts tabs and the returns",bv:"Budget vs. Actual and the returns against budget",cfs:"Cash Flow and CapEx in the returns",dq:"the Delinquency tab"};
  const required=["t12","bv","cfs","dq"].filter(k=>!data[k]&&!(k==="cfs"&&data.capex)).map(k=>({label:KINDS[k].where,use:use[k]})), setup=[], optional=[];
  if(!propBook)setup.push({label:"EQ Unit file",use:"equity, units and pref of every property"});
  else if(!S.propBookName&&!S.equity)setup.push({label:`${name} is not in the EQ Unit file`,use:"return on equity. Add it to the file, or enter equity and units below"});
  if(!capexBook)setup.push({label:"CapEx budget file",use:"CapEx against budget"});
  else if(!S.capexCol&&!Object.keys(S.capexBudget||{}).length)setup.push({label:"CapEx budget column",use:"CapEx against budget. Choose it below"});
  if(!data.gl)optional.push({label:KINDS.gl.where,use:"notes and ledger lines"});
  if(month&&!(leasing[month]&&leasing[month].prospects!=null))optional.push({label:"Monthly leasing workbook",use:"prospects, conversion and renewals"});
  return {required,setup,optional};
}
function viewFiles(all){
  const loaded=["t12","bv","cfs","dq","gl","capex"].filter(k=>data[k]);
  return h`<section class="card clip"><div class="head"><h2 class="grow">Your files</h2><button type="button" class="btn sm" data-do="example">Show the example</button>
      ${files.current&&!files.example?h`<button type="button" class="btn sm" id="remove-month" data-do="remove-month">${files.removing?"Click again to remove":"Remove this month"}</button>`:""}</div>
    <div class="body"><label class="drop" id="drop"><input type="file" id="file-input" multiple accept=".xlsx,.xls,.xlsm,.csv"><strong>Drop files here or click to choose</strong>
      <span>Excel or CSV files from ResMan, the EQ Unit file, the CapEx budget file or a T12 workbook. They stay in this browser.</span></label>
      <p id="files-message" role="status" class="${files.bad?"error":""}">${files.message}</p>${files.news?h`<p>${files.news}</p>`:""}
      ${loaded.length&&!files.example?h`<ul class="needs">${loaded.map(k=>h`<li><b>${KINDS[k].name}</b> <span class="mut">${data[k].file}${data[k].sheet?`, tab ${data[k].sheet}`:""}</span></li>`)}</ul>`:""}</div></section>
    ${all&&!files.example&&files.current?checklist(all):""}${all?settingsForm(all):""}`;
}
function checklist({name,period}){
  const {required,setup,optional}=needed(), list=(title,items)=>items.length?h`<div><h3 class="lab">${title}</h3><ul class="needs">${items.map(i=>h`<li><b>${i.label}</b> <span class="mut">for ${i.use}</span></li>`)}</ul></div>`:"";
  return h`<section class="card clip"><div class="head"><h2>${required.length?`${required.length} of 4 reports missing`:"All 4 reports loaded"} <span>${name}, ${longMonth(period)}</span></h2></div>
    ${required.length+setup.length+optional.length?h`<div class="body fields" style="align-items:start">${list("Missing reports",required)}${list("One-time files",setup)}${list("Optional",optional)}</div>`:""}</section>`;
}
const FORM_ROWS={
  projections:[["ops","ni","Budget, net income"],["ops","ni_capex","Budget, after CapEx"],["ops","ni_capex_principal","Budget, after CapEx and principal"],["inv","ni","Investor, net income"],["inv","ni_capex","Investor, after CapEx"],["inv","ni_capex_principal","Investor, after CapEx and principal"]],
  leasing:[["prospects","Prospects"],["applicants","Applicants"],["signed","Leases signed"],["renewals","Renewals"],["ntv","Notices to vacate"],["budgetOcc","Budget occupancy %"]]};
function settingsForm({S,name,period,capexNames}){
  const year=period.slice(0,4), months=Array.from({length:12},(_,i)=>ym(year,i+1)), L=S.leasing||{}, round=v=>v==null?"":Math.round(v*10000)/10000, percent=v=>v==null?"":round(v*100);
  const field=(id,label,value,type="number")=>h`<div><label class="lab" for="${id}">${label}</label><input class="inp" id="${id}" type="${type}" ${type==="number"?h`step="any"`:""} value="${value}"></div>`;
  const choose=(id,label,options,value)=>h`<div><label class="lab" for="${id}">${label}</label><span class="sel"><select id="${id}">${options.map(([v,t])=>h`<option value="${v}" ${v===(value||"")?h`selected`:""}>${t}</option>`)}</select>${icon("open")}</span></div>`;
  const grid=(title,heads,rows)=>scroller(title,h`<table class="inputs"><thead><tr><td></td>${heads.map(m=>col(m))}</tr></thead><tbody>${rows}</tbody></table>`);
  const input=(label,about,value)=>h`<td><input class="inp" type="number" step="any" aria-label="${label}" ${about} value="${value}"></td>`;
  const codes=[...new Set([...Object.keys(S.capexBudget||{}),...Object.keys(data.capex?data.capex.data.accounts:{}),...(data.cfs?data.cfs.data.lines.filter(l=>/^1750/.test(l.code||"")).map(l=>l.code):[])])].sort(), pref=prefFor(S,period), projects=Object.entries(S.capexProjects||{});
  return h`${section("Settings",name,h`<div class="body fields">${field("s-equity","Equity ($)",S.equity||"")}${field("s-units","Units",S.units||"")}${field("s-prefRate","Pref rates, such as 0.05 or 0.06 & 0.065",prefRates(S).join(" & "),"text")}
      ${field("s-prefAmount","Pref amount ($)",S.prefAmount||"")}${choose("s-prefBasis","Pref interest",[["30/360","Same every month (÷ 12)"],["actual/360","By days in the month (÷ 360)"]],S.prefBasis==="actual/360"?S.prefBasis:"30/360")}
      ${field("s-principal",`Other principal paid in ${longMonth(period)} ($)`,S.principal[period]||"")}<label class="check"><input type="checkbox" id="s-combine" ${S.combineRent?h`checked`:""}> Show Rent inside Gross Potential Rent</label></div>
      <p class="foot">${S.propBookName&&propBook?`Equity, units and pref come from ${propBook.file}, row ${S.propBookName}. `:""}Pref for ${longMonth(period)}: ${pref?usd(pref,true):"none"}. Saved in this browser only.</p>`)}
    ${section("Projections",year,grid("Projections",months.map(m=>MON[+m.slice(5)-1]),FORM_ROWS.projections.map(([w,f,label])=>h`<tr><th scope="row">${label}</th>${months.map(m=>input(`${label}, ${longMonth(m)}`,h`data-projection="${w},${f},${m}"`,round(((S.projections[w]||{})[m]||{})[f])))}</tr>`)))}
    ${data.t12?section("Leasing","for the charts",h`${grid("Leasing",data.t12.data.months.map(shortMonth),FORM_ROWS.leasing.map(([f,label])=>h`<tr><th scope="row">${label}</th>${data.t12.data.months.map(m=>{ const v=((L.months||{})[m]||{})[f]; return input(`${label}, ${longMonth(m)}`,h`data-leasing="${f},${m}"`,f==="budgetOcc"?percent(v):v??""); })}</tr>`))}
      <div class="body fields">${field("s-renPrior","Renewal rate last year (%)",percent(L.prior))}${field("s-renBudget","Renewal rate budget (%)",percent(L.budget))}</div>`):""}
    ${section("Yearly CapEx budget",capexBook?`from ${capexBook.file}`:"",h`${capexBook?h`<div class="body fields">${choose("s-capexCol","Column of this property",[["","None"],...Object.keys(capexBook.columns).map(c=>[c,c])],S.capexCol)}</div>`:""}
      ${codes.length?grid("Yearly CapEx budget",["Yearly budget"],codes.map(c=>h`<tr><th scope="row">${accountName({code:c,name:capexNames[c]||""})}</th>${input(`Yearly budget, ${c}`,h`data-budget="${c}"`,S.capexBudget[c]??"")}</tr>`)):h`<p class="foot">Add the CapEx budget file or a Cash Flow Statement to list the accounts.</p>`}
      ${projects.length?h`<p class="foot">Projects: ${projects.map(([k,v])=>`${k} ${usd(v)}`).join(", ")}</p>`:""}`)}
    <div class="acts"><button type="button" class="btn pri" id="s-save" data-do="save-settings">Save settings</button><button type="button" class="btn" data-do="reset-settings">Reset to defaults</button><span class="status" id="s-status" role="status"></span></div>`;
}
function readForm(){
  const {S,name,period}=ctx, number=id=>+$(id).value||0, percent=id=>$(id).value===""?null:+$(id).value/100, L=S.leasing??={months:{},prior:null,budget:null};
  Object.assign(S,{equity:number("#s-equity"),units:number("#s-units"),prefRates:parseRates($("#s-prefRate").value),prefAmount:number("#s-prefAmount"),prefBasis:$("#s-prefBasis").value,combineRent:$("#s-combine").checked});
  S.prefRate=sum(S.prefRates); S.principal[period]=number("#s-principal"); L.months??={};
  for(const i of $$("[data-projection]")){ const [w,f,m]=i.dataset.projection.split(","); if(i.value!==""||(S.projections[w]||{})[m])((S.projections[w]??={})[m]??={ni:0,ni_capex:0,ni_capex_principal:0})[f]=+i.value||0; }
  for(const i of $$("[data-budget]"))if(i.value!==""||S.capexBudget[i.dataset.budget]!=null)S.capexBudget[i.dataset.budget]=+i.value||0;
  for(const i of $$("[data-leasing]")){ const [f,m]=i.dataset.leasing.split(","), at=L.months[m]??={}; if(i.value==="")delete at[f]; else at[f]=f==="budgetOcc"?+i.value/100:+i.value; }
  if($("#s-renPrior")){ L.prior=percent("#s-renPrior"); L.budget=percent("#s-renBudget"); }
  const column=$("#s-capexCol"); if(column&&column.value!==(S.capexCol||"")){ S.capexCol=column.value||null; S.capexColNone=!column.value; if(column.value)applyCapexBook(name,S); else Object.assign(S,{capexBudget:{},capexProjects:{}}); }
}
function settingsSaved(text){ saveSettings(); files.news=""; render(); $("#s-status").textContent=text; $("#s-save").focus(); }
function filesDrawn(){
  const drop=$("#drop"), over=on=>e=>{ e.preventDefault(); drop.classList.toggle("over",on); };
  for(const type of ["dragenter","dragover"])drop.addEventListener(type,over(true));
  for(const type of ["dragleave","drop"])drop.addEventListener(type,over(false));
  drop.addEventListener("drop",e=>{ if(e.dataTransfer.files.length)handleFiles([...e.dataTransfer.files]); });
}
Object.assign(ACTIONS,{
  example(){ closeSide(false); showExample(); render(); },
  "save-settings"(){ readForm(); settingsSaved("Saved. Every tab uses these numbers now."); },
  "reset-settings"(){ delete allSettings[ctx.name]; settingsSaved("Back to the defaults."); },
  "remove-month"(){
    if(!files.removing){ files.removing=true; $("#remove-month").textContent="Click again to remove"; setTimeout(()=>{ files.removing=false; const b=$("#remove-month"); if(b)b.textContent="Remove this month"; },4000); return; }
    files.removing=false; $("#remove-month").textContent="Remove this month";
    askFirst("Remove this month?","Remove",()=>removeMonth(files.current),files.current);
  },
});
async function removeMonth(gone){
  const [name,month]=splitKey(gone); delete files.sets[gone]; await reportStore.remove(gone); closeSide(false); typed.delete(gone);
  const left=Object.keys(files.sets).sort((a,b)=>splitKey(b)[1].localeCompare(splitKey(a)[1])), next=left.find(k=>splitKey(k)[0]===name)||left[0];
  if(next)showSet(next); else { files.current=null; files.removing=false; for(const kind in data)data[kind]=null; }
  tell(`Removed ${name}, ${longMonth(month)} from this browser.`);
}

/* ---------- start ---------- */
async function startStandAlone(embedded,wanted){
  allSettings=storedJson(SETTINGS_KEY)||{};
  const tab=[wanted,stored("roicap-tab")].find(t=>tabList().some(([key])=>key===t)); if(tab)page.tab=tab;
  if(embedded){   // the report shows exactly the files it was built from
    await processWorkbooks(embedded.workbooks.map(wbFromEmbedded)); if(embedded.generated)tell(`${files.message} Built ${embedded.generated}.`,files.bad); return;
  }
  capexBook=storedJson(BUDGET_KEY); propBook=storedJson(PROPS_KEY); files.sets=await reportStore.all();
  const keys=Object.keys(files.sets).sort((a,b)=>splitKey(b)[1].localeCompare(splitKey(a)[1])), last=stored(LAST_KEY);
  if(keys.length)useSet(keys.includes(last)?last:keys[0]); else showExample();
  render();
}

/* ---------- a made-up property, to show the page without any files ---------- */
const EXAMPLE="Sample Gardens (example)";
function showExample(){
  let seed=7; const chance=()=>{ seed=(seed*9301+49297)%233280; return seed/233280; };
  const now=new Date(), first=now.getFullYear()*12+now.getMonth()-12, months=Array.from({length:12},(_,i)=>ym(Math.floor((first+i)/12),(first+i)%12+1)), thisYear=months.map((m,i)=>m.slice(0,4)===months[11].slice(0,4)?i:-1).filter(i=>i>=0);
  const lines=[], usual={}, amounts={}, add=(key,name,isTotal,values,budget)=>{ amounts[key]=values; usual[key]=budget; lines.push({code:/^\d/.test(key)?key:null,key,name,isTotal,values}); };
  const total=(key,name,plus,minus=[])=>add(key,name,true,months.map((_,i)=>sum(plus.map(k=>amounts[k][i]))-sum(minus.map(k=>amounts[k][i]))),sum(plus.map(k=>usual[k]))-sum(minus.map(k=>usual[k])));
  const part=(key,name,accounts)=>{ for(const [code,label,base] of accounts)add(code,label,false,months.map(()=>Math.round(base*(.93+chance()*.14))),base); total(key,`Total ${name}`,accounts.map(a=>a[0])); };
  part("4100-9999","Rental Income",[["4100-0010","Gross Potential Rent",300000],["4100-0020","Loss/Gain to Lease",-3000]]);
  part("4200-9999","Vacancy, Losses & Concessions",[["4200-0010","Vacancy Loss",-24000],["4200-0040","Bad Debt / Credit Loss",-4500]]);
  part("5600-9999","Other Income",[["5600-0030","Late Charge Fees",8000],["5600-0170","Utility Reimb. - Water/Sewer",18000]]);
  total("TOTAL INCOME","TOTAL INCOME",["4100-9999","4200-9999","5600-9999"]);
  part("6100-9999","Administrative Expenses",[["6100-0030","Data Processing & Software",1500],["6100-0140","Eviction Expense",1500]]);
  part("6250-9999","Payroll & Related",[["6250-0010","Payroll - Management",32000],["6250-0050","Payroll Taxes",2600]]);
  part("6500-9999","Maintenance & Repairs",[["6500-0020","HVAC Supplies/Repairs",1200],["6500-0180","Interior Paint",4500]]);
  part("6800-9999","Taxes & Insurance",[["6800-0010","Property Insurance",20000],["6800-0020","Real Estate Taxes",36000]]);
  total("TOTAL EXPENSE","TOTAL EXPENSE",["6100-9999","6250-9999","6500-9999","6800-9999"]); total("NET OPERATING INCOME","NET OPERATING INCOME",["TOTAL INCOME"],["TOTAL EXPENSE"]);
  part("7100-9999","Debt Services",[["7100-0010","Debt Service/Interest",118000]]);
  total("TOTAL NON-OPERATING EXPENSE","TOTAL NON-OPERATING EXPENSE",["7100-9999"]); total("NET INCOME","NET INCOME",["NET OPERATING INCOME"],["TOTAL NON-OPERATING EXPENSE"]);
  const against=(actual,budget)=>({actual,budget,variance:actual-budget,var_pct:varPct(actual-budget,budget)}), last=months[11], basis=longMonth(last);
  const capex=[["1750-0030","Appliances",1700,12900],["1750-0175","Interior Painting",2500,21200],["1750-0200","HVAC Replacement",3900,27600]], spent=k=>-sum(capex.map(c=>c[k])), ni=amounts["NET INCOME"], niYear=sum(thisYear.map(i=>ni[i]));
  const cash=(kind,part,label,month,ytd,code)=>({kind,section:part,label:code?`${code} ${label}`:label,code:code||null,name:label,key:code||"cf:"+label.toUpperCase(),month,ytd}), O="OPERATING ACTIVITIES", I="INVESTING ACTIVITIES", F="FINANCING ACTIVITIES", change=ni[11]+spent(2)-20000;
  const residents=[["Current",450,1],["Current",1225,0],["Pending Renewal",980,2],["Notice to Vacate",1380,3],["Under Eviction",2310,6],["Under Eviction",3895,8],["Former",4120,4]].map(([status,owed,late],i)=>({unit:String(101+i*7),resident:`Example Resident ${i+1}`,phone:"",status,lease_start:"",lease_end:"",move_out:"",net_change:owed,previous_balance:0,total:owed,times_late:late,notes:status==="Under Eviction"?"Example note: waiting for a court date":""}));
  const report=d=>({data:{property:EXAMPLE,basis,...d},file:"the example",sheet:null});
  Object.assign(data,{gl:null,capex:null,t12:report({months,lines,reportTotals:{}}),dq:report({asOf:basis,printed:"",residents,footer:null}),
    bv:report({period:basis,lines:lines.map(l=>({code:l.code,name:l.name,isTotal:l.isTotal,key:l.key,month:against(l.values[11],usual[l.key]),ytd:against(sum(thisYear.map(i=>l.values[i])),usual[l.key]*thisYear.length)}))}),
    cfs:report({monthLabel:basis,lines:[cash("section",O,O),cash("line",O,"Net Income",ni[11],niYear),cash("grand",O,"TOTAL "+O,ni[11],niYear),cash("section",I,I),...capex.map(([c,n,m,y])=>cash("line",I,n,-m,-y,c)),cash("grand",I,"TOTAL "+I,spent(2),spent(3)),
      cash("section",F,F),cash("line",F,"Distributions",-20000,-180000,"3400-0000"),cash("grand",F,"TOTAL "+F,-20000,-180000),cash("grand",F,"NET CASH INCREASE",change,niYear+spent(3)-180000),cash("line",F,"Beginning Cash Balance",200000,200000),cash("line",F,"Ending Cash Balance",200000+change,200000+change)]})});
  const projection=share=>Object.fromEntries(months.map(m=>{ const v=usual["NET INCOME"]*share; return [m,{ni:v,ni_capex:v-7500,ni_capex_principal:v-7500}]; }));
  allSettings[EXAMPLE]={...copyOf(BLANK_SETTINGS),equity:12000000,units:240,prefRate:.05,prefAmount:100000,capexBudget:{"1750-0030":18000,"1750-0175":24000,"1750-0200":36000},projections:{ops:projection(1),inv:projection(.92)},
    leasing:{prior:.55,budget:.6,months:Object.fromEntries(months.map((m,i)=>[m,{prospects:140+i*17%45,applicants:14+i%5,signed:8+i%4,renewals:9+i*3%6,ntv:4+i*5%4,budgetOcc:.93}]))}};
  Object.assign(files,{example:true,current:null,news:"",message:"",bad:false,removing:false});
}
