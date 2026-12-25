/* History: the final reports, with filters that are kept in the address. */

/* finals: as the server lists them, newest month first; null while not known. open: "code month" whose older versions are shown. */
const past={finals:null,trouble:"",filters:{region:"",property:"",month:"",year:""},open:new Set()};

/* What the address asks for. What makes no sense is left out. */
function readFilters(query){
  const asked=new URLSearchParams(query), good={region:v=>app.properties.some(p=>p.region===v),property:v=>app.properties.some(p=>p.code===v),month:v=>/^([1-9]|1[0-2])$/.test(v),year:v=>/^20\d\d$/.test(v)};
  return Object.fromEntries(Object.keys(good).map(key=>{ const v=asked.get(key)||""; return [key,good[key](v)?v:""]; }));
}
function keepFilters(){
  const set=Object.entries(past.filters).filter(([,v])=>v);
  history.replaceState(null,"","#history"+(set.length?"?"+new URLSearchParams(set):""));
}
const regionOf=code=>app.properties.find(p=>p.code===code).region;
const isWanted=f=>{ const {region,property,month,year}=past.filters;
  return (!region||regionOf(f.code)===region)&&(!property||f.code===property)&&(!month||+f.month.slice(5)===+month)&&(!year||f.month.slice(0,4)===year); };

function drawHistory(){
  if(app.view!=="history")return;
  const {filters,finals,trouble}=past, current=(finals||[]).filter(f=>f.current);
  // months and years there are reports of, and the ones chosen
  const months=[...new Set([...current.map(f=>+f.month.slice(5)),...(filters.month?[+filters.month]:[])])].sort((a,b)=>b-a), years=[...new Set([...current.map(f=>f.month.slice(0,4)),...(filters.year?[filters.year]:[])])].sort().reverse();
  redraw($("#filters"),h`${select("f-region",[["","All regions"],...[...new Set(app.properties.map(p=>p.region))].map(r=>[r,r])],filters.region,"Region")}
    ${select("f-property",[["","All properties"],...app.properties.map(p=>[p.code,p.name])],filters.property,"Property")}
    ${select("f-month",[["","All months"],...months.map(m=>[m,onlyMonth(ym(2000,m))])],filters.month,"Month")}${select("f-year",[["","All years"],...years.map(y=>[y,y])],filters.year,"Year")}
    ${Object.values(filters).some(Boolean)?h`<button type="button" class="link" id="clear" data-do="clear">Clear all</button>`:""}`);
  const rows=current.filter(isWanted), head=h`<div class="head"><h2 class="grow">Final reports <span>${finals?rows.length:""}</span></h2></div>`;
  redraw($("#finals"),h`${head}${!finals?trouble?tryAgain(trouble,"finals"):loading():h`
    ${trouble?h`<div class="notice bad" role="alert"><p class="grow">${sentence(trouble)}</p><button type="button" class="btn sm" id="try-again" data-do="finals">Try again</button></div>`:""}
    ${rows.length?scroller("Final reports",h`<table class="big"><thead><tr>${col("Property")}${col("Region","l")}${col("Month","l")}${col("NOI")}${col("Net income")}${col("Occupancy")}${col("Delinquency")}${col("Marked final","l")}<td></td></tr></thead><tbody>${rows.map(finalRows)}</tbody></table>`)
      :h`<p class="empty">${current.length?"No final reports match these filters.":"No final reports yet. A report comes here when it is marked final."}</p>`}`}`);
  if(finals)announce(`${plural(rows.length,"final report")}.`);
}
function finalRows(f){
  const key=`${f.code}-${f.month}`, older=past.finals.filter(x=>x.code===f.code&&x.month===f.month&&!x.current), isOpen=older.length>0&&past.open.has(key);
  const row=(x,first,more)=>{ const {noi,net_income,occupancy,delinquency}=x.figures, what=`${nameOf(x.code)}, ${longMonth(x.month)}${x.current?"":`, ${versionName(x.version)}`}`;
    return h`<tr class="${x.current?"":"older"}">${first}<td class="l">${longMonth(x.month)}</td><td>${usd(noi)}</td><td>${usd(net_income)}</td><td>${pct(occupancy)}</td><td>${usd(delinquency)}</td>
      <td class="l mut">${dayOf(x.finalAt,true)}, ${x.finalBy}${more}</td><td>${reportButtons(finalAddress(x.code,x.month,x.version),what,`${x.code}-${x.month}-${x.version}`)}</td></tr>`; };
  return h`${row(f,propertyCells(f.code),older.length?h` <button type="button" class="link" id="versions-${key}" data-do="versions" data-key="${key}" aria-expanded="${isOpen}">${older.length+1} versions</button>`:"")}
    ${isOpen?older.map(x=>row(x,h`<th scope="row">Version ${x.version.slice(1)}</th><td></td>`,"")):""}`;
}
async function loadFinals(){
  past.trouble=""; drawHistory();
  try{ past.finals=(await (await request("/api/monthly_final",null,60)).json()).finals; }catch(e){ past.trouble=e.message; }
  drawHistory();
}
Object.assign(ACTIONS,{
  finals:loadFinals,
  clear(){ for(const key in past.filters)past.filters[key]=""; keepFilters(); drawHistory(); $("#f-region").focus(); },
  versions(el){ const {key}=el.dataset; past.open.has(key)?past.open.delete(key):past.open.add(key); drawHistory(); },
});
document.addEventListener("change",e=>{ const key=e.target.id.match(/^f-(region|property|month|year)$/)?.[1]; if(key){ past.filters[key]=e.target.value; keepFilters(); drawHistory(); } });
VIEWS.history={title:"Report History",seen:loadFinals,open(query){
  past.filters=readFilters(query); keepFilters();
  put($("#view"),h`<section class="card filters"><div class="acts fil" id="filters"></div></section><section class="card clip" id="finals"></section>`);
  loadFinals();
}};
