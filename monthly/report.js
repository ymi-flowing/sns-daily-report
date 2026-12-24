/* The report page: frame, formatting and the five tabs with tables.
   build_report.py puts engine.js, this file and the other report-*.js files into the report, in that order.
   Charts are in report-charts.js, notes in report-notes.js, everything that talks to the app in
   report-server.js, Excel and PDF in report-export.js, the stand-alone page in report-files.js. */

/* ---------- light or dark, set before anything is drawn ---------- */
const THEME_KEY="monthly-theme";
const setTheme=dark=>document.documentElement.classList.toggle("dark",dark);
try{ setTheme(localStorage.getItem(THEME_KEY)==="dark"); }catch(_){ /* storage is blocked: stay light */ }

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
  full:"M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5", close:"M6 6l12 12M18 6L6 18",
  lock:"M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z",
  file:"M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h6l6 6v10a2 2 0 01-2 2z"};
const icon=name=>h`<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[name]}"/></svg>`;

/* ---------- formatting ---------- */
const WHOLE=new Intl.NumberFormat("en-US",{maximumFractionDigits:0}), CENTS=new Intl.NumberFormat("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
const missing=v=>v==null||!isFinite(v);
/* In tables: negatives in parentheses, a short dash for zero. */
function money(v,cents){ if(missing(v))return "—"; const a=Math.abs(v); if(a<0.005)return "–"; const s=(cents?CENTS:WHOLE).format(a); return v<0?`(${s})`:s; }
function usd(v,cents){ if(missing(v))return "—"; const s=(cents?CENTS:WHOLE).format(Math.abs(v)); return (v<0&&/[1-9]/.test(s)?"−$":"$")+s; }
const signedUsd=v=>v<0?usd(v):"+"+usd(v);
function pct(v,digits=1){ if(missing(v))return "—"; const s=(Math.abs(v)*100).toFixed(digits); return (v<0&&/[1-9]/.test(s)?"−":"")+s+"%"; }
/* For charts: $237K, $1.2M */
function kilo(v){ const a=Math.abs(v), s=a>=1e6?(a/1e6).toFixed(a>=1e7?0:1)+"M":a>=1e3?(a/1e3).toFixed(0)+"K":String(Math.round(a)); return (v<0?"−$":"$")+s; }
const onlyMonth=m=>FULL_MON[+m.slice(5)-1].replace(/^./,c=>c.toUpperCase());   // "2026-09" -> "September"
const longMonth=m=>`${onlyMonth(m)} ${m.slice(0,4)}`;
const shortMonth=m=>`${MON[+m.slice(5)-1]} ${m.slice(2,4)}`;
/* The Delinquency is a snapshot of the day ResMan printed it, often later than the report's month. Without that line, the month it names. */
function snapshotDay(d){
  const [,m,day,year]=String(d.printed).match(/(\d{1,2})\/(\d{1,2})\/(\d{4})/)||[], month=periodFromLabel(d.asOf);
  return MON[m-1]?`as of ${MON[m-1]} ${+day}, ${year}`:month?`as of ${longMonth(month)}`:"";
}
const plural=(n,word)=>`${n} ${word}${n===1?"":"s"}`;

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
const page={tab:"summary",open:new Set(),finalizing:false,outdated:false,leaving:false};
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
const sentence=text=>/[.!?…]\s*$/.test(text)?text:text+".";
const warnings=()=>[...(REPORT?reportWarnings(REPORT):[]),...dataWarnings()].map(sentence);

/* ---------- frame ---------- */
const versionName=v=>"v"+String(v).replace(/^v/i,"");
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
    <button type="button" class="btn sq" id="theme" data-do="theme" aria-label="Switch light or dark" title="Light or dark">${icon("moon")}</button>`);
  if(!REPORT)say(files.example?"This is a made-up example. Add your own files in the Files tab.":"");
  const list=ctx?warnings():[]; $("#warnings").hidden=!list.length;
  put($("#warnings"),h`${icon("alert")}<ul>${list.map(w=>h`<li>${w}</li>`)}</ul>`);
}
const tabList=()=>REPORT?TABS:[...TABS,["files","Files","file"]];
const VIEWS={summary:viewSummary,t12:viewT12,bva:viewBudget,cash:viewCash,del:viewDelinquency,charts:viewCharts,files:viewFiles};
const EMPTY=()=>h`<section class="card empty"><h2>No reports yet</h2><p>Add your ResMan files to see the report.</p><button type="button" class="btn" data-do="tab" data-tab="files">Go to Files</button></section>`;
function drawView(){
  for(const b of $$("#tabs button"))b.dataset.tab===page.tab?b.setAttribute("aria-current","page"):b.removeAttribute("aria-current");
  hideTip();
  put($("#view"),ctx||page.tab==="files"?VIEWS[page.tab](ctx):EMPTY());
  for(const card of $$("#view .card"))showRows(card);
  if(page.tab==="files")filesDrawn();
}
function render(){ ctx=compute(); drawFrame(); drawView(); }
function selectTab(tab){
  if(!tabList().some(([key])=>key===tab))return;
  page.tab=tab; closeSide(); drawView(); scrollTo(0,0); keepTab(tab);
  $(`#tabs [data-tab="${tab}"]`).scrollIntoView({block:"nearest",inline:"nearest"});
}
/* The address remembers the tab, so a reload comes back to it. */
function keepTab(tab){ try{ history.replaceState(null,"","#"+tab); }catch(_){ /* not possible for some local files */ } if(!REPORT)store("roicap-tab",tab); }
function say(text,bad){ const box=$("#message"); box.hidden=!text; box.classList.toggle("bad",!!bad); put(box,h`${bad?icon("alert"):""}<div class="grow">${text}</div><button type="button" class="link" data-do="hush">Close</button>`); }

/* ---------- shared pieces ---------- */
const section=(title,sub,body,tools)=>h`<section class="card clip"><div class="head"><h2 class="grow">${title}${sub?h` <span>${sub}</span>`:""}</h2>${tools}</div>${body}</section>`;
const scroller=(label,table)=>h`<div class="scroll" tabindex="0" role="region" aria-label="${label}">${table}</div>`;
/* Figures in a row: label, value, one line that says how it compares, one line of background. */
const strip=items=>h`<section class="card clip"><dl class="strip" style="--n:${items.length}">${items.map(([label,value,detail,tone,more])=>
  h`<div><dt>${label}</dt><dd class="v">${value}</dd>${detail?h`<dd class="${tone||""}">${detail}</dd>`:""}${more?h`<dd class="more">${more}</dd>`:""}</div>`)}</dl></section>`;
const col=(text,cls="")=>h`<th scope="col" class="${cls}">${text}</th>`;
const cell=(text,cls="")=>h`<td class="${cls}">${text}</td>`;
const cells=values=>values.map(v=>cell(money(v)));
const separator=columns=>h`<tr class="sep"><td colspan="${columns}"></td></tr>`;
const search=what=>h`<label class="search">${icon("find")}<input type="search" placeholder="${what}" aria-label="${what}"></label>`;
const nothingFound=(columns,what)=>h`<tr class="none" hidden><th scope="row" colspan="${columns}">No ${what} matches.</th></tr>`;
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
/* Shows the rows that belong on screen: those of open groups, or those that match the search. */
function showRows(card){
  const box=$(".search input",card), rows=$$("tbody tr",card); if(!rows.length)return;
  const q=box?box.value.trim().toLowerCase():"", found=new Set(); let hits=0;
  for(const tr of rows)if(tr.classList.contains("acc")){ const hit=!q||tr.textContent.toLowerCase().includes(q); if(hit){ hits++; found.add(tr.dataset.in); }
    tr.hidden=q?!hit:!!tr.dataset.in&&!isOpen(tr.dataset.in); }
  for(const tr of rows)if(!tr.classList.contains("acc")){ const toggle=$(".tg",tr); if(tr.classList.contains("none")){ tr.hidden=!q||hits>0; continue; }
    tr.hidden=!!q&&!(toggle&&found.has(toggle.dataset.key)); if(toggle)toggle.setAttribute("aria-expanded",!!q||isOpen(toggle.dataset.key)); }
  const all=$("[data-do=expand]",card); if(all){ const open=$$(".tg",card).every(b=>isOpen(b.dataset.key)); all.textContent=open?"Collapse all":"Expand all"; all.setAttribute("aria-expanded",open); }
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
    ["Economic occupancy",pct(now.occupancy),moved==null?"":`${moved<0?"−":"+"}${Math.abs(moved*100).toFixed(2)} pts from ${onlyMonth(T.months.at(-2))}`,moved<0?"neg":"pos",`Vacancy ${pct(now.vacancy,2)}`],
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
  return section("Against budget","",scroller("Against budget",h`<table><thead><tr class="band"><td></td><th scope="colgroup" colspan="3" class="r-Orlando">${onlyMonth(period).toUpperCase()}</th><th scope="colgroup" colspan="3" class="tot">YEAR TO DATE</th></tr>
    <tr><td></td>${["Actual","Budget","Variance","Actual","Budget","Variance"].map(t=>col(t))}</tr></thead>
    <tbody>${lines.map(l=>h`<tr class="${/^NET/.test(l.key)?"sum":""}"><th scope="row">${lineName(l)}</th>${block(l,l.month)}${block(l,l.ytd)}</tr>`)}</tbody></table>`));
}
function biggestDifferences(B,period){
  const row=l=>{ const good=tone(l,l.month.variance)==="pos"; return h`<tr><th scope="row" style="border-right:0">${l.name}</th>${cell(isIncome(l)?"Income":"Expense","mut")}<td class="${good?"pos":"neg"}" style="font-weight:600">${good?"Helped":"Hurt"} by ${usd(Math.abs(l.month.variance))}</td></tr>`; };
  return section("Biggest differences",`${onlyMonth(period)} vs budget`,scroller("Biggest differences",h`<table><tbody>${B.biggest.filter(l=>Math.abs(l.month.variance)>=0.5).map(row)}</tbody></table>`));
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
  return h`${section("Trailing 12 months","",h`${scroller("Trailing 12 months",h`<table class="dense"><thead><tr>${col("Account")}${heads}${col("12 months","tot")}${col(`${onlyMonth(period)} notes`,"l")}</tr></thead><tbody>${body}</tbody></table>`)}${source(data.t12,data.gl)}`,accountTools())}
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
  return h`${section("Budget vs. actual","",h`${scroller("Budget vs. actual",table)}${source(data.bv)}`,accountTools())}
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
function viewDelinquency({D,period}){
  if(!D)return need("dq");
  const d=data.dq.data, t=D.totals, groups=RESIDENT_GROUPS.filter(g=>D.groups[g]), sums=rows=>["total","previous_balance","net_change"].map(k=>sum(rows.map(r=>r[k])));
  const resident=r=>h`<tr class="acc"><th scope="row" class="key">${r.unit}</th>${cell(r.resident,"l")}<td class="l"><span class="chip ${STATUS_CHIPS[r.status]||"off"}">${r.status||"—"}</span></td>
    <td class="tot">${money(r.total)}</td>${cells([r.previous_balance,r.net_change])}${cell(r.times_late)}${cell(r.lease_end)}${cell(r.move_out)}<td class="l gap"><div class="long">${r.notes}</div></td></tr>`;
  const total=(name,values)=>h`<tr class="sum"><th scope="row">${name}</th><td></td><td></td>${cells(values)}<td colspan="4"></td></tr>`;
  const body=groups.map((g,i)=>h`${i?separator(10):""}${D.groups[g].rows.map(resident)}${total(g,sums(D.groups[g].rows))}`);
  const table=h`<table class="narrow"><thead><tr>${col("Unit")}${col("Resident","l")}${col("Status","l")}${col("Owed")}${col("Owed before")}${col("Change")}${col("Times late")}${col("Lease end")}${col("Move out")}${col("Notes","l gap")}</tr></thead>
    <tbody>${body}${separator(10)}${total("All accounts",[t.total,t.previous_balance,t.net_change])}${nothingFound(10,"account")}</tbody></table>`;
  return h`${strip([["Total owed",usd(t.total),`${pct(D.pctRent)} of ${onlyMonth(period)} rent`,"",`${plural(t.count,"account")}, ${usd(D.avg)} on average`],...groups.map(g=>[g,usd(D.groups[g].total),plural(D.groups[g].count,"account")])])}
    ${section("Accounts",[t.count,snapshotDay(d)].filter(Boolean).join(", "),h`${scroller("Accounts",table)}<p class="foot">From ${data.dq.file}${data.dq.sheet?`, tab ${data.dq.sheet}`:""}. ${d.asOf}. ${d.printed?`${d.printed}. `:""}${D.ok&&d.footer?"The accounts match ResMan's total.":""}</p>`,search("Find a unit or resident"))}`;
}

/* ---------- tips: chart months and ledger lines ---------- */
function showTip(el,x,y){
  const tip=$("#tip"); if(tip.source!==el){ tip.source=el; el.dataset.tip?tip.textContent=el.dataset.tip:put(tip,ledgerTip(el.dataset.ledger.split(","))); tip.hidden=false; }
  tip.style.left=Math.max(8,Math.min(x+14,innerWidth-tip.offsetWidth-8))+"px";
  tip.style.top=(y-tip.offsetHeight-10>8?y-tip.offsetHeight-10:Math.min(y+18,Math.max(8,innerHeight-tip.offsetHeight-8)))+"px";
}
function hideTip(){ const tip=$("#tip"); tip.hidden=true; tip.source=null; }

/* ---------- menus ---------- */
function closeMenus(except){ for(const pop of $$(".pop"))if(pop!==except&&!pop.hidden){ const button=pop.previousElementSibling; if(pop.contains(document.activeElement))button.focus(); pop.hidden=true; button.setAttribute("aria-expanded","false"); } }
const menuButton=(id,text,i,cls="")=>h`<button type="button" class="btn ${cls}" id="${id}" data-do="menu" aria-expanded="false">${icon(i)}${text}</button>`;

/* ---------- events: a click on something with data-do runs the action of that name ---------- */
const ACTIONS={
  tab:el=>selectTab(el.dataset.tab),
  theme(){ const dark=!document.documentElement.classList.contains("dark"); setTheme(dark); try{ localStorage.setItem(THEME_KEY,dark?"dark":"light"); }catch(_){ /* not remembered */ } },
  hush:()=>say(""),
  toggle(el){ const key=el.dataset.key; isOpen(key)?page.open.delete(key):page.open.add(key); showRows(el.closest(".card")); },
  expand(el){ const card=el.closest(".card"), keys=$$(".tg",card).map(b=>b.dataset.key), all=keys.every(isOpen); keys.forEach(k=>all?page.open.delete(k):page.open.add(k)); showRows(card); },
  menu(el){ const pop=el.nextElementSibling, opening=pop.hidden; closeMenus(); if(!opening)return; if(el.id==="mark-final")drawFinal();
    pop.hidden=false; el.setAttribute("aria-expanded","true"); $("input:not(:disabled),button:not(:disabled)",pop)?.focus(); },
  full:el=>openFullScreen(el.closest(".card")),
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
  if($$(".pop").some(p=>!p.hidden)){ if(!page.finalizing)closeMenus(); } else closeSide();
});
document.addEventListener("focusin",e=>{ const pop=$$(".pop").find(p=>!p.hidden); if(pop&&!page.finalizing&&!pop.parentElement.contains(e.target)&&!e.target.closest("dialog"))closeMenus();
  const el=e.target.closest("[data-ledger]"); if(el&&el.matches(":focus-visible")){ const r=el.getBoundingClientRect(); showTip(el,r.left,r.top); } });
document.addEventListener("focusout",hideTip);
document.addEventListener("mousemove",e=>{ const el=e.target.closest&&e.target.closest("[data-tip],[data-ledger]"); if(el)showTip(el,e.clientX,e.clientY); else if($("#tip")&&!$("#tip").hidden)hideTip(); });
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
