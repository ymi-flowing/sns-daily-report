/* The report page: frame, formatting and the five tabs with tables.
   build_report.py puts engine.js, shared.js (what the Monthly page uses too), this file and the other
   report-*.js files into the report, in that order.
   Charts are in report-charts.js, notes in report-notes.js, marked cells in report-marks.js, column widths in report-widths.js, everything that talks to the app in
   report-server.js, Excel and PDF in report-export.js, the stand-alone page in report-files.js. */

/* The Delinquency is a snapshot of the day ResMan printed it, often later than the report's month. Without that line, the month it names. */
function snapshotDay(d){
  const [,m,day,year]=String(d.printed).match(/(\d{1,2})\/(\d{1,2})\/(\d{4})/)||[], month=periodFromLabel(d.asOf);
  return MON[m-1]?`as of ${MON[m-1]} ${+day}, ${year}`:month?`as of ${longMonth(month)}`:"";
}

/* ---------- what the page shows ---------- */
const TABS=[["summary","Summary","sum"],["t12","T12","t12"],["bva","Budget vs. Actual","bva"],["cash","Cash Flow","cash"],["del","Delinquency","alert"],["charts","Charts","chart"]];
const KINDS={
  t12:{name:"T12",parse:parseT12,size:d=>d.lines.length,where:"Trailing Profit And Loss Detail"},
  bv:{name:"Budget Variance",parse:parseBV,size:d=>d.lines.length,where:"Budget Variance"},
  cfs:{name:"Cash Flow",parse:parseCFS,size:d=>d.lines.length,where:"Cash Flow Statement"},
  dq:{name:"Delinquency",parse:parseDQ,size:d=>d.residents.length+1,where:"Delinquency"},
  gl:{name:"General Ledger",parse:parseGL,size:d=>Object.keys(d.accounts).length,where:"General Ledger By Property"},
  capex:{name:"CapEx tab",parse:parseCapex,size:d=>Object.keys(d.accounts).length,where:"CashFlow tab of a T12 workbook"}};
/* REPORT is the state the app put into the report; null means the stand-alone page. SERVED: opened through the app. */
let REPORT=null, SERVED=false, appSettings=null;
const data={t12:null,bv:null,cfs:null,dq:null,gl:null,capex:null};   // per report: {data, file, sheet}
/* outdated: someone else changed the report since this page was opened, so what is stored is not what is shown. */
/* residents: what is chosen above the delinquency table: {status, owed, late: sets of values, sort} */
const page={tab:"summary",open:new Set(),residents:{},finalizing:false,outdated:false,leaving:false};
let ctx=null;

const canEdit=()=>!page.finalizing&&(REPORT?SERVED&&REPORT.mode==="draft":!!ctx);
function periodFromLabel(s){ const m=String(s).match(/([A-Z][a-z]+)\s+(\d{4})/), i=m?MON.findIndex(x=>m[1].startsWith(x)):-1; return i<0?null:ym(m[2],i+1); }
function reportMonth(kind,d){ return kind==="t12"?d.months.at(-1):kind==="bv"?periodFromLabel(d.period):kind==="dq"?periodFromLabel(d.asOf):periodFromLabel(d.basis); }
/* The ResMan report on a sheet, or null. A visible tab counts for more than a hidden copy. */
function readSheet(workbook,sheet){
  const kind=detect(sheet.rows), reader=KINDS[kind]; if(!reader)return null;
  const d=reader.parse(sheet.rows);
  return {kind,data:d,size:reader.size(d)+(sheet.hidden?0:1e6),file:workbook.file,sheet:workbook.sheets.length>1?sheet.name:null};
}
function loadAppReports(workbooks){
  for(const wb of workbooks.map(wbFromEmbedded))for(const sheet of wb.sheets){
    const found=readSheet(wb,sheet); if(found&&(!data[found.kind]||found.size>data[found.kind].size))data[found.kind]=found; }
}
/* ResMan can hold the rent budget on one of the two rent accounts and the actual rent on the other. Where they count
   as one, as in the T12, the largest differences are looked for with the two added up. */
function rentAsOne(lines){
  const rent=lines.find(l=>l.key==="4100-0001"), add=(a,b)=>({actual:a.actual+b.actual,budget:a.budget+b.budget,variance:a.variance+b.variance});
  return rent?lines.filter(l=>l!==rent).map(l=>l.key==="4100-0010"?{...l,month:add(l.month,rent.month)}:l):lines;
}
/* The engine counts CapEx as 0 in a month of the quarter it has no figure for: one without a Cash Flow Statement here,
   or one of last year, even if that is known. Says so, or nothing when every month is counted. */
function capexGap(T,C,S){
  const months=T.months.slice(-3).filter(m=>!C.has||+m.slice(0,4)!==C.year||C.total.months[+m.slice(5)-1]==null), names=months.map(onlyMonth); if(!names.length)return "";
  const list=names.length>1?`${names.slice(0,-1).join(", ")} and ${names.at(-1)}`:names[0], elsewhere=months.some(m=>(S.cfHistory||{})[m]);
  return `CapEx for ${list} is not ${elsewhere?"counted":"known"} yet, so this return is too high.`;
}
/* Everything the tabs show, from the engine. */
function compute(){
  const name=REPORT?REPORT.property.name:propertyName(); if(!name)return null;
  const S=REPORT?appSettings:settingsFor(name), of=kind=>data[kind]&&data[kind].data;
  const T=of("t12")?t12Calc(of("t12"),S):null, B=of("bv")?bvCalc(of("bv"),S):null;
  if(B&&S.combineRent)B.biggest=bvCalc({lines:rentAsOne(of("bv").lines)},S).biggest;
  const period=REPORT?REPORT.month:["t12","bv","cfs"].filter(of).map(k=>reportMonth(k,of(k)))[0]||null;
  const C=!period?null:of("cfs")?cfsCapex(of("cfs"),S,period):capexCalc(of("capex"),S,period);
  const rent=T?T.row("4100-9999").at(-1):B&&B.L["4100-9999"]?B.L["4100-9999"].month.actual:null;
  return {name,S,T,B,C,period,D:of("dq")?dqCalc(of("dq"),rent):null,R:T&&B&&C?{...returnsCalc(T,B,C,S),gap:capexGap(T,C,S)}:null,
    capexNames:{...(REPORT?{}:capexFileNames()),...S.capexNames}};
}
/* Things in the files that do not fit together. */
function dataWarnings(){
  const out=[], t12=data.t12&&data.t12.data, plain=s=>String(s).toLowerCase().replace(/[^a-z0-9]/g,"");
  if(t12)for(const kind of ["bv","cfs","gl"]){ if(!data[kind])continue; const d=data[kind].data, month=reportMonth(kind,d), what=KINDS[kind].where;
    if(d.property&&plain(d.property)!==plain(t12.property))out.push(`The ${what} is for ${d.property}, but the T12 is for ${t12.property}.`);
    if(month&&month!==t12.months.at(-1))out.push(`The ${what} is for ${longMonth(month)}, but the T12 ends in ${longMonth(t12.months.at(-1))}.`); }
  if(ctx&&ctx.T&&ctx.T.checks.length)out.push(`In the T12, the months do not add up to ResMan's total for: ${ctx.T.checks.map(c=>c.line).join(", ")}.`);
  if(ctx&&ctx.D&&!ctx.D.ok)out.push("The delinquency accounts do not add up to ResMan's total.");
  return out;
}
const warnings=()=>[...(REPORT?reportWarnings(REPORT):[]),...dataWarnings()].map(sentence);

/* ---------- frame ---------- */
function statusChip(){
  if(!REPORT)return "";
  if(!REPORT.version)return h`<span class="chip info">Draft</span>`;
  const when=REPORT.finalAt?new Date(REPORT.finalAt).toLocaleDateString("en-US",{month:"short",day:"numeric",year:"numeric"}):null;
  return h`<span class="chip good">${[`Final ${versionName(REPORT.version)}`,REPORT.finalBy&&`by ${REPORT.finalBy}`,when].filter(Boolean).join(", ")}</span>`;
}
function drawFrame(){
  document.title=ctx?`${ctx.name}${ctx.period?", "+longMonth(ctx.period):""}`:"Monthly Report";
  put($("#tabs"),tabList().map(([key,name,i])=>h`<button type="button" data-do="tab" data-tab="${key}">${icon(i)}${name}</button>`));
  $("#title").textContent=ctx?ctx.name:"Monthly Report";
  const facts=ctx?[ctx.period&&longMonth(ctx.period),ctx.S.units&&plural(ctx.S.units,"unit")].filter(Boolean).join(", "):"";
  put($("#meta"),h`<span>${facts}</span>${statusChip()}`);
  const back=$("#back"); back.hidden=!(REPORT&&SERVED); put(back,icon("back")); back.href="/monthly.html#"+(REPORT&&REPORT.version?"history":"create");
  put($("#actions"),h`${REPORT?"":switcher()}${ctx?downloadMenu():""}${REPORT&&canEdit()?finalMenu():""}
    <button type="button" class="btn sq" id="theme" data-do="theme" aria-label="Switch light or dark" data-hint="Light or dark">${icon("moon")}</button>`);
  if(!REPORT)say(files.example?"This is a made-up example. Add your own files in the Files tab.":"");
  const list=ctx?warnings():[]; $("#warnings").hidden=!list.length;
  put($("#warnings"),h`${icon("alert")}<ul>${list.map(w=>h`<li>${w}</li>`)}</ul>`);
}
const tabList=()=>REPORT?TABS:[...TABS,["files","Files","file"]];
const VIEWS={summary:viewSummary,t12:viewT12,bva:viewBudget,cash:viewCash,del:viewDelinquency,charts:viewCharts,files:viewFiles};
const EMPTY=()=>h`<section class="card empty"><h2>No reports yet</h2><p>Add your ResMan files to see the report.</p><button type="button" class="btn" data-do="tab" data-tab="files">Go to Files</button></section>`;
function drawView(){
  for(const b of $$("#tabs button"))b.dataset.tab===page.tab?b.setAttribute("aria-current","page"):b.removeAttribute("aria-current");
  hideTip(); $("dialog.table")?.back();
  put($("#view"),ctx||page.tab==="files"?VIEWS[page.tab](ctx):EMPTY());
  addGrips();
  for(const card of $$("#view .card"))showRows(card);
  freezeHeads();
  if(page.tab==="files")filesDrawn();
}
function render(){ ctx=compute(); drawFrame(); drawView(); }
function selectTab(tab){
  if(!tabList().some(([key])=>key===tab))return;
  page.tab=tab; closeAccount(); drawView(); scrollTo(0,0); keepTab(tab);
  $(`#tabs [data-tab="${tab}"]`).scrollIntoView({block:"nearest",inline:"nearest"});
}
/* The address remembers the tab, so a reload comes back to it. */
function keepTab(tab){ try{ history.replaceState(null,"","#"+tab); }catch(_){ /* not possible for some local files */ } if(!REPORT)store("roicap-tab",tab); }

/* ---------- shared pieces ---------- */
/* Figures in a row: label, value, one line that says how it compares, one line of background. */
const strip=items=>h`<section class="card clip"><dl class="strip" style="--n:${items.length}">${items.map(([label,value,detail,tone,more])=>
  h`<div><dt>${label}</dt><dd class="v">${value}</dd>${detail?h`<dd class="${tone||""}">${detail}</dd>`:""}${more?h`<dd class="more">${more}</dd>`:""}</div>`)}</dl></section>`;
const cells=values=>values.map(v=>cell(money(v)));
const separator=columns=>h`<tr class="sep"><td colspan="${columns}"></td></tr>`;
const search=what=>h`<label class="search">${icon("find")}<input type="search" placeholder="${what}" aria-label="${what}"></label>`;
const nothingFound=(columns,what)=>h`<tr class="none" hidden><th scope="row" colspan="${columns}">No ${what} matches.</th></tr>`;
/* Tables that sort by a click on a heading. columns: key -> [name, class, what a row is sorted by]; sort: {by, down} or nothing yet. */
const inOrder=new Intl.Collator("en",{numeric:true,sensitivity:"base"}).compare;
const byDate=text=>String(text??"").replace(/^(..).(..).(.{4})$/,"$3$1$2");
const sortHeads=(columns,action)=>Object.entries(columns).map(([by,[name,cls]])=>h`<th scope="col" class="${cls}"><button type="button" class="sort" data-do="${action}" data-by="${by}">${name}${icon("open")}</button></th>`);
const nextSort=(sort,by,down=false)=>({by,down:sort&&sort.by===by?!sort.down:down});
function sortRows(rows,columns,sort){
  if(!sort)return rows; const of=columns[sort.by][2], way=sort.down?-1:1;
  return [...rows].sort((a,b)=>{ const x=of(a), y=of(b); return typeof x==="number"&&typeof y==="number"?way*(x-y):!x-!y||way*inOrder(x,y); });   // empty ones last
}
function markSorted(box,sort){ for(const button of $$(".sort",box))sort&&sort.by===button.dataset.by?button.parentElement.setAttribute("aria-sort",sort.down?"descending":"ascending"):button.parentElement.removeAttribute("aria-sort"); }
const accountName=l=>h`<span class="code">${l.code}</span>${l.name}`;
const source=(...reports)=>h`<p class="foot">From ${reports.filter(Boolean).map((r,i)=>`${i?" and ":""}${r.file}${r.sheet?`, tab ${r.sheet}`:""}`)}. ${reports[0].data.basis||reports[0].data.asOf}</p>`;
const usedBar=(share,over=share>1)=>h`<span class="bar"><i class="${over?"over":""}" style="width:${Math.max(0,Math.min(100,(share||0)*100)).toFixed(0)}%"></i></span>${pct(share,0)}`;
const need=kind=>h`<section class="card empty"><h2>${KINDS[kind].name} is missing</h2><p>This tab needs the ${KINDS[kind].where} report from ResMan.</p>${REPORT?"":h`<button type="button" class="btn" data-do="tab" data-tab="files">Go to Files</button>`}</section>`;

const LINE_NAMES={"TOTAL INCOME":"Total income","TOTAL EXPENSE":"Total expense","NET OPERATING INCOME":"NOI","TOTAL NON-OPERATING EXPENSE":"Total non-operating","NET INCOME":"Net income"};
const lineName=l=>LINE_NAMES[l.key]||l.name;
const sectionName=l=>l.name.replace(/^Total\s+/i,"");
const isIncome=l=>["TOTAL INCOME","NET OPERATING INCOME","NET INCOME"].includes(l.key)||/^[45]/.test(l.key);
/* Green helps net income, red hurts it. */
const tone=(l,variance)=>missing(variance)||Math.abs(variance)<0.5?"mut":(isIncome(l)?variance>0:variance<0)?"pos":"neg";

/* ---------- tables with account groups: closed until opened, or until a search finds something in them ---------- */
const isOpen=key=>page.open.has(key);
const groupRow=(key,name,rest)=>h`<tr class="grp"><th scope="row"><button type="button" class="tg" data-do="toggle" data-key="${key}" aria-expanded="${isOpen(key)}">${icon("right")}${name}</button></th>${rest}</tr>`;
/* Account lines up to a section's total form its group. A total of other totals, such as NOI, is a line of its own. */
function groupedRows(lines,{columns,row,figures,blank=()=>cell("")}){
  const out=[], endOfPart=["TOTAL INCOME","NET OPERATING INCOME"]; let accounts=[];
  const close=(key,name,rest)=>{ out.push(groupRow(key,name,rest),accounts.map(a=>h`<tr class="acc in" data-in="${key}"><th scope="row">${row.name?row.name(a):accountName(a)}</th>${figures(a,true)}${row.last?row.last(a):""}</tr>`)); accounts=[]; };
  lines.forEach((l,i)=>{
    if(!l.isTotal){ accounts.push(l); return; }
    const last=row.last?blank():"";
    if(accounts.length){ close(l.key,sectionName(l.code?l:{name:lineName(l)}),h`${figures(l)}${last}`); if(l.code)return; }
    out.push(h`<tr class="sum"><th scope="row">${lineName(l)}</th>${figures(l)}${last}</tr>`);
    if(endOfPart.includes(l.key)&&i<lines.length-1)out.push(separator(columns));
  });
  if(accounts.length)close("other","Other accounts",h`<td colspan="${columns-1}"></td>`);
  return h`${out}${nothingFound(columns,"account")}`;
}
const accountTools=()=>h`${search("Find an account")}<button type="button" class="btn sm" data-do="expand">Expand all</button>`;
/* A table over the whole screen: the card itself moves into a box there and back again, so everything in it keeps working. */
const fullTool=h`<button type="button" class="btn sm sq" data-do="full-table" aria-label="Full screen" data-hint="Full screen">${icon("full")}</button>`;
function fullTable(button){
  const open=button.closest("dialog"); if(open){ open.back(); return; }
  const card=button.closest(".card"), place=document.createElement("div"), box=document.createElement("dialog"), scroll=$(".scroll",card), sideways=scroll.scrollLeft;
  const face=(name,picture)=>{ button.setAttribute("aria-label",name); button.dataset.hint=name; put(button,icon(picture)); };
  clearMarks(); $(".frozen",card)?.remove(); place.style.height=card.offsetHeight+"px"; card.before(place);
  box.className="card full table"; box.setAttribute("aria-label",$("h2",card).textContent); box.append(card); document.body.append(box); face("Close full screen","close"); box.showModal(); scroll.scrollLeft=sideways; button.focus();
  box.back=()=>{ if(!box.isConnected)return; const at=scroll.scrollLeft; clearMarks(); hideTip(); face("Full screen","full"); if(place.isConnected)place.replaceWith(card); box.remove(); if(card.isConnected){ scroll.scrollLeft=at; button.focus({preventScroll:true}); freezeHeads(); } };
  box.addEventListener("cancel",e=>{ e.preventDefault(); box.back(); }); box.addEventListener("close",box.back);   // Escape: at once, so that the page is never seen without its table
}
/* Shows the rows that belong on screen: those of open groups, or those that match the search. */
function showRows(card){
  clearMarks();
  if($("#residents",card)){ drawResidents(); return; }
  const box=$(".search input",card), rows=$$("tbody tr",card); if(!rows.length)return;
  const q=box?box.value.trim().toLowerCase():"", found=new Set(); let hits=0;
  for(const tr of rows)if(tr.classList.contains("acc")){ const hit=!q||tr.textContent.toLowerCase().includes(q); if(hit){ hits++; found.add(tr.dataset.in); }
    tr.hidden=q?!hit:!!tr.dataset.in&&!isOpen(tr.dataset.in); }
  for(const tr of rows)if(!tr.classList.contains("acc")){ const toggle=$(".tg",tr); if(tr.classList.contains("none")){ tr.hidden=!q||hits>0; continue; }
    tr.hidden=!!q&&!(toggle&&found.has(toggle.dataset.key)); if(toggle)toggle.setAttribute("aria-expanded",!!q||isOpen(toggle.dataset.key)); }
  const all=$("[data-do=expand]",card); if(all){ const open=$$(".tg",card).every(b=>isOpen(b.dataset.key)); all.textContent=open?"Collapse all":"Expand all"; all.setAttribute("aria-expanded",open); }
  freezeHeads();
}

/* ---------- Summary ---------- */
function viewSummary({S,T,B,C,D,R,period}){
  if(!T)return need("t12");
  const now=T.byMonth.at(-1), before=T.byMonth.at(-2), months=T.months.map(shortMonth);
  const budget=key=>B&&B.L[key]?B.L[key].month.budget:null;
  const against=(v,key)=>budget(key)?[`${signedUsd(v-budget(key))} vs budget`,v<budget(key)?"neg":"pos"]:["No budget",""];
  const moved=before&&!missing(now.occupancy)&&!missing(before.occupancy)?now.occupancy-before.occupancy:null;
  const total=C&&C.has?C.total:null, yearly=total&&(total.ya||total.yb), used=total&&(total.ya?total.pctYA:total.pctY);
  const figures=strip([
    ["Economic occupancy",pct(now.occupancy),moved==null?"":`${moved<0?"-":"+"}${Math.abs(moved*100).toFixed(2)} pts from ${onlyMonth(T.months.at(-2))}`,moved<0?"neg":"pos",`Vacancy ${pct(now.vacancy,2)}`],
    ["NOI",usd(now.noi),...against(now.noi,"NET OPERATING INCOME"),`Expenses are ${pct(now.opex)} of income`],
    ["Net income",usd(now.ni),...against(now.ni,"NET INCOME"),`${usd(now.niAnn)} a year at this pace`],
    ["Return on equity",pct(now.roe,2),S.equity?"This month × 12":"No equity entered","",S.equity?`${T.quarter.label} ${pct(T.quarter.roe,2)}, 12 months ${pct(T.t12.roe,2)}`:""],
    D?["Delinquency",usd(D.totals.total),`${pct(D.pctRent)} of ${onlyMonth(period)} rent`,"",[plural(D.totals.count,"account"),snapshotDay(data.dq.data)].filter(Boolean).join(", ")]:["Delinquency","—","No Delinquency report"],
    total?["CapEx this year",usd(total.ytd),yearly?`${pct(used,0)} of yearly budget`:"No budget",used>1?"neg":"",
      total.yb?`${total.pb?"Without projects: b":"B"}udget to date ${usd(total.tr)}, ${pct(total.pctT,0)} used`:""]:["CapEx this year","—","No Cash Flow Statement"]]);
  const charts=h`<div class="two">
    ${chartCard("NOI","by month, with net income below",barChart({name:"NOI",labels:months,values:T.byMonth.map(m=>m.noi),under:[["Net income",T.byMonth.map(m=>kilo(m.ni))]]}))}
    ${chartCard("Economic occupancy","by month",occupancyChart({S,T,B}),occupancyLegend({S,T,B}))}</div>`;
  const compared=!B?"":h`<div class="two">${againstBudget(B,period)}${biggestDifferences(B,period)}</div>`;
  const checked=!T.checks.length&&(!D||D.ok)?h`<p class="mut">Checked: the months add up to ResMan's totals${D?", and the delinquency accounts match ResMan's total":""}.</p>`:"";
  return h`${figures}${charts}${compared}${R?returnsCard(R,S,R.rows):""}${checked}`;
}
function againstBudget(B,period){
  const lines=Object.keys(LINE_NAMES).map(k=>B.L[k]).filter(Boolean);
  const block=(l,b)=>b?h`${cell(money(b.actual))}${cell(money(b.budget))}${cell(money(b.variance),tone(l,b.variance))}`:h`<td colspan="3"></td>`;
  return section("Against budget","",scroller("Against budget",h`<table class="dense"><thead><tr class="band"><td></td><th scope="colgroup" colspan="3" class="r-Orlando">${onlyMonth(period).toUpperCase()}</th><th scope="colgroup" colspan="3" class="tot">YEAR TO DATE</th></tr>
    <tr><td></td>${["Actual","Budget","Variance","Actual","Budget","Variance"].map(t=>col(t))}</tr></thead>
    <tbody>${lines.map(l=>h`<tr class="${/^NET/.test(l.key)?"sum":""}"><th scope="row">${lineName(l)}</th>${block(l,l.month)}${block(l,l.ytd)}</tr>`)}</tbody></table>`));
}
function biggestDifferences(B,period){
  const row=l=>{ const {actual,budget,variance}=l.month, effect=isIncome(l)?variance:-variance;
    return h`<tr><th scope="row">${l.name}</th>${cell(isIncome(l)?"Income":"Expense","l mut")}${cells([actual,budget])}<td class="${effect>0?"pos":"neg"}" style="font-weight:600"><data value="${effect}">${signedUsd(effect)}</data></td></tr>`; };
  return section("Biggest differences",`${onlyMonth(period)} vs budget`,h`${scroller("Biggest differences",h`<table><thead><tr>${col("Account")}${col("Type","l")}${col("Actual")}${col("Budget")}${col("Difference")}</tr></thead><tbody>${B.biggest.filter(l=>Math.abs(l.month.variance)>=0.5).map(row)}</tbody></table>`)}
    <p class="foot">+ is good for net income, - is bad for it.</p>`);
}

/* ---------- T12 ---------- */
function viewT12({S,T,period}){
  if(!T)return need("t12");
  const pl=data.t12.data, months=T.months.map(shortMonth), columns=months.length+3, rentInside=S.combineRent&&pl.lines.some(l=>l.key==="4100-0001");
  const figures=(l,account)=>{ const v=T.vals[l.key]; return h`${v.slice(0,-1).map(x=>cell(money(x)))}${cell(account?ledgerValue(l.key,v.at(-1)):money(v.at(-1)))}${cell(money(sum(v)),"tot")}`; };
  const name=l=>h`${accountName(l)}${rentInside&&l.key==="4100-0010"?h` <span class="mut">with 4100-0001 Rent</span>`:""}`;
  const body=groupedRows(pl.lines.filter(l=>l.key in T.vals),{columns,figures,row:{name,last:l=>noteCell(l.key)}});
  const q=T.quarter, avg=T.avg5, change=T.mom, since=`Since ${onlyMonth(T.months.at(-2)||T.months.at(-1))}`, better=(v,good)=>Math.abs(v)<0.5?"":(v>0)===good?"pos":"neg";
  const ratio=(label,values,last,show=v=>pct(v,2))=>h`<tr><th scope="row">${label}</th>${values.map(v=>cell(show(v)))}${cell(show(last),"tot")}</tr>`;
  const heads=months.map(m=>col(m));
  return h`${section("Trailing 12 months","",h`${scroller("Trailing 12 months",h`<table class="dense"><thead><tr>${col("Account")}${heads}${col("12 months","tot")}${col(`${onlyMonth(period)} notes`,"l")}</tr></thead><tbody>${body}</tbody></table>`)}${source(data.t12,data.gl)}`,h`${accountTools()}${fullTool}`)}
    ${strip([["Payroll",usd(avg.payroll),"5-month average"],["Maintenance & repairs",usd(avg.rm),"5-month average"],["Total expense",usd(avg.te),"5-month average"],
      ["Repairs per unit",usd(avg.rmPerUnit),S.units?"Per year, 5-month average":"No units entered"],["12-month return on equity",pct(T.t12.roe,2),S.equity?`${pct(T.t12.roeExcel,2)} by the old workbook method`:"No equity entered"]])}
    ${strip([[`${q.label} net income`,usd(q.ni),`${usd(q.ann)} a year (× 4)`],[`${q.label} return on equity`,pct(q.roe,2),S.equity?"Quarter × 4":"No equity entered"],
      ["Income change",signedUsd(change.income),since,better(change.income,true)],["Expense change",signedUsd(change.expense),since,better(change.expense,false)],["Net income change",signedUsd(change.ni),since,better(change.ni,true)]])}
    ${section("Ratios",S.equity?`return on equity of ${usd(S.equity)}`:"",scroller("Ratios",h`<table><thead><tr><td></td>${heads}${col("12 months","tot")}</tr></thead><tbody>
      ${ratio("Vacancy",T.byMonth.map(m=>m.vacancy),T.t12.vacancy)}${ratio("Bad debt",T.byMonth.map(m=>m.badDebt),T.t12.badDebt)}${ratio("Expense ratio",T.byMonth.map(m=>m.opex),T.t12.opex)}
      ${ratio("Return on equity",T.byMonth.map(m=>m.roe),T.t12.roe)}${ratio("Net income × 12",T.byMonth.map(m=>m.niAnn),T.t12.ni,money)}</tbody></table>`))}`;
}

/* ---------- Budget vs. Actual ---------- */
function viewBudget({S,T,B,R}){
  if(!B)return need("bv");
  const bv=data.bv.data, month=periodFromLabel(bv.period);
  const block=(l,b,account,cls)=>b?h`${cell(account?ledgerValue(l.key,b.actual,[l.key]):money(b.actual),cls)}${cell(money(b.budget))}${cell(money(b.variance),tone(l,b.variance))}${cell(pct(b.var_pct),"mut")}`:h`<td colspan="4"></td>`;
  const body=groupedRows(bv.lines,{columns:9,row:{},figures:(l,account)=>h`${block(l,l.month,account)}${block(l,l.ytd,false,"split")}`});
  const heads=["Actual","Budget","Variance","%"], top=B.biggest[0];
  const table=h`<table><thead><tr class="band"><td></td><th scope="colgroup" colspan="4" class="r-Orlando">${(month?longMonth(month):bv.period).toUpperCase()}</th><th scope="colgroup" colspan="4" class="tot">YEAR TO DATE</th></tr>
    <tr>${col("Account")}${[...heads,...heads].map(t=>col(t))}</tr></thead><tbody>${body}</tbody></table>`;
  return h`${section("Budget vs. actual","",h`${scroller("Budget vs. actual",table)}${source(data.bv)}`,h`${accountTools()}${fullTool}`)}
    ${strip([["Economic occupancy",pct(B.occupancy),`Vacancy ${pct(B.vacancy,2)}`],["Vacancy loss",pct(B.vacEq,2),"Of equity, month × 12"],["Loss to lease",pct(B.ltlEq,2),"Of equity, month × 12"],
      ["Largest variance",top?usd(top.month.variance):"—",top?top.name:"",top?tone(top,top.month.variance):""]])}
    ${R?h`${returnsCard(R,S,[...R.rows,...averageRows(R,S)])}${windowsCard(R,S)}`:T?"":h`<p class="mut">Add the T12 to see the cash-on-cash return.</p>`}`;
}
const RETURN_NAMES=["Net income","After CapEx","After CapEx, principal and pref"];
function returnsCard(R,S,rows){
  const block=(b,i)=>b?h`${cell(money(b.m),i?"split":"")}${cell(money(b.ann))}<td style="font-weight:700;color:var(--ink)">${pct(b.roe,2)}</td>`:h`${cell("—",i?"mut split":"mut")}${cell("—","mut")}${cell("—","mut")}`;
  return section("Cash-on-cash return",S.equity?`yearly pace, on equity of ${usd(S.equity)}`:"no equity entered",h`${scroller("Cash-on-cash return",h`<table><thead>
    <tr class="band"><td></td><th scope="colgroup" colspan="3" class="r-Orlando">ACTUAL</th><th scope="colgroup" colspan="3" class="r-Jacksonville">BUDGET</th><th scope="colgroup" colspan="3" class="r-Tampa">INVESTOR</th></tr>
    <tr><td></td>${[0,1,2].map(i=>h`${col("Month",i?"split":"")}${col("× 12")}${col("Return")}`)}</tr></thead>
    <tbody>${rows.map((r,i)=>h`<tr><th scope="row">${RETURN_NAMES[i]||r.label}</th>${[r.a,r.o,r.i].map(block)}</tr>${remark(r.remark,10)}`)}</tbody></table>`)}
    <p class="foot">${longMonth(R.period)}: CapEx ${usd(R.cx)}, pref ${R.pref?usd(R.pref,true):"none"}. ${R.rows[1].o||R.rows[1].i?"Budget net income is from the Budget Variance, the other budget and investor figures are from the yearly projections.":"The other budget and investor figures need the yearly projections, which are not entered."}</p>`);
}
const remark=(text,columns)=>text?h`<tr class="remark"><th scope="row" colspan="${columns}"><span>${text}</span></th></tr>`:"";
/* The quarter and the year so far as an average month, to compare with the rows above. */
function averageRows(R,S){
  const months=+R.period.slice(5), avg=(total,n)=>total==null?null:{m:total/n,ann:total/n*12,roe:S.equity?total/n*12/S.equity:null};
  return [{label:`${R.qLabel}, average month`,a:avg(R.qA.cf,3),o:avg(R.qOps,3),i:avg(R.qInv,3),remark:R.gap},
    {label:"Year to date, average month",a:avg(R.ytdA.cf,months),o:R.ytdB?avg(R.ytdB.cf,months):null,i:null}];
}
function windowsCard(R,S){
  const row=(name,w)=>h`<tr><th scope="row">${name}</th>${w?h`${cells([w.inc,w.exp,w.ni,w.pr,w.cf])}${cell(pct(w.coc,2),"tot")}`:h`<td colspan="6" class="mut">—</td>`}</tr>`;
  const planned=(name,cash)=>h`<tr><th scope="row">${name}</th>${[0,1,2,3].map(()=>cell(""))}${cell(money(cash))}${cell(cash!=null&&S.equity?pct(cash*4/S.equity,2):"—","tot")}</tr>`;
  return section(`Year to date and ${R.qLabel}`,"",h`${scroller("Year to date and latest quarter",h`<table><thead><tr><td></td>${["Income","Expense and CapEx","Net income","Principal","Cash flow"].map(t=>col(t))}${col("Return a year","tot")}</tr></thead><tbody>
    ${row("Year to date, actual",R.ytdA)}${row("Year to date, budget",R.ytdB)}${row(`${R.qLabel}, actual`,R.qA)}${remark(R.gap,7)}${planned(`${R.qLabel}, budget`,R.qOps)}${planned(`${R.qLabel}, investor`,R.qInv)}</tbody></table>`)}
    <p class="foot">Expense includes non-operating expense and CapEx.</p>`);
}

/* ---------- Cash Flow ---------- */
function viewCash(all){ return data.cfs?h`${viewStatement(all)}`:all.C&&all.C.has?viewCapexTab(all):need("cfs"); }
const isInvesting=l=>l.kind==="line"&&/^INVESTING/i.test(l.section||"")&&!!l.code;
const STATEMENT_NAMES={"TOTAL OPERATING ACTIVITIES":"Operating activities","TOTAL INVESTING ACTIVITIES":"Investing activities","TOTAL FINANCING ACTIVITIES":"Financing activities","NET CASH INCREASE":"Net change in cash",
  "Net Income":"Net income","Beginning Cash Balance":"Beginning cash","Ending Cash Balance":"Ending cash"};
const statementName=l=>l.code?l.name:STATEMENT_NAMES[l.label]||l.label;
function viewStatement({S,C,capexNames,period}){
  const cf=data.cfs.data, find=label=>cf.lines.find(l=>l.label.toUpperCase()===label)||{month:null,ytd:null}, year=l=>`${usd(l.ytd)} this year`;
  const net=find("NET INCOME"), op=cf.lines.find(l=>/^TOTAL OPERATING ACTIVITIES/.test(l.label))||{month:null,ytd:null}, paid=find("TOTAL FINANCING ACTIVITIES"), change=find("NET CASH INCREASE");
  const t=C.total, budgeted=t.ya||t.yb, used=t.ya?t.pctTA:t.pctT;
  return h`${strip([["Operating cash flow",usd(op.month),year(op),"",`Net income ${usd(net.month)}`],
      ["CapEx",usd(t.thisMonth),`${usd(t.ytd)} this year`,"",budgeted?h`<span class="${used>1?"neg":""}">${pct(used,0)} of budget to date${t.pb?" with projects":""}</span>`:"No CapEx budget"],
      ["Distributions",usd(paid.month),year(paid)],["Net change in cash",usd(change.month),year(change)],
      ["Ending cash",usd(find("ENDING CASH BALANCE").month),`${usd(find("BEGINNING CASH BALANCE").month)} at the start`]])}
    ${capexCard({S,C,capexNames,period},cf)}${statementCard(cf,C,period)}${capexByMonth(C)}`;
}
/* Every investing account: those in the statement, in the budget file and in the chart of accounts. */
function capexCard({S,C,capexNames,period},cf){
  const inFile=Object.fromEntries(cf.lines.filter(isInvesting).map(l=>[l.code,l])), t=C.total;
  const codes=[...new Set([...Object.keys(inFile),...Object.keys(S.capexBudget||{}),...Object.keys(capexNames).filter(c=>/^1750/.test(c))])].sort();
  const budget=(yearly,toDate,share)=>yearly?h`${cell(money(yearly))}${cell(money(toDate))}<td class="l gap ${share>1?"neg":""}">${usedBar(share)}</td>`:h`${cell("—","mut")}${cell("—","mut")}${cell("No budget","l gap mut")}`;
  const row=code=>{ const l=inFile[code], c=C.cats.find(x=>x.code===code)||{yb:0}, quiet=!l||(!l.month&&!l.ytd);
    return h`<tr class="acc"><th scope="row" class="${quiet?"mut":""}">${accountName({code,name:(l&&l.name)||capexNames[code]||""})}</th>${cell(ledgerValue(code,l?-l.month:0),quiet?"mut":"")}${cell(money(l?-l.ytd:0),quiet?"mut":"")}${budget(c.yb,c.tr,c.pctY)}${noteCell(code)}</tr>`; };
  const projects=Object.entries(C.projects||{});
  const body=h`${codes.map(row)}<tr class="sum"><th scope="row">Total CapEx</th>${cells([t.thisMonth,t.ytd])}${budget(t.yb,t.tr,t.pctY)}<td></td></tr>
    ${projects.map(([name,v])=>h`<tr><th scope="row">Project ${name}</th><td></td><td></td>${cells([v,v/12*C.pm])}<td></td><td></td></tr>`)}
    ${projects.length?h`<tr class="sum"><th scope="row">Total with projects</th>${cells([t.thisMonth,t.ytd])}${budget(t.ya,t.ta,t.pctYA)}<td></td></tr>`:""}${nothingFound(7,"account")}`;
  return section("CapEx against budget","",scroller("CapEx against budget",h`<table><thead><tr>${col("Account")}${col(onlyMonth(period))}${col("Year to date")}${col("Yearly budget")}${col("Budget to date")}${col("Used","l gap")}${col(`${onlyMonth(period)} notes`,"l")}</tr></thead><tbody>${body}</tbody></table>`),search("Find an account"));
}
function statementCard(cf,C,period){
  const out=[]; let group=null, capexShown=false;
  const row=(l,cls="")=>h`<tr class="${cls}"><th scope="row">${l.code?accountName(l):statementName(l)}</th>${cell(l.code?ledgerValue(l.key,l.month):money(l.month))}${cell(money(l.ytd))}${noteCell(l.key)}</tr>`;
  const close=total=>{ const key="cf:"+group.label; if(!group.lines.length){ if(total)out.push(row(total)); group=null; return; }
    out.push(groupRow(key,group.label,total?h`${cells([total.month,total.ytd])}${noteCell(total.key)}`:h`<td></td><td></td><td></td>`),
      group.lines.map(l=>h`<tr class="acc in" data-in="${key}"><th scope="row">${l.code?accountName(l):statementName(l)}</th>${cell(ledgerValue(l.key,l.month))}${cell(money(l.ytd))}${noteCell(l.key)}</tr>`)); group=null; };
  for(const l of cf.lines){
    if(isInvesting(l)){ if(!capexShown)out.push(h`<tr><th scope="row">CapEx, all accounts above</th>${cells([-C.total.thisMonth,-C.total.ytd])}<td></td></tr>`); capexShown=true; continue; }
    if(l.kind==="section"){ if(group)close(); if(out.length)out.push(separator(4)); continue; }
    if(l.kind==="sub"){ if(group)close(); group={label:l.label,lines:[]}; continue; }
    if(group){ if(l.kind==="line"){ group.lines.push(l); continue; } if(l.kind==="total"){ close(l); continue; } close(); }
    if(/^NET CASH INCREASE/i.test(l.label))out.push(separator(4));
    out.push(row(l,l.kind!=="line"||/^Ending Cash/i.test(l.label)?"sum":l.code?"acc":""));
  }
  if(group)close();
  return section("Cash flow statement","",h`${scroller("Cash flow statement",h`<table><thead><tr><td></td>${col(onlyMonth(period))}${col("Year to date")}${col(`${onlyMonth(period)} notes`,"l")}</tr></thead><tbody>${out}${nothingFound(4,"account")}</tbody></table>`)}${source(data.cfs,data.gl)}`,accountTools());
}
function capexByMonth(C){
  if(C.total.months.filter(v=>v!=null).length<2)return "";
  const months=C.total.months.map((_,i)=>onlyMonth(ym(C.year,i+1)).slice(0,3)), rows=C.cats.filter(c=>c.ytd||c.months.some(Boolean));
  const spent=c=>c.months.map((v,i)=>v==null&&C.total.months[i]!=null?0:v);   // a statement leaves out accounts without activity
  return section("CapEx by month",C.year,h`${scroller("CapEx by month",h`<table><thead><tr>${col("Account")}${months.map(m=>col(m))}${col("Year to date","tot")}</tr></thead><tbody>
    ${rows.map(c=>h`<tr><th scope="row">${accountName(c)}</th>${cells(spent(c))}${cell(money(c.ytd),"tot")}</tr>`)}
    <tr class="sum"><th scope="row">Total CapEx</th>${cells(C.total.months)}${cell(money(C.total.ytd))}</tr></tbody></table>`)}
    <p class="foot">Months with a long dash have no Cash Flow Statement here yet.</p>`);
}
/* A T12 workbook's CashFlow tab, for a month without a Cash Flow Statement (stand-alone page only). */
function viewCapexTab({C,period}){
  const t=C.total, months=t.months.map((_,i)=>onlyMonth(ym(C.year,i+1)).slice(0,3));
  const row=(c,name,cls)=>h`<tr class="${cls}"><th scope="row">${name}</th>${cells(c.months)}${cells([c.ytd,c.tr,c.yb])}<td class="l gap">${c.yb?usedBar(c.pctY):"No budget"}</td></tr>`;
  return h`${strip([["CapEx this month",usd(t.thisMonth),longMonth(period)],["CapEx this year",usd(t.ytd),plural(C.pm,"month")],["Budget to date",usd(t.tr),`${pct(t.pctT,0)} used`,t.pctT>1?"neg":""],["Yearly budget",usd(t.yb),`${pct(t.pctY,0)} used`,t.pctY>1?"neg":""]])}
    ${section("CapEx by account",C.year,h`${scroller("CapEx by account",h`<table><thead><tr>${col("Account")}${months.map(m=>col(m))}${col("Year to date")}${col("Budget to date")}${col("Yearly budget")}${col("Used","l gap")}</tr></thead>
      <tbody>${C.cats.map(c=>row(c,accountName(c),"acc"))}${row(t,"Total CapEx","sum")}${nothingFound(months.length+5,"account")}</tbody></table>`)}<p class="foot">From ${data.capex.file}, tab ${data.capex.sheet||"CashFlow"}.</p>`,search("Find an account"))}`;
}

/* ---------- Delinquency ---------- */
const STATUS_CHIPS={"Current":"good","Pending Renewal":"info","Notice to Vacate":"warn","Under Eviction":"bad"};
const RESIDENT_GROUPS=["Current residents","Under eviction","Former residents","Other"];
/* The steps of the Delinquency dashboard, each from this figure on. */
const OWED=[[0,"Up to $100"],[100,"$100 to $500"],[500,"$500 to $1,000"],[1000,"$1,000 to $2,500"],[2500,"$2,500 to $5,000"],[5000,"$5,000 or more"]];
const LATE=[[0,"Never late"],[1,"Late 1 or 2 times"],[3,"Late 3 to 5 times"],[6,"Late 6 to 10 times"],[11,"Late 11 to 20 times"],[21,"Late 21 times or more"]];
const stepOf=(steps,v)=>(steps.findLast(([from])=>v>=from)||steps[0])[0];
const statusOf=r=>r.status||"No status", groupOf=r=>GROUP[r.status]||"Other";
const RESIDENT_COLUMNS={unit:["Unit","",r=>r.unit],resident:["Resident","l",r=>r.resident],status:["Status","l",statusOf],total:["Owed","",r=>r.total],previous_balance:["Owed before","",r=>r.previous_balance],
  net_change:["Change","",r=>r.net_change],times_late:["Times late","",r=>r.times_late],lease_end:["Lease end","",r=>byDate(r.lease_end)],move_out:["Move out","",r=>byDate(r.move_out)]};
/* One line, whatever it holds: a long text ends in dots and shows in full on hover. */
const cut=text=>text?h`<div class="cut" tabindex="0" data-tip="${text}">${text}</div>`:"";
function residentRows(groups,together){
  const sums=(name,rows,cls)=>h`<tr class="${cls}"><th scope="row" colspan="2">${name} <span class="mut">${name==="All accounts"?rows.length:plural(rows.length,"account")}</span></th><td></td>${cells(["total","previous_balance","net_change"].map(k=>sum(rows.map(r=>r[k]))))}<td colspan="4"></td></tr>`;
  const resident=r=>h`<tr class="acc"><th scope="row" class="key">${r.unit}</th><td class="l">${cut(r.resident)}</td><td class="l"><span class="chip ${STATUS_CHIPS[r.status]||"off"}">${statusOf(r)}</span></td>
    <td class="tot">${money(r.total)}</td>${cells([r.previous_balance,r.net_change])}${cell(r.times_late)}${cell(r.lease_end)}${cell(r.move_out)}<td class="l gap rest" data-tip="${r.notes||""}"><div class="two-lines" ${r.notes?h`tabindex="0"`:""}>${r.notes}</div></td></tr>`;
  return groups.length?h`${groups.map(([name,rows])=>h`${sums(name,rows,"grp")}${rows.map(resident)}`)}${separator(10)}${sums(together,groups.flatMap(([,rows])=>rows),"sum")}`
    :h`<tr class="none"><th scope="row" colspan="10">No account matches.</th></tr>`;
}
/* Drawn with everyone in it, as the PDF needs it. drawResidents() then narrows it on the page. */
function viewDelinquency({D,period}){
  if(!D)return need("dq");
  const d=data.dq.data, t=D.totals, groups=RESIDENT_GROUPS.filter(g=>D.groups[g]), order=Object.keys(GROUP);
  const statuses=groups.map(g=>[g,[...new Set(D.groups[g].rows.map(statusOf))].sort((a,b)=>order.indexOf(a)-order.indexOf(b)).map(s=>[s,s])]);
  const steps=(all,of)=>[["",all.filter(([from])=>d.residents.some(r=>stepOf(all,of(r))===from))]];
  const table=h`<table class="narrow residents"><thead><tr>${sortHeads(RESIDENT_COLUMNS,"sort-residents")}${col("Notes","l gap")}</tr></thead><tbody id="residents">${residentRows(groups.map(g=>[g,D.groups[g].rows]),"All accounts")}</tbody></table>`;
  return h`${strip([["Total owed",usd(t.total),`${pct(D.pctRent)} of ${onlyMonth(period)} rent`,"",`${plural(t.count,"account")}, ${usd(D.avg)} on average`],...groups.map(g=>[g,usd(D.groups[g].total),plural(D.groups[g].count,"account")])])}
    ${section("Accounts",[t.count,snapshotDay(d)].filter(Boolean).join(", "),h`<div class="acts fil">${multi("status","Status",statuses)}${multi("owed","Amount owed",steps(OWED,r=>r.total))}
        ${multi("late","Times late",steps(LATE,r=>r.times_late))}<button type="button" class="link" id="clear-residents" data-do="clear-residents" hidden>Clear all</button></div>
      ${scroller("Accounts",table)}<p class="foot">From ${data.dq.file}${data.dq.sheet?`, tab ${data.dq.sheet}`:""}. ${d.asOf}. ${d.printed?`${d.printed}. `:""}${D.ok&&d.footer?"The accounts match ResMan's total.":""}</p>`,search("Find a unit or resident"))}`;
}
/* A filter of several choices, as on the Daily Report pages. groups: [name, [[value, text], ...]]; a named group of more than one gets a box for all of it. */
const chosen=key=>page.residents[key]??=new Set();
function multi(key,name,groups){
  const box=([value,text],inside)=>h`<label class="${inside?"in":""}"><input type="checkbox" value="${value}" data-filter="${key}" ${chosen(key).has(String(value))?h`checked`:""}>${text}</label>`;
  return h`<div class="multi"><button type="button" class="multi-open" id="d-${key}" popovertarget="d-${key}-list">${name}<span class="count" ${chosen(key).size?"":h`hidden`}>${chosen(key).size}</span>${icon("open")}</button>
    <div class="multi-list" id="d-${key}-list" popover role="group" aria-label="${name}"><div class="multi-all"><button type="button" data-do="multi-all" data-key="${key}">All</button><button type="button" data-do="multi-none" data-key="${key}">None</button></div>
    ${groups.map(([group,options])=>group&&options.length>1?h`<div><label><input type="checkbox" data-filter="${key}" data-whole>${group}</label>${options.map(o=>box(o,true))}</div>`:options.map(o=>box(o)))}</div></div>`;
}
/* Boxes, badge and table follow what is chosen. */
function choicesChanged(){
  for(const box of $$("[data-filter]:not([data-whole])"))box.checked=chosen(box.dataset.filter).has(box.value);
  for(const whole of $$("[data-whole]")){ const inside=$$(".in input",whole.closest("div")), on=inside.filter(b=>b.checked).length; whole.checked=on===inside.length; whole.indeterminate=on>0&&!whole.checked; }
  for(const key of ["status","owed","late"]){ const badge=$(`#d-${key} .count`); badge.textContent=chosen(key).size; badge.hidden=!chosen(key).size; }
}
document.addEventListener("change",e=>{
  const {filter,whole}=e.target.dataset; if(!filter)return;
  for(const box of whole==null?[e.target]:$$(".in input",e.target.closest("div")))e.target.checked?chosen(filter).add(box.value):chosen(filter).delete(box.value);
  drawResidents();
});
/* Below its button, or above it where there is more room. */
document.addEventListener("beforetoggle",e=>{
  const list=e.target; if(e.newState!=="open"||!list.matches(".multi-list"))return;
  const at=list.previousElementSibling.getBoundingClientRect(), below=innerHeight-at.bottom-18, above=at.top-18, up=below<220&&above>below;
  Object.assign(list.style,{left:Math.max(12,Math.min(at.left,innerWidth-292))+scrollX+"px",top:up?"auto":at.bottom+6+scrollY+"px",bottom:up?document.documentElement.clientHeight-at.top-scrollY+6+"px":"auto",maxHeight:Math.min(420,up?above:Math.max(180,below))+"px"});
},true);
function drawResidents(){
  const {D}=ctx, {sort}=page.residents, card=$("#residents").closest(".card"), q=$(".search input",card).value.trim().toLowerCase(), passes=(key,value)=>!chosen(key).size||chosen(key).has(String(value));
  const isWanted=r=>passes("status",statusOf(r))&&passes("owed",stepOf(OWED,r.total))&&passes("late",stepOf(LATE,r.times_late))
    &&(!q||[r.unit,r.resident,statusOf(r),r.notes].join(" ").toLowerCase().includes(q));
  const groups=RESIDENT_GROUPS.filter(g=>D.groups[g]).map(g=>[g,sortRows(D.groups[g].rows.filter(isWanted),RESIDENT_COLUMNS,sort)]).filter(([,rows])=>rows.length);
  const count=sum(groups.map(([,rows])=>rows.length)), narrowed=count<D.totals.count; choicesChanged();
  put($("#residents"),residentRows(groups,narrowed?"Shown":"All accounts")); markSorted(card,sort);
  $("h2 span",card).textContent=[narrowed?`${count} of ${D.totals.count}`:count,snapshotDay(data.dq.data)].filter(Boolean).join(", ");
  $("#clear-residents").hidden=!q&&!["status","owed","late"].some(key=>chosen(key).size); clearMarks(); freezeHeads();
}


/* ---------- tips: chart months and notes ---------- */
const HAS_TIP="[data-tip]:not([data-tip='']),[data-ledger],.note:not(.add),.sized tbody th";
/* Beside the pointer: to its right, or to its left where the right side has no room. */
function showTip(el,x,y){
  const tip=$("#tip"); if(el.matches(".cut,th")&&el.scrollWidth<=el.clientWidth){ hideTip(); return; }   // all of it can be read already
  if(tip.source!==el){ hideTip(); tip.source=el; const text=el.dataset.tip||(el.matches("th")?el.textContent:noteTip(el.dataset.key)), [month,...figures]=text.split("\n");
    put(tip,el.matches(".hit")?h`<strong>${month}</strong>\n${figures.join("\n")}`:el.dataset.key?noteWords(text):text); tip.showPopover(); }   // shown anew, it is above an open full screen
  const wide=tip.offsetWidth, tall=tip.offsetHeight, right=x+14;
  tip.style.left=Math.max(8,right+wide+8<=innerWidth?right:x-14-wide)+"px";
  tip.style.top=(y-tall-10>8?y-tall-10:Math.min(y+18,Math.max(8,innerHeight-tall-8)))+"px";
}
function hideTip(){ const tip=$("#tip"); if(tip.source)tip.hidePopover(); tip.source=null; }

/* ---------- menus ---------- */
function closeMenus(except){ for(const pop of $$(".pop"))if(pop!==except&&!pop.hidden){ const button=pop.previousElementSibling; if(pop.contains(document.activeElement))button.focus(); pop.hidden=true; button.setAttribute("aria-expanded","false"); } }
const menuButton=(id,text,i,cls="")=>h`<button type="button" class="btn ${cls}" id="${id}" data-do="menu" aria-expanded="false">${icon(i)}${text}</button>`;

/* ---------- events: a click on something with data-do runs the action of that name ---------- */
const ACTIONS={
  tab:el=>selectTab(el.dataset.tab),
  theme:switchTheme,
  hush:()=>say(""),
  toggle(el){ const key=el.dataset.key; isOpen(key)?page.open.delete(key):page.open.add(key); showRows(el.closest(".card")); },
  expand(el){ const card=el.closest(".card"), keys=$$(".tg",card).map(b=>b.dataset.key), all=keys.every(isOpen); keys.forEach(k=>all?page.open.delete(k):page.open.add(k)); showRows(card); },
  menu(el){ const pop=el.nextElementSibling, opening=pop.hidden; closeMenus(); if(!opening)return; if(el.id==="mark-final")drawFinal();
    pop.hidden=false; el.setAttribute("aria-expanded","true"); $("input:not(:disabled),button:not(:disabled)",pop)?.focus(); },
  full:el=>openFullScreen(el.closest(".card")),
  "full-table":fullTable,
  "sort-residents"({dataset:{by}}){ page.residents.sort=nextSort(page.residents.sort,by,["total","previous_balance","net_change","times_late"].includes(by)); drawResidents(); },
  "clear-residents"(el){ const {sort}=page.residents; page.residents={sort}; $(".search input",el.closest(".card")).value=""; drawResidents(); $("#d-status").focus(); },
  "multi-all"(el){ for(const box of $$("[value]",el.closest(".multi-list")))chosen(el.dataset.key).add(box.value); drawResidents(); },
  "multi-none"(el){ chosen(el.dataset.key).clear(); drawResidents(); },
};
document.addEventListener("click",e=>{
  const el=e.target.closest("[data-do]"), pop=e.target.closest(".pw");
  if(!pop&&!page.finalizing&&!e.target.closest("dialog"))closeMenus();
  if(el&&ACTIONS[el.dataset.do])ACTIONS[el.dataset.do](el,e);
});
document.addEventListener("input",e=>{ if(e.target.closest(".search"))showRows(e.target.closest(".card")); });
document.addEventListener("keydown",e=>{
  if(e.key!=="Escape"||e.defaultPrevented||$("dialog[open]"))return;   // an open dialog closes itself
  hideTip();
  if($$(".pop").some(p=>!p.hidden)){ if(!page.finalizing)closeMenus(); } else closeAccount();
});
document.addEventListener("focusin",e=>{ const pop=$$(".pop").find(p=>!p.hidden); if(pop&&!page.finalizing&&!pop.parentElement.contains(e.target)&&!e.target.closest("dialog"))closeMenus();
  const el=e.target.closest(HAS_TIP); if(el&&tabbed){ const r=el.getBoundingClientRect(); showTip(el,r.left,r.top); } });
document.addEventListener("focusout",hideTip);
document.addEventListener("mousemove",e=>{ const el=e.target.closest&&e.target.closest(HAS_TIP); if(el)showTip(el,e.clientX,e.clientY); else if($("#tip"))hideTip(); });
document.addEventListener("scroll",()=>hideTip(),{passive:true,capture:true});

/* ---------- start ---------- */
document.addEventListener("DOMContentLoaded",async()=>{
  const read=id=>JSON.parse($("#"+id).textContent);
  REPORT=read("report-state"); const embedded=read("embedded-data");
  SERVED=/^https?:$/.test(location.protocol)&&location.pathname.startsWith("/api/monthly_report");
  const wanted=location.hash.slice(1);
  if(REPORT){
    appSettings=buildSettings(REPORT); loadAppReports(embedded?embedded.workbooks:[]);
    if(TABS.some(([key])=>key===wanted))page.tab=wanted;
    render();
  } else await startStandAlone(embedded,wanted);
});
