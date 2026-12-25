/* One property's settings, #setup/<code>: equity, units and pref (from the EQ file, or typed instead), projections,
   leasing months, other principal and the CapEx budget of a year. A workbook can fill the projections and the leasing months. */

/* What is typed and not saved yet stays here by property, so that leaving the page or a refused save loses nothing.
   stored: the settings as the server gave them. form: the same with the changes. wrong: path -> text that is not a number.
   clash: what a colleague saved meanwhile, {message, rows: [{path, theirs, mine, both, use}]}. */
const edits=new Map();
let year=null, saving=false;   // the year shown, and whether a save is on its way
const editOf=code=>{ if(!edits.has(code)){ const stored=setup.data.settings[code]||{}; edits.set(code,{stored,form:blankFilled(stored),wrong:new Map(),news:[],clash:null,error:"",saved:""}); } return edits.get(code); };
const blankFilled=stored=>{ const s=copyOf(stored); return {...s,typed:s.typed||{},principal:s.principal||{},projections:{ops:{},inv:{},...s.projections},leasing:{months:{},prior:null,budget:null,...s.leasing},combineRent:s.combineRent!==false}; };

/* ---------- a value and its path, such as "projections.ops.2026-03.ni" ---------- */
const FIELDS={equity:["Equity ($)","amount"],units:["Units","whole"],prefRates:["Pref rates","rates"],prefAmount:["Pref amount ($)","amount"],prefBasis:["Pref interest","basis"]};
const BASIS=[["30/360","Same every month"],["actual/360","By days in the month"]];
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
/* Every value in the settings by its path. */
function valuesOf(settings){
  const out=new Map(), add=(path,v)=>{ if(v!=null)out.set(path,v); }, typed=settings.typed||{};
  const walk=(path,v)=>{ if(v&&typeof v==="object"&&!Array.isArray(v))for(const key of Object.keys(v))walk(`${path}.${key}`,v[key]); else add(path,v); };
  for(const key in FIELDS)add(`typed.${key}`,typed[key]?.value);
  for(const [y,entry] of Object.entries(typed.capexBudget||{}))walk(`typed.capexBudget.${y}`,entry?.value);
  for(const top of ["principal","projections","leasing"])walk(top,settings[top]);
  return out.set("combineRent",settings.combineRent!==false);
}
function write(settings,path,value){
  const keys=path.split("."), last=keys.pop(); let at=settings;
  if(keys[0]==="typed"&&keys.length===1){ if(value==null)delete at.typed[last]; else at.typed[last]={value}; return; }
  if(keys[0]==="typed"){ const years=at.typed.capexBudget??={}, y=keys[2], budget={...years[y]?.value}; if(value==null)delete budget[last]; else budget[last]=value; years[y]={value:budget}; return; }
  if(path==="combineRent"){ settings.combineRent=value!==false; return; }
  for(const key of keys)at=at[key]??={};
  if(value==null)delete at[last]; else at[last]=value;
}
const rowLabel=(rows,find)=>rows.find(find)[rows[0].length-1];
function labelOf(path){
  const [top,a,b,c]=path.split(".");
  if(top==="typed")return a==="capexBudget"?`CapEx budget ${b}, ${c} ${accountNames(b)[c]||""}`.trim():FIELDS[a][0].replace(/ \(\$\)/,"");
  if(top==="principal")return `Other principal paid, ${longMonth(a)}`;
  if(top==="projections")return `${rowLabel(FORM_ROWS.projections,r=>r[0]===a&&r[1]===c)}, ${longMonth(b)}`;
  if(top==="leasing")return a==="months"?`${rowLabel(FORM_ROWS.leasing,r=>r[0]===c)}, ${longMonth(b)}`:a==="prior"?"Renewal rate last year (%)":"Renewal rate budget (%)";
  return "Rent inside Gross Potential Rent";
}
function kindOf(path){
  const [top,a,,c]=path.split(".");
  return top==="typed"?a==="capexBudget"?"amount":FIELDS[a][1]:top==="leasing"?a==="months"&&c!=="budgetOcc"?"count":"share":top==="combineRent"?"yes":"amount";
}

/* ---------- a value as text, and text as a value ---------- */
const PLAIN=new Intl.NumberFormat("en-US",{maximumFractionDigits:2});
function shownAs(kind,v){
  if(v==null)return "";
  return kind==="rates"?v.join(" & ")||"0":kind==="share"?String(Math.round(v*1e4)/100):kind==="basis"||kind==="yes"?v:PLAIN.format(v);
}
const inWords=(path,v)=>{ const kind=kindOf(path); return v==null?"nothing":kind==="yes"?v?"yes":"no":kind==="basis"?BASIS.find(([b])=>b===v)[1]:shownAs(kind,v)+(kind==="share"?"%":""); };
const LIMITS={amount:[-1e10,1e10],whole:[0,1e4],count:[0,1e10],share:[0,100]};
/* The value, null for an empty field, or undefined for text that is not right for this field. */
function readAs(kind,text){
  if(kind==="basis"||kind==="yes")return text;
  text=text.trim(); if(!text)return null;
  if(kind==="rates"){   // one to four rates, as 0.06 or 6%; "0.5%" would be read as 0.5
    if(!/^\d*\.?\d+\s*%?(\s*(&|\+|;|,\s|and\s)\s*\d*\.?\d+\s*%?){0,3}$/.test(text))return undefined;
    return [...text.matchAll(/(\d*\.?\d+)\s*(%?)/g)].some(([,n,percent])=>+n>100||percent&&+n<=1)?undefined:parseRates(text);
  }
  const plain=text.replace(/[$,%\s]/g,"").replace(/^\((.*)\)$/,"-$1").replace(/^−/,"-"), [low,high]=LIMITS[kind], n=+plain;
  if(!/^-?(\d+\.?\d*|\.\d+)$/.test(plain)||n<low||n>high||kind==="whole"&&n%1)return undefined;
  return kind==="share"?Math.round(n*1e4)/1e6:n;
}

/* ---------- what the numbers come to, worked out as a report does it ---------- */
/* A value typed just now counts from now on, whatever this computer's clock says. The server sets the real time. */
function dated(settings){
  const typed=copyOf(settings.typed||{}), date=e=>{ if(e)e.at??="9999-12-31T00:00:00Z"; };
  for(const key in typed)key==="capexBudget"?Object.values(typed[key]).forEach(date):date(typed[key]);
  return {...settings,typed};
}
function worked(settings){
  const state=stateFor(app.property,ym(year,1),dated(settings)), {book,col}=stateCapex(state);
  return {S:buildSettings(state),row:stateEqRow(state),state,fileBudget:col?book.columns[col].accounts:null};
}
/* The names of the 1750 accounts: of the year's budget file, else of any. */
function accountNames(y){
  const years=[y,...Object.keys(setup.data.files.capex).sort().reverse()], state=years.map(x=>stateFor(app.property,ym(x,1),{})).find(s=>stateCapex(s).book);
  return state?stateCapex(state).book.names:{};
}
const sorted=o=>Object.fromEntries(Object.entries(o).sort(([a],[b])=>a<b?-1:1));
/* A typed value that says what the file says is not kept, and one that is as it was stored keeps its time. */
function settle(edit){
  const {typed}=edit.form, stored=edit.stored.typed||{}, eq=worked({}).row, budgets=typed.capexBudget||{};
  for(const key in FIELDS){ const e=typed[key]; if(!e)continue;
    if(same(e.value,stored[key]?.value))typed[key]=copyOf(stored[key]); else if(eq&&same(e.value,eq[key]))delete typed[key]; }
  for(const y in budgets){ const value=sorted(budgets[y].value||{}), kept=stored.capexBudget?.[y], file=budgetInFile(y);
    if(kept&&same(value,sorted(kept.value||{})))budgets[y]=copyOf(kept); else if(!Object.keys(value).length||file&&same(value,sorted(file)))delete budgets[y]; }
  if(!Object.keys(budgets).length)delete typed.capexBudget;
}
function budgetInFile(y){ const {book,col}=stateCapex(stateFor(app.property,ym(y,1),{})); return col?book.columns[col].accounts:null; }
const isChanged=edit=>{ const a=valuesOf(edit.form), b=valuesOf(edit.stored); return a.size!==b.size||[...a].some(([path,v])=>!same(v,b.get(path))); };
const isUnsaved=code=>{ const edit=edits.get(code); return !!edit&&(edit.wrong.size>0||isChanged(edit)); };
addEventListener("beforeunload",e=>{ if([...edits.keys()].some(isUnsaved)&&!app.signedOut)e.preventDefault(); });

/* ---------- what is drawn ---------- */
const attributes=(edit,path,value)=>{ const wrong=edit.wrong.get(path); return h`data-path="${path}" value="${wrong??shownAs(kindOf(path),value)}" ${wrong!=null?h`aria-invalid="true"`:""}`; };
function drawSettings(){
  if(app.view!=="settings"||!$("#settings"))return;
  if(!setup.data){ put($("#settings"),h`<section class="card">${setup.trouble?tryAgain(setup.trouble,"settings"):loading()}</section>`); $("#save-bar").hidden=true; return; }
  const edit=editOf(app.property.code), {S}=worked(edit.form), values=valuesOf(edit.form), months=Array.from({length:12},(_,i)=>ym(year,i+1)), names=accountNames(year);
  const field=(id,label,path,value,more)=>h`<div><label class="lab" for="${id}">${label}</label><input class="inp" id="${id}" type="text" ${attributes(edit,path,value)} ${more||""} autocomplete="off"></div>`;
  const typedField=key=>{ const [label,kind]=FIELDS[key], path=`typed.${key}`, about=h`aria-describedby="from-${key}"`;
    return h`<div><label class="lab" for="s-${key}">${label}</label>${kind==="basis"?h`<span class="sel"><select id="s-${key}" data-path="${path}" ${about}>${BASIS.map(([v,t])=>h`<option value="${v}" ${v===(S.prefBasis||"30/360")?h`selected`:""}>${t}</option>`)}</select>${icon("open")}</span>`
      :h`<input class="inp" id="s-${key}" type="text" ${kind==="rates"?h`placeholder="0.05 or 0.06 & 0.065"`:h`inputmode="decimal"`} ${attributes(edit,path,effective(S,key))} ${about} autocomplete="off">`}<p class="from" id="from-${key}"></p></div>`; };
  const grid=(title,rows)=>scroller(title,h`<table class="inputs"><thead><tr><td></td>${months.map(m=>col(MON[+m.slice(5)-1]))}</tr></thead><tbody>${rows.map(([label,pathOf])=>h`<tr><th scope="row">${label}</th>${months.map(m=>
    h`<td><input class="inp" type="text" inputmode="decimal" aria-label="${label}, ${longMonth(m)}" ${attributes(edit,pathOf(m),values.get(pathOf(m)))} autocomplete="off"></td>`)}</tr>`)}</tbody></table>`);
  const codes=[...new Set([...Object.keys(names),...Object.keys(S.capexBudget)])].sort(), projects=Object.entries(S.capexProjects||{});
  const years=[...new Set([+thisYear()+1,+thisYear(),+thisYear()-1,+year,...Object.keys(setup.data.files.capex).map(Number),...[...values.keys()].map(p=>+(p.match(/\.(20\d\d)[-.]/)||[])[1]).filter(Boolean)])].sort((a,b)=>b-a);
  put($("#settings"),h`<div id="clash">${viewClash(edit)}</div>
    ${section("Equity, units and pref","",h`<div class="body fields start">${Object.keys(FIELDS).map(typedField)}<div><span class="lab">Pref in ${longMonth(lastMonth())}</span><strong class="figure" id="pref"></strong></div></div>
      <div class="body checks"><label class="check"><input type="checkbox" id="s-combine" data-path="combineRent" ${edit.form.combineRent?h`checked`:""}> Show Rent inside Gross Potential Rent</label></div>`)}
    <section class="card filters"><div class="acts fil"><label class="lab beside" for="year">Year</label>${select("year",years.map(y=>[y,y]),year)}<button type="button" class="btn" id="import" data-do="import">Import from a workbook</button><input type="file" id="workbook" accept=".xlsx,.xlsm,.xls" hidden>
      <p class="from grow">Reads the COC, General, Conversion and Renew.NTV tabs. Nothing is saved until you press Save.</p></div>
      ${edit.news.length?h`<div class="notice info" id="news" role="status"><ul>${edit.news.map(line=>h`<li>${line}</li>`)}</ul></div>`:""}</section>
    ${section("Projections",year,grid(`Projections ${year}`,FORM_ROWS.projections.map(([which,f,label])=>[label,m=>`projections.${which}.${m}.${f}`])))}
    ${section("Leasing",year,h`${grid(`Leasing ${year}`,FORM_ROWS.leasing.map(([f,label])=>[label,m=>`leasing.months.${m}.${f}`]))}
      <div class="body fields">${field("s-prior","Renewal rate last year (%)","leasing.prior",values.get("leasing.prior"),h`inputmode="decimal"`)}${field("s-budget","Renewal rate budget (%)","leasing.budget",values.get("leasing.budget"),h`inputmode="decimal"`)}</div>`)}
    ${section("Other principal paid",year,h`${grid(`Other principal paid ${year}`,[["Paid in the month",m=>`principal.${m}`]])}<p class="foot">Only principal that is not the pref. The pref above is counted by itself.</p>`)}
    ${section("CapEx budget",year,h`<p class="from pad" id="from-budget"></p>${codes.length?scroller(`CapEx budget ${year}`,h`<table class="inputs budget"><thead><tr>${col("Account")}${col("Yearly budget")}</tr></thead><tbody>${codes.map(c=>{ const path=`typed.capexBudget.${year}.${c}`;
        return h`<tr><th scope="row"><span class="code">${c}</span>${names[c]||""}</th><td><input class="inp" type="text" inputmode="decimal" aria-label="Yearly budget, ${c} ${names[c]||""}" ${attributes(edit,path,S.capexBudget[c])} autocomplete="off"></td></tr>`; })}
      ${projects.map(([name,v])=>h`<tr><th scope="row">Project ${name}</th><td>${usd(v)}</td></tr>`)}<tr class="sum"><th scope="row">Total</th><td id="budget-total"></td></tr></tbody></table>`):h`<p class="empty">The accounts are listed once there is a CapEx budget file.</p>`}`)}`);
  $("#settings").disabled=saving; drawAround();
}
/* What a report uses for one of the fields. A property without a pref shows nothing, unless the 0 was typed. */
function effective(S,key){ const v=key==="prefRates"?prefRates(S):S[key]; return typedOf(key)!=null?v:!v||key==="prefRates"&&!v.length?null:v; }
const typedOf=key=>editOf(app.property.code).form.typed[key]?.value;
/* Everything that changes while someone types; the fields themselves are left alone. */
function drawAround(){
  const edit=editOf(app.property.code), {S,row,state,fileBudget}=worked(edit.form), before=worked(edit.stored).S, stored=valuesOf(edit.stored), now=valuesOf(edit.form), {files}=setup.data, typed=state.settings.typed;
  const when=entry=>entry.at.startsWith("9999")?"Typed, not saved yet":`Typed, ${dayOf(entry.at)}`;
  const from=(entry,file,found,name,back,key)=>typedValue(entry,file,found)!=null?h`${when(entry)}. ${found?h`<button type="button" class="link" id="back-${key}" data-do="use-file" data-key="${key}">Use the file's ${back}</button>`:""}`
    :found?`From the ${name}, ${dayOf(file.at)}`:h`<span class="chip warn">Missing</span> Not in the ${name}`;
  for(const key in FIELDS){ const kind=FIELDS[key][1], v=row&&row[key], words=v==null||kind==="rates"&&!v.length||key==="prefAmount"&&!v?"none":kind==="basis"?BASIS.find(([b])=>b===v)[1]:shownAs(kind,v);
    redraw($(`#from-${key}`),from(typed[key],state.eq,row,"EQ file",`value, ${words}`,key)); }
  redraw($("#from-budget"),from(typedBudgetOf(typed,year),state.capex,fileBudget,`${year} CapEx budget file`,"budget","budget"));
  $("#pref").textContent=prefFor(S,lastMonth())?usd(prefFor(S,lastMonth()),true):"None"; if($("#budget-total"))$("#budget-total").textContent=usd(budgetTotal(S));
  for(const el of $$("#settings [data-path]")){ const {path}=el.dataset, code=path.startsWith("typed.capexBudget.")&&path.split(".")[3];
    el.classList.toggle("new",edit.wrong.has(path)||!(code?same(S.capexBudget[code],before.capexBudget[code]):same(now.get(path),stored.get(path)))); }
  drawSaveBar();
}
function drawSaveBar(){
  const edit=editOf(app.property.code), unsaved=isUnsaved(app.property.code), wrong=[...edit.wrong.keys()].map(labelOf);
  $("#save-status").textContent=saving?"Saving":edit.error?`Not saved. ${sentence(edit.error)}`:wrong.length?`Not a number that can be used: ${wrong.join("; ")}.`:unsaved?"Not saved yet.":edit.saved;
  $("#save-status").classList.toggle("error",!saving&&!!(edit.error||wrong.length));
  $("#save").disabled=saving||!unsaved; $("#discard").disabled=saving||!unsaved; $("#save-bar").hidden=!saving&&!unsaved&&!edit.saved;
}
function viewClash({clash}){
  if(!clash)return "";
  return h`<section class="card clip notice-card" tabindex="-1" id="clash-card" role="group" aria-labelledby="clash-title"><div class="notice warn">${icon("alert")}<p id="clash-title"><strong>${clash.message}</strong></p></div>
    ${clash.rows.length?scroller("What was saved meanwhile",h`<table class="clash"><thead><tr>${col("Setting")}${col("Saved now","l")}${col("Yours","l")}${col("Save will keep","l")}</tr></thead><tbody>${clash.rows.map((r,i)=>h`<tr><th scope="row">${labelOf(r.path)}</th><td class="l">${inWords(r.path,r.theirs)}</td>
      <td class="l">${r.both?inWords(r.path,r.mine):h`<span class="mut">Not changed by you</span>`}</td><td class="l">${r.both?[["theirs","Saved now"],["mine","Yours"]].map(([use,text])=>h`<button type="button" class="btn sm" id="keep-${i}-${use}" data-do="keep" data-row="${i}" data-use="${use}" aria-pressed="${r.use===use}">${text}</button> `):"Saved now"}</td></tr>`)}</tbody></table>`)
      :h`<p class="foot">What was saved is the same as yours.</p>`}</section>`;
}

/* ---------- typing ---------- */
/* A typed CapEx budget is one for the whole year. The change is made to the budget in use: the typed one, or else the file's. */
function setValue(edit,path,value){
  const [,top,y]=path.split(".");
  if(top==="capexBudget"){ const {settings,capex}=stateFor(app.property,ym(y,1),dated(edit.form)), file=budgetInFile(y);
    if(!typedValue(typedBudgetOf(settings.typed,y),capex,file))(edit.form.typed.capexBudget??={})[y]={value:{...file}}; }
  write(edit.form,path,value);
}
document.addEventListener("input",e=>{
  const {path}=e.target.dataset; if(!path)return;
  const edit=editOf(app.property.code), value=readAs(kindOf(path),e.target.type==="checkbox"?e.target.checked:e.target.value);
  Object.assign(edit,{error:"",saved:""});
  if(value===undefined){ edit.wrong.set(path,e.target.value); e.target.setAttribute("aria-invalid","true"); }
  else{ edit.wrong.delete(path); e.target.removeAttribute("aria-invalid"); setValue(edit,path,value); settle(edit); }
  drawAround();
});
document.addEventListener("change",e=>{
  if(e.target.id==="year"){ year=e.target.value; drawSettings(); $("#year").focus(); }
  if(e.target.id==="workbook"&&e.target.files.length){ importWorkbook(e.target.files[0]); e.target.value=""; }
  const {path}=e.target.dataset; if(!path||e.target.type==="checkbox"||!app.property)return;   // no property: the page was left with Back
  const edit=editOf(app.property.code); if(edit.wrong.has(path))return;
  // as it is understood; an emptied field shows the file's value again
  const {S}=worked(edit.form), [top,key,,code]=path.split("."), kind=kindOf(path);
  if(kind!=="basis")e.target.value=shownAs(kind,top!=="typed"?valuesOf(edit.form).get(path):key==="capexBudget"?S.capexBudget[code]:effective(S,key));
});

/* ---------- import ---------- */
async function importWorkbook(file){
  const {property}=app, button=$("#import"); button.disabled=true; say("");
  let found; try{ const XLSX=await library("xlsx"); found=readTabs(wbFromSheetJS(XLSX,file.name,XLSX.read(await file.arrayBuffer(),{type:"array",cellDates:true}))); }
  catch(e){ found=null; say(window.XLSX?`${file.name} could not be read.`:e.message,true); }
  button.disabled=false; if(!found||app.property!==property){ button.focus(); return; }
  const edit=editOf(property.code), months=[], lines=[];
  const fill=(path,value)=>{ if(value==null)return; edit.wrong.delete(path); write(edit.form,path,value); const m=path.match(/20\d\d-\d\d/); if(m)months.push(m[0]); };
  const span=list=>{ const s=[...new Set(list)].sort(); return s.length>1?`${shortMonth(s[0])} to ${shortMonth(s.at(-1))}`:s.map(shortMonth).join(""); };
  const fields=(top,byMonth)=>{ for(const [m,values] of Object.entries(byMonth))for(const [f,v] of Object.entries(values))fill(`${top}.${m}.${f}`,v); return Object.keys(byMonth); };
  const {projections:p,leasing:l,conversion:c,renewals:r}=found;
  if(p)lines.push(`Projections for ${span(["ops","inv"].flatMap(which=>fields(`projections.${which}`,p[which]||{})))}`);
  if(l)lines.push(`Leasing for ${span(fields("leasing.months",l))}`);
  if(c)lines.push(`Applicants for ${span(fields("leasing.months",c))}`);
  if(r){ fill("leasing.prior",r.prior); fill("leasing.budget",r.budget); lines.push(`Renewal rates: ${[r.prior!=null&&`${pct(r.prior,0)} last year`,r.budget!=null&&`${pct(r.budget,0)} budget`].filter(Boolean).join(", ")}`); }
  if(!lines.length){ say(`${file.name} has no COC, General, Conversion or Renew.NTV tab.`,true); button.focus(); return; }
  if(months.length&&!months.some(m=>m.startsWith(year)))year=months.sort().at(-1).slice(0,4);
  const names=[property.name,...property.resman_names].map(n=>n.toLowerCase());
  edit.news=[`Read from ${file.name}, not saved yet:`,...lines.map(line=>line+"."),...(found.of&&!names.includes(found.of.toLowerCase())?[`Check the property: this workbook holds reports of ${found.of}.`]:[])];
  Object.assign(edit,{error:"",saved:""}); drawSettings(); $("#news").scrollIntoView({block:"nearest"}); $("#import").focus({preventScroll:true});
}
/* The tabs that fill this page. A visible tab beats a hidden copy, and of two of a kind the first one counts. */
function readTabs(workbook){
  const found={}, sheets=[...workbook.sheets].sort((a,b)=>a.hidden-b.hidden), filled=o=>o&&Object.keys(o).length>0; let conversion=null;
  for(const {name,rows} of sheets){
    const kind=detect(rows);
    if(kind==="coc"&&!found.projections){ const p=parseCOC(rows); if(filled(p))found.projections=p; }
    if(kind==="leasing"&&!found.leasing){ const {months}=parseLeasing(rows); if(filled(months))found.leasing=months; }
    if(kind==="conversion"&&!conversion){ const c=parseConversion(rows); if(filled(c))conversion=c; }
    if(/renew/i.test(name)&&!found.renewals){ const r=parseRenewTargets(rows); if(r.prior!=null||r.budget!=null)found.renewals=r; }
    if(["t12","bv","cfs","dq","gl"].includes(kind))found.of??=str((rows[0]||[])[0])||undefined;   // the ResMan reports name their property
  }
  if(conversion){   // names its months without a year: the latest such month up to the last one with prospects in the same workbook
    const last=Object.entries(found.leasing||{}).filter(([,v])=>v.prospects).map(([m])=>m).sort().at(-1)||lastMonth();
    found.conversion=Object.fromEntries(Object.entries(conversion).map(([n,v])=>{ const m=ym(+last.slice(0,4)-(+n>+last.slice(5)?1:0),+n), had=found.leasing?.[m]||{};
      return [m,{applicants:v.applicants,...(had.prospects==null?{prospects:v.prospects}:{}),...(had.signed==null?{signed:v.signed}:{})}]; }));
  }
  return found;
}

/* ---------- saving ---------- */
/* As it is stored: a month of projections with one number has 0 for the others, as the calculations take it, and months without any are left out. */
function toSave(form){
  const out=copyOf(form), {typed}=out;
  for(const which of ["ops","inv"])for(const [m,v] of Object.entries(out.projections[which]))if(Object.keys(v).length)out.projections[which][m]={ni:0,ni_capex:0,ni_capex_principal:0,...v}; else delete out.projections[which][m];
  for(const [m,v] of Object.entries(out.leasing.months))if(!Object.keys(v).length)delete out.leasing.months[m];
  for(const key in typed)if(key==="capexBudget")for(const y in typed[key])typed[key][y]={value:typed[key][y].value}; else typed[key]={value:typed[key].value};
  return out;
}
async function save(){
  const {property}=app, {code}=property, edit=editOf(code); if(saving)return;
  if(edit.wrong.size){ const path=[...edit.wrong.keys()][0], y=(path.match(/\.(20\d\d)[-.]/)||[])[1]; if(y&&y!==String(year)){ year=y; drawSettings(); } $$("#settings [data-path]").find(el=>el.dataset.path===path).focus(); return; }
  saving=true; edit.error=""; $("#settings").disabled=true; drawSaveBar();
  let answer=null, refused=null;
  try{ answer=await (await request("/api/monthly_setup",{code,settings:toSave(edit.form),was:edit.stored},60)).json(); }
  catch(e){ refused=e; }
  saving=false;
  const known=JSON.stringify(setup.data.files);
  if(answer){
    setup.data.settings[code]=answer.settings; edits.delete(code); editOf(code).saved="Saved. Drafts and new reports use these numbers.";
    if(answer.files&&JSON.stringify(answer.files)!==known&&await reloaded(code))editOf(code).saved="Saved. Someone uploaded a newer setup file meanwhile, and this page shows its numbers now.";
  }else if(refused.status===409&&refused.body.settings)await meet(edit,code,refused);
  else edit.error=refused.message;
  if(app.property!==property){ if(app.view==="settings")drawSettings(); return; }
  const focused=document.activeElement; drawSettings();
  if(edit.clash&&!answer)$("#clash-card").focus(); else if(focused===document.body||!focused.isConnected)$(answer?"#title":"#save").focus({preventScroll:true});
}
/* The files as they are now; the settings stay as this page last knew them, because `was` has to be what it was shown. */
async function reloaded(code){ const mine=setup.data.settings[code]; try{ await loadSetup(); setup.data.settings[code]=mine; return true; }catch(_){ return false; } }
/* Someone else saved first. What only they changed is taken over; where both changed the same number, the person decides. */
async function meet(edit,code,{message,body}){
  const theirs=body.settings, base=edit.stored; setup.data.settings[code]=theirs; await reloaded(code);
  // a budget is compared account by account, with the file's where none was typed
  const all=[base,edit.form,theirs], years=new Set(all.flatMap(s=>Object.keys(s.typed?.capexBudget||{}))), withBudgets=s=>{ const out=blankFilled(s); for(const y of years)(out.typed.capexBudget??={})[y]??={value:{...budgetInFile(y)}}; return out; };
  edit.form=withBudgets(edit.form); const [before,mine,saved]=all.map(s=>valuesOf(withBudgets(s))), rows=[];
  for(const path of new Set([...before.keys(),...saved.keys()])){
    const was=before.get(path), theirsNow=saved.get(path), own=mine.get(path); if(same(was,theirsNow)||same(own,theirsNow))continue;
    const both=!same(own,was); rows.push({path,theirs:theirsNow,mine:own,both,use:both?"mine":"theirs"}); if(!both)write(edit.form,path,theirsNow);
  }
  rows.sort((a,b)=>b.both-a.both); edit.stored=theirs; edit.clash={message,rows}; settle(edit);
}
Object.assign(ACTIONS,{
  settings:openSettings,
  save,
  discard(){ edits.delete(app.property.code); drawSettings(); $("#title").focus({preventScroll:true}); },
  import:()=>$("#workbook").click(),
  "use-file"(el){
    const {key}=el.dataset, edit=editOf(app.property.code), {typed}=edit.form; if(key==="budget")delete typed.capexBudget[year]; else delete typed[key];
    for(const path of [...edit.wrong.keys()])if(path===`typed.${key}`||key==="budget"&&path.startsWith(`typed.capexBudget.${year}.`))edit.wrong.delete(path);
    Object.assign(edit,{error:"",saved:""}); settle(edit); drawSettings(); $(key==="budget"?"#settings .budget .inp":`#s-${key}`)?.focus();
  },
  keep(el){
    const edit=editOf(app.property.code), row=edit.clash.rows[+el.dataset.row]; row.use=el.dataset.use;
    setValue(edit,row.path,row.use==="mine"?row.mine:row.theirs); settle(edit); const {id}=el; drawSettings(); document.getElementById(id).focus();
  },
});
/* Shows what this page knows already, and draws again only if the server knows better: someone may be typing by then. */
async function openSettings(){
  const {property}=app, known=()=>JSON.stringify(setup.data&&[setup.data.files,setup.data.settings[property.code]]), before=known();
  setup.trouble=""; if(!isUnsaved(property.code))edits.delete(property.code); drawSettings();
  try{ await loadSetup(); }catch(e){ setup.trouble=e.message; if(setup.data)say(sentence(e.message),true); }
  if(app.property!==property||setup.data&&known()===before)return;
  if(!isUnsaved(property.code))edits.delete(property.code);
  const {path}=document.activeElement.dataset; drawSettings(); if(!path)return;
  const field=$$("#settings [data-path]").find(el=>el.dataset.path===path); if(field){ field.focus(); if(field.type==="text")field.setSelectionRange(field.value.length,field.value.length); }
}
VIEWS.settings={title:"Setup",open(){
  year??=lastMonth().slice(0,4);
  put($("#view"),h`<fieldset class="stack" id="settings"></fieldset>
    <section class="card save" id="save-bar" hidden><p class="grow" id="save-status" role="status"></p><button type="button" class="btn" id="discard" data-do="discard">Discard</button><button type="button" class="btn pri" id="save" data-do="save">Save</button></section>`);
  openSettings();
}};
