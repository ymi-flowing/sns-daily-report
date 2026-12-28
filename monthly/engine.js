/*ENGINE-START*/
/* Parsers and calculations, with no page or storage access. build_report.py puts this file into the
   report; Node can require() it. */
const ACCOUNT_RE=/^\s*(\d{4}-\d{4})\s+(.*?)\s*$/;
const MONTH_HDR_RE=/([A-Z][a-z]{2}) (\d{4})/;
const MON=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const NAMED=new Set(["TOTAL INCOME","TOTAL EXPENSE","NET OPERATING INCOME","TOTAL NON-OPERATING EXPENSE","NET INCOME"]);
const isDate=v=>v instanceof Date && !isNaN(v);
/* Spreadsheet dates can arrive a few minutes before midnight in local time; nudge to midday so the day and month are right. */
const fixD=d=>new Date(d.getTime()+12*3600*1000);
function num(v){ if(v==null||v==="")return 0; if(typeof v==="number")return v; let s=String(v).replace(/[$,\s]/g,""); if(/^\(.*\)$/.test(s))s="-"+s.slice(1,-1); const n=parseFloat(s); return isNaN(n)?0:n; }
function str(v){return v==null?"":String(v).trim();}
function labelOf(row,maxCol){ for(let c=0;c<Math.min(maxCol,row.length);c++){const v=row[c]; if(typeof v==="string"&&v.trim()){const s=v.trim(); if(ACCOUNT_RE.test(s)||NAMED.has(s.toUpperCase()))return s;}} return null; }
function makeLine(label,values){
  const m=label.match(ACCOUNT_RE);
  if(m){const code=m[1],name=m[2],isTotal=code.endsWith("-9999"); if(isTotal&&!/^total/i.test(name))return null; return {code,name,isTotal,values,key:code};}
  const n=label.toUpperCase(); return {code:null,name:n,isTotal:true,values,key:n};
}
const findHdr=(rows,first)=>rows.findIndex(r=>r&&str(r[0])===first);
function ym(y,m){return `${y}-${String(m).padStart(2,"0")}`;}
function monthName(k){const [y,m]=k.split("-");return `${MON[+m-1]} ${y}`;}

function parseT12(rows){
  const h=findHdr(rows,"Account"); const hdr=rows[h]; const mc=[],months=[]; let tc=null;
  hdr.forEach((v,c)=>{ if(typeof v==="string"){const m=v.match(MONTH_HDR_RE); if(m&&v.includes("Actual")){mc.push(c);months.push(ym(m[2],MON.indexOf(m[1])+1));} else if(v.includes("Total"))tc=c;}});
  const lines=[],totals={};
  for(const r of rows.slice(h+1)){
    if(!r)continue; const lab=labelOf(r,mc[0]); if(!lab)continue;
    if(mc.every(c=>r[c]==null))continue;
    const ln=makeLine(lab,mc.map(c=>num(r[c]))); if(!ln)continue;
    lines.push(ln); if(tc!=null)totals[ln.key]=num(r[tc]);
  }
  return {property:str(rows[0]&&rows[0][0]),basis:str(rows[3]&&rows[3][0]),months,lines,reportTotals:totals};
}
/* ResMan's Var %: variance ÷ |budget|; with no budget it shows 100% for any variance. */
const varPct=(variance,budget)=>budget?variance/Math.abs(budget):(variance?1:0);
function parseBV(rows){
  const h=findHdr(rows,"Account"); const hdr=rows[h]; const cols=[]; hdr.forEach((v,c)=>{if(str(v)==="Actual")cols.push(c);});
  const p=cols[0],y=cols[1]; const period=(rows[h-1]||[]).find(v=>typeof v==="string"&&v.trim())||"";
  // Some exports have no "Var %" column; the header row says which, for each block.
  const hasPct=c=>/^var\s*%$/i.test(str(hdr[c+3]));
  const lines=[];
  for(const r of rows.slice(h+1)){
    if(!r)continue; const lab=labelOf(r,p); if(!lab)continue; if(r[p]==null&&r[p+1]==null)continue;
    const b=makeLine(lab,[]); if(!b)continue;
    const blk=c=>{const budget=num(r[c+1]),variance=num(r[c+2]); return {actual:num(r[c]),budget,variance,var_pct:hasPct(c)?num(r[c+3]):varPct(variance,budget)};};
    lines.push({code:b.code,name:b.name,isTotal:b.isTotal,key:b.key,month:blk(p),ytd:y!=null?blk(y):null});
  }
  return {property:str(rows[0]&&rows[0][0]),basis:str(rows[3]&&rows[3][0]),period:str(period),lines};
}
const DQF={"Unit":"unit","Residents":"resident","Phone":"phone","Status":"status","Lease Start Date":"lease_start","Lease End Date":"lease_end","Move Out Date":"move_out","Net Change":"net_change","Previous Balance":"previous_balance","Total":"total","Times Late":"times_late","Notes":"notes"};
function fmtCellDate(v){ if(isDate(v)){v=fixD(v);return `${String(v.getMonth()+1).padStart(2,"0")}/${String(v.getDate()).padStart(2,"0")}/${v.getFullYear()}`;} return v==null?"":String(v); }
function parseDQ(rows){
  const h=findHdr(rows,"Unit"); const idx={}; rows[h].forEach((v,c)=>{if(DQF[str(v)])idx[DQF[str(v)]]=c;});
  const res=[]; let footer=null;
  for(const r of rows.slice(h+1)){
    if(!r||r.every(v=>v==null))continue; const u=r[idx.unit];
    if(typeof u==="number"){ if(!footer)footer={count:u,net_change:num(r[idx.net_change]),previous_balance:num(r[idx.previous_balance]),total:num(r[idx.total])}; continue; }
    if(u==null&&r[idx.resident]==null)continue;
    if(typeof u==="string"&&r.every((v,c)=>c===idx.unit||str(v)===""))continue; // a heading inside the table, such as "Lease"
    const rec={}; for(const k in idx)rec[k]=r[idx[k]];
    ["net_change","previous_balance","total"].forEach(k=>rec[k]=num(rec[k])); rec.times_late=Math.round(num(rec.times_late));
    ["lease_start","lease_end","move_out"].forEach(k=>rec[k]=fmtCellDate(rec[k]));
    ["unit","resident","phone","status","notes"].forEach(k=>rec[k]=str(rec[k]));
    res.push(rec);
  }
  return {property:str(rows[0]&&rows[0][0]),asOf:str(rows[3]&&rows[3][0]),printed:str(rows[4]&&rows[4][0]),residents:res,footer};
}
function parseCapex(rows){
  const h=rows.findIndex(r=>r&&r.some(v=>str(v)==="Yearly Budget"));
  const hdr=rows[h]; const ytdCol=hdr.findIndex(v=>/^(Y2D|YTD)$/i.test(str(v))); const bCol=hdr.findIndex(v=>str(v)==="Yearly Budget");
  const mcols=[]; for(let c=0;c<ytdCol;c++){if(hdr[c]!=null&&str(hdr[c])!=="")mcols.push(c);} const months=mcols.slice(0,12);
  const out={},budget={};
  for(const r of rows.slice(h+1)){
    if(!r)continue; let lab=null; for(let c=0;c<months[0];c++){if(typeof r[c]==="string"&&ACCOUNT_RE.test(r[c].trim())){lab=r[c].trim();break;}}
    if(!lab)continue; const m=lab.match(ACCOUNT_RE);
    out[m[1]]={name:m[2],months:months.map(c=>num(r[c]))}; if(bCol>=0&&r[bCol]!=null)budget[m[1]]=num(r[bCol]);
  }
  return {accounts:out,budget};
}
function parseCOC(rows){
  const proj={};
  rows.forEach((r,i)=>{ if(!r)return; const c=r.findIndex(v=>["INV","OPS"].includes(str(v))); if(c<0)return;
    const which=str(r[c]).toLowerCase(); const hdr=rows[i+1]||[]; const block={};
    hdr.forEach((v,j)=>{ let key=null;
      if(isDate(v)){const d=fixD(v);key=ym(d.getFullYear(),d.getMonth()+1);}
      else if(typeof v==="string"){const m=v.match(/^([A-Z][a-z]{2})-(\d{2})$/); if(m)key=ym(2000+ +m[2],MON.indexOf(m[1])+1);}
      if(key)block[key]={ni:num((rows[i+2]||[])[j]),ni_capex:num((rows[i+4]||[])[j]),ni_capex_principal:num((rows[i+6]||[])[j])};
    });
    if(Object.keys(block).length)proj[which]=block;
  });
  return proj;
}
function parseGL(rows){
  const h=findHdr(rows,"Date"); const hdr=rows[h]||[];
  const ci=n=>hdr.findIndex(v=>str(v)===n);
  const cRef=ci("Reference"),cName=ci("Name"),cDesc=ci("Description"),cDeb=ci("Debit"),cCred=ci("Credit");
  const accounts={}; let cur=null;
  for(const r of rows.slice(h+1)){
    if(!r)continue; const a=r[0];
    if(typeof a==="string"){const m=a.trim().match(ACCOUNT_RE); if(m){cur=accounts[m[1]]={name:m[2],txns:[],net:0};} continue;}
    if(!cur||!(isDate(a)||typeof a==="number"))continue;
    const pick=(c)=>{for(const k of[c,c+1]){if(typeof r[k]==="number")return r[k];} return 0;}; // ResMan shifts the credit column by one cell
    const net=pick(cDeb)-pick(cCred);
    const date=isDate(a)?a:new Date(Math.round((a-25569)*864e5));
    cur.txns.push({date:fmtCellDate(date),ref:str(r[cRef]),vendor:str(r[cName]),desc:str(r[cDesc]).replace(/\s+/g," "),net});
    cur.net+=net;
  }
  return {property:str(rows[0]&&rows[0][0]),basis:str(rows[3]&&rows[3][0]),accounts};
}
/* The ledger holds debits as plus and credits as minus. Turned so, the lines of an account add up to its figure in the
   report: income and what comes in are plus, and so are expenses and CapEx, which the report shows as money spent. */
const ledgerSign=code=>/^(6|7|1750)/.test(code)?1:-1;
/* Turns an account's GL lines into a short note, a line for each kind of entry: "5 x Carpet Cleaning = $575". */
const noteLine=g=>`${g.count>1?`${g.count} x `:""}${g.desc} = ${g.net<0?"-\u00a0$":"$"}${Math.abs(g.net).toLocaleString("en-US",{maximumFractionDigits:0})}`;
function glNote(acc){
  if(!acc)return null; const groups={};
  for(const t of acc.txns){
    let d=t.desc.replace(/^voided\s+/i,"");            // a void cancels its original line
    let unit=null; const um=d.match(/^unit\s*#?\s*([\w-]+)\s*[-–:]\s*(.+)$/i); if(um){unit=um[1];d=um[2];}
    d=d.trim()||t.vendor||"(no description)"; const k=d.toLowerCase();
    const g=groups[k]=groups[k]||{desc:d,net:0,count:0,units:new Set()}; g.net+=t.net; if(!/^voided/i.test(t.desc))g.count++; if(unit)g.units.add(unit);
  }
  const list=Object.values(groups).filter(g=>Math.abs(g.net)>=0.005).sort((a,b)=>Math.abs(b.net)-Math.abs(a.net));
  const most=list.length>5?4:5, top=list.slice(0,most).map(noteLine), lines=top.length>1?top.map(line=>"• "+line):top; if(list.length>most)lines.push(`+${list.length-most} more`);
  return {short:lines.join("\n"),groups:list,net:acc.net};
}
const FULL_MON=["january","february","march","april","may","june","july","august","september","october","november","december"];
/* Leasing tab (like 'General' in the monthly workbook): rows labelled Prosp, Lease Signed, Occu - Budget, Renewal, NTV under a Date row. */
function parseLeasing(rows){
  const MAP={"prosp":"prospects","prospects":"prospects","lease signed":"signed","occu - budget":"budgetOcc","renewal":"renewals","ntv":"ntv"};
  const out={}; let dateRow=null; let equity=null;
  rows.forEach(r=>{ if(!r)return; const a=str(r[0]).toLowerCase();
    if(a==="date"){dateRow=r;return;}
    if(str(r[1])==="(Net Equity)"&&typeof r[2]==="number")equity=r[2];
    const f=MAP[a]; if(!f||!dateRow)return;
    dateRow.forEach((d0,c)=>{ if(!isDate(d0)||typeof r[c]!=="number")return; const d=fixD(d0); const k=ym(d.getFullYear(),d.getMonth()+1); (out[k]=out[k]||{})[f]=r[c]; });
  });
  return {months:out,equity};
}
/* '<Month> -Conversion Rate' blocks: Prospects | Prospect to Applicant | Applicant to signed Lease, numbers two rows below. */
function parseConversion(rows){
  const out={};
  rows.forEach((r,i)=>{ if(!r)return; r.forEach((v,c)=>{ const m=str(v).match(/^([A-Za-z]+)\s*-\s*Conversion Rate/i); if(!m)return;
    const mi=FULL_MON.indexOf(m[1].toLowerCase()); if(mi<0)return; const nr=rows[i+2]||[];
    if(typeof nr[c]==="number")out[mi+1]={prospects:nr[c],applicants:num(nr[c+1]),signed:num(nr[c+2])}; }); });
  return out;
}
function parseRenewTargets(rows){
  let prior=null,budget=null;
  rows.forEach(r=>{ if(!r)return; r.forEach((v,c)=>{ const n=r[c+1]; if(typeof n!=="number"||n>1.5)return; const t=str(v);
    if(/^budget\s*\d{4}$/i.test(t))budget=n; else if(/^\d{4}$/.test(t)||typeof v==="number"&&v>2000&&v<2100)prior=n; }); });
  return {prior,budget};
}
function detect(rows){
  const head=rows.slice(0,8).map(r=>(r||[]).map(str).join(" ")).join(" | ");
  const any=t=>rows.some(r=>r&&r.some(v=>str(v)===t));
  if(/General Ledger/i.test(head)&&findHdr(rows,"Date")>=0)return "gl";
  if(/Cash Flow Statement/i.test(head)&&findHdr(rows,"Account")>=0)return "cfs";
  if(rows.some(r=>r&&str(r[0])==="Prosp")&&rows.some(r=>r&&str(r[0])==="Lease Signed"))return "leasing";
  if(rows.some(r=>r&&r.some(v=>/^[A-Za-z]+\s*-\s*Conversion Rate/i.test(str(v)))))return "conversion";
  if(/Trailing Profit And Loss/i.test(head)&&findHdr(rows,"Account")>=0)return "t12";
  if(/Budget Variance/i.test(head)&&findHdr(rows,"Account")>=0)return "bv";
  if(/Delinquency/i.test(head)&&findHdr(rows,"Unit")>=0)return "dq";
  if(rows.some(r=>r&&r.some(v=>/^name$/i.test(str(v)))&&r.some(v=>/^equity$/i.test(str(v)))&&r.some(v=>/^units$/i.test(str(v)))))return "propbook";
  if(any("Total Capex")&&rows.some(r=>r&&r.some(v=>typeof v==="string"&&/^\s*1750-\d{4}/.test(v))))return "capexbudget";
  if(any("Yearly Budget")&&rows.some(r=>r&&r.some(v=>typeof v==="string"&&/^\s*1750-\d{4}/.test(v))))return "capex";
  if(any("INV")&&any("OPS")&&rows.some(r=>r&&r.some(v=>/NI - Capex/i.test(str(v)))))return "coc";
  return null;
}

/* ---------- calculations (same formulas as the API) ---------- */
const div=(a,b)=>b?a/b:null;
const sum=a=>a.reduce((s,v)=>s+(v||0),0);
function t12Calc(pl,S){
  const months=pl.months,n=months.length; const vals={}; pl.lines.forEach(l=>vals[l.key]=l.values.slice());
  if(S.combineRent&&vals["4100-0001"]&&vals["4100-0010"]){vals["4100-0010"]=vals["4100-0010"].map((v,i)=>v+vals["4100-0001"][i]); delete vals["4100-0001"];}
  const row=k=>vals[k]||Array(n).fill(0);
  const tri=row("4100-9999"),vac=row("4200-0010"),bd=row("4200-0040"),ti=row("TOTAL INCOME"),te=row("TOTAL EXPENSE"),noi=row("NET OPERATING INCOME"),ni=row("NET INCOME");
  const eq=S.equity||null;
  const byMonth=months.map((m,i)=>{const vp=div(-vac[i],tri[i]);return {vacancy:vp,occupancy:vp==null?null:1-vp,badDebt:div(-bd[i],tri[i]),opex:div(te[i],ti[i]),noi:noi[i],ni:ni[i],niAnn:ni[i]*12,roe:eq?ni[i]*12/eq:null};});
  const pm=+months[n-1].slice(5); const last3=months.slice(-3);
  const qLabel=pm%3===0?`Q${Math.floor((pm-1)/3)+1}.${months[n-1].slice(0,4)}`:`${monthName(last3[0])} – ${monthName(last3[2])}`;
  const qni=sum(ni.slice(-3)); const avg5=k=>sum(row(k).slice(-5))/5;
  const checks=[]; pl.lines.forEach(l=>{if(l.key in pl.reportTotals){const d=sum(l.values)-pl.reportTotals[l.key]; if(Math.abs(d)>0.01)checks.push({line:l.key,diff:d});}});
  return {months,vals,row,byMonth,
    t12:{vacancy:div(-sum(vac),sum(tri)),badDebt:div(-sum(bd),sum(tri)),opex:div(sum(te),sum(ti)),noi:sum(noi),ni:sum(ni),roe:eq?sum(ni)/eq:null,roeExcel:eq?sum(ni)/11*12/eq:null},
    quarter:{label:qLabel,months:last3,ni:qni,ann:qni*4,roe:eq?qni*4/eq:null},
    mom:{income:ti[n-1]-ti[n-2],expense:te[n-1]-te[n-2],ni:ni[n-1]-ni[n-2]},
    avg5:{payroll:avg5("6250-9999"),rm:avg5("6500-9999"),te:avg5("TOTAL EXPENSE"),rmPerUnit:S.units?avg5("6500-9999")/S.units*12:null},
    checks};
}
function bvCalc(bv,S){
  const L={}; bv.lines.forEach(l=>L[l.key]=l);
  const g=(k,f)=>L[k]?L[k].month[f]:0; const tri=g("4100-9999","actual"),vac=g("4200-0010","actual"); const vp=div(-vac,tri); const eq=S.equity||null;
  const detail=bv.lines.filter(l=>!l.isTotal).slice().sort((a,b)=>Math.abs(b.month.variance)-Math.abs(a.month.variance)).slice(0,5);
  return {L,vacancy:vp,occupancy:vp==null?null:1-vp,vacEq:eq?vac*12/eq:null,ltlEq:eq?g("4100-0020","actual")*12/eq:null,biggest:detail};
}
/* ResMan 'Cash Flow Statement': Account | <Month> | Year To Date, grouped into operating / investing / financing. */
function parseCFS(rows){
  const h=findHdr(rows,"Account"); const hdr=rows[h]; const yc=hdr.findIndex(v=>/year to date/i.test(str(v)));
  const mc=hdr.findIndex((v,c)=>c>0&&c!==yc&&str(v)!=="");
  const lines=[]; let section=null;
  for(const r of rows.slice(h+1)){
    if(!r)continue; const lab=(r.slice(0,mc).find(v=>typeof v==="string"&&v.trim())||"").trim(); if(!lab||/^©/.test(lab))continue;
    const hasNum=typeof r[mc]==="number"||typeof r[yc]==="number"; const m=lab.match(ACCOUNT_RE);
    let kind; if(!hasNum)kind=/^[A-Z\s]+$/.test(lab)?"section":"sub"; else if(/^TOTAL\b/.test(lab)||/^(NET CASH INCREASE)$/i.test(lab))kind="grand"; else if(/^Total\b/.test(lab))kind="total"; else kind="line";
    if(kind==="section")section=lab;
    const key=m?m[1]:"cf:"+lab.toUpperCase();
    lines.push({kind,section,label:lab,code:m?m[1]:null,name:m?m[2]:lab,key,month:num(r[mc]),ytd:num(r[yc])});
  }
  return {property:str(rows[0]&&rows[0][0]),basis:str(rows[3]&&rows[3][0]),monthLabel:str(hdr[mc]),lines};
}
/* CapEx (1750 accounts, shown as spend) from the statement, with earlier months from statements uploaded before. */
function cfsCapex(cfs,S,period){
  const year=+period.slice(0,4),pm=+period.slice(5); const budget=S.capexBudget||{}; const hist=S.cfHistory||{};
  const inv=cfs.lines.filter(l=>l.kind==="line"&&/^INVESTING/i.test(l.section||"")&&l.code);
  const codes=[...new Set([...inv.map(l=>l.code),...Object.keys(budget)])].sort();
  const cats=codes.map(code=>{ const l=inv.find(x=>x.code===code);
    const ms=Array.from({length:pm},(_,i)=>{const k=ym(year,i+1); if(k===period)return l?-l.month:0; const h=hist[k]; return h&&h[code]!=null?h[code]:null;});
    const ytd=l?-l.ytd:0, yb=+budget[code]||0, tr=yb/12*pm;
    return {code,name:l?l.name:((S.capexNames||{})[code]||""),months:ms,ytd,yb,tr,pctY:yb?ytd/yb:0,pctT:tr?ytd/tr:0,month:l?-l.month:0}; });
  const tm=Array.from({length:pm},(_,i)=>{const k=ym(year,i+1); return k===period||hist[k]?sum(cats.map(c=>c.months[i]||0)):null;});
  const ytd=sum(cats.map(c=>c.ytd)),yb=sum(cats.map(c=>c.yb)),tr=yb/12*pm;
  const proj=S.capexProjects||{}, pb=sum(Object.values(proj)), ya=yb+pb, ta=ya/12*pm;
  return {year,pm,cats,projects:proj,total:{months:tm,ytd,yb,tr,pctY:div(ytd,yb),pctT:div(ytd,tr),thisMonth:tm[pm-1]||0,pb,ya,ta,pctYA:div(ytd,ya),pctTA:div(ytd,ta)},monthOf:i=>tm[i]||0,has:true,fromStatement:true,known:tm.filter(v=>v!=null).length};
}
/* state.py's only_property cuts both setup files to one property before they reach a report, and finds the
   table, the row and the column by the same rules as parseCapexBudget and parsePropertyBook. Change them together. */
function parseCapexBudget(rows){
  let lc=-1,first=-1;
  rows.some((r,i)=>r&&r.some((v,c)=>{ if(typeof v==="string"&&/^\s*1750-\d{4}/.test(v)){lc=c;first=i;return true;} return false; }));
  if(lc<0)return null;
  let hi=first-1; while(hi>=0&&!(rows[hi]||[]).slice(lc+1).some(v=>typeof v==="string"&&v.trim()))hi--;
  const hdr=rows[hi]||[] /* no heading row: a file with no property columns */; const cols={}; hdr.forEach((v,c)=>{ if(c>lc&&typeof v==="string"&&v.trim())cols[c]=v.trim(); });
  const out={}; Object.values(cols).forEach(k=>out[k]={accounts:{},projects:{}});
  let mode="acc";
  for(const r of rows.slice(first)){ if(!r)continue; const lab=str(r[lc]); if(!lab)continue;
    if(/^total projects$/i.test(lab)||/^total capex$/i.test(lab))break;
    if(/^total$/i.test(lab)){mode="none";continue;} if(/^project/i.test(lab)){mode="proj";continue;}
    const m=lab.match(ACCOUNT_RE);
    for(const [c,k] of Object.entries(cols)){ const v=r[+c]; if(typeof v!=="number")continue;
      if(mode==="acc"&&m)out[k].accounts[m[1]]=Math.round(v*100)/100; else if(mode==="proj")out[k].projects[lab]=v; }
  }
  return {columns:out,names:Object.fromEntries(rows.slice(first).filter(r=>r&&ACCOUNT_RE.test(str(r[lc]))).map(r=>{const m=str(r[lc]).match(ACCOUNT_RE);return [m[1],m[2]];}))};
}
/* Monthly pref: amount × rate(s). '30/360' = ÷12 every month; 'actual/360' = × days in the month ÷ 360. */
function prefRates(S){ if(Array.isArray(S.prefRates))return S.prefRates; return S.prefRate?[S.prefRate]:[]; }
function prefFor(S,m){ const r=sum(prefRates(S)), a=+S.prefAmount||0; if(!r||!a)return 0;
  if(S.prefBasis==="actual/360"&&m){const days=new Date(+m.slice(0,4),+m.slice(5),0).getDate(); return a*r*days/360;} return a*r/12; }
function parseRates(v){ if(typeof v==="number")return [v>1?v/100:v]; return (String(v||"").match(/\d*\.?\d+/g)||[]).map(Number).filter(x=>x>0).map(x=>x>1?x/100:x); }
/* Property list: Name | Equity | Units | Pref rate | Pref amount | Principal paid monthly | (30 days) | (31 days)
   state.py follows these rules too: see the note at parseCapexBudget. */
function parsePropertyBook(rows){
  const h=rows.findIndex(r=>r&&r.some(v=>/^name$/i.test(str(v)))&&r.some(v=>/^equity$/i.test(str(v)))&&r.some(v=>/^units$/i.test(str(v))));
  if(h<0)return null; const hdr=rows[h].map(str); const col=re=>hdr.findIndex(t=>re.test(t));
  const cN=col(/^name$/i),cE=col(/^equity$/i),cU=col(/^units$/i),cR=col(/pref rate/i),cA=col(/pref amount/i),cM=col(/monthly/i),cD=col(/30 days|31 days/i);
  const props=[];
  for(const r of rows.slice(h+1)){ if(!r)continue; const name=str(r[cN]); if(!name)continue;
    const rates=cR>=0?parseRates(r[cR]):[], amt=cA>=0?num(r[cA]):0;
    const basis=cD>=0&&typeof r[cD]==="number"&&!(cM>=0&&typeof r[cM]==="number")?"actual/360":"30/360";
    props.push({name,equity:num(r[cE]),units:Math.round(num(r[cU])),prefRates:rates,prefAmount:amt,prefBasis:basis}); }
  return props.length?props:null;
}
const STOP=new Set(["the","at","of","apartments","apartment","apts","st","street","llc"]);
const toks=s=>String(s||"").toLowerCase().replace(/[^a-z0-9 ]/g," ").split(/\s+/).filter(t=>t&&!STOP.has(t));
function namesMatch(a,b){ const A=toks(a),B=toks(b); if(!A.length||!B.length)return false; return A.every(t=>B.includes(t))||B.every(t=>A.includes(t)); }
function capexCalc(cx,S,period){
  const year=+period.slice(0,4),pm=+period.slice(5); const budget=S.capexBudget||{};
  const codes=[...new Set([...Object.keys(cx?cx.accounts:{}),...Object.keys(budget)])].sort();
  const cats=codes.map(code=>{const a=(cx&&cx.accounts[code])||{name:(S.capexNames||{})[code]||"",months:[]}; const ms=Array.from({length:pm},(_,i)=>a.months[i]||0);
    const ytd=sum(ms),yb=+budget[code]||0,tr=yb/12*pm; return {code,name:a.name,months:ms,ytd,yb,tr,pctY:yb?ytd/yb:0,pctT:tr?ytd/tr:0};});
  const tm=Array.from({length:pm},(_,i)=>sum(cats.map(c=>c.months[i])));
  const ytd=sum(cats.map(c=>c.ytd)),yb=sum(cats.map(c=>c.yb)),tr=yb/12*pm;
  return {year,pm,cats,total:{months:tm,ytd,yb,tr,pctY:div(ytd,yb),pctT:div(ytd,tr),thisMonth:tm[pm-1]||0},monthOf:i=>tm[i]||0,has:!!cx};
}
const GROUP={"Current":"Current residents","Pending Renewal":"Current residents","Notice to Vacate":"Current residents","Under Eviction":"Under eviction","Former":"Former residents","Evicted":"Former residents"};
function dqCalc(d,rentMonth){
  const res=d.residents; const groups={};
  res.forEach(r=>{const g=GROUP[r.status]||"Other"; (groups[g]=groups[g]||{count:0,total:0,rows:[]}); groups[g].count++; groups[g].total+=r.total; groups[g].rows.push(r);});
  Object.values(groups).forEach(g=>g.rows.sort((a,b)=>b.total-a.total));
  const totals={count:res.length,net_change:sum(res.map(r=>r.net_change)),previous_balance:sum(res.map(r=>r.previous_balance)),total:sum(res.map(r=>r.total))};
  const f=d.footer; const ok=!f||["count","net_change","previous_balance","total"].every(k=>Math.abs(totals[k]-f[k])<0.01);
  return {groups,totals,ok,pctRent:rentMonth?totals.total/rentMonth:null,avg:div(totals.total,totals.count)};
}
function returnsCalc(T,B,C,S,bvRaw){
  const period=T.months[T.months.length-1]; const eq=S.equity||null; const L=B.L;
  const capM=m=>{const i=+m.slice(5)-1; return (+m.slice(0,4)===C.year)?C.monthOf(i):0;};
  const prin=m=>+((S.principal||{})[m]||0); const pref=prefFor(S,T.months[T.months.length-1]);
  const ops=((S.projections||{}).ops||{})[period], inv=((S.projections||{}).inv||{})[period];
  const niA=L["NET INCOME"]?L["NET INCOME"].month.actual:T.byMonth.at(-1).ni, niB=L["NET INCOME"]?L["NET INCOME"].month.budget:null, cx=capM(period);
  const blk=v=>v==null?null:{m:v,ann:v*12,roe:eq?v*12/eq:null};
  const rows=[
    {label:"Net income",a:blk(niA),o:blk(niB),i:blk(inv?inv.ni:null)},
    {label:"Net income − CapEx",a:blk(niA-cx),o:blk(ops?ops.ni_capex:null),i:blk(inv?inv.ni_capex:null)},
    {label:"Net income − CapEx − principal − pref",a:blk(niA-cx-prin(period)-pref),o:blk(ops?ops.ni_capex_principal:null),i:blk(inv?inv.ni_capex_principal:null)}];
  const year=period.slice(0,4); const idxY=T.months.map((m,i)=>m.slice(0,4)===year?i:-1).filter(i=>i>=0); const idxQ=[T.months.length-3,T.months.length-2,T.months.length-1];
  const win=(idx,isY)=>{const inc=sum(idx.map(i=>T.row("TOTAL INCOME")[i])),exp=sum(idx.map(i=>T.row("TOTAL EXPENSE")[i]+T.row("TOTAL NON-OPERATING EXPENSE")[i])),cxw=isY&&C.fromStatement?C.total.ytd:sum(idx.map(i=>capM(T.months[i]))),pr=sum(idx.map(i=>prin(T.months[i]))),cf=inc-exp-cxw-pr;
    return {inc,exp:exp+cxw,ni:inc-exp-cxw,pr,cf,coc:eq?cf/idx.length*12/eq:null};};
  let ytdB=null;
  if(L["TOTAL INCOME"]&&L["TOTAL INCOME"].ytd){const pm=idxY.length; const inc=L["TOTAL INCOME"].ytd.budget; const exp=(L["TOTAL EXPENSE"]?L["TOTAL EXPENSE"].ytd.budget:0)+(L["TOTAL NON-OPERATING EXPENSE"]?L["TOTAL NON-OPERATING EXPENSE"].ytd.budget:0)+C.total.yb/12*pm;
    const pr=sum(idxY.map(i=>{const o=((S.projections||{}).ops||{})[T.months[i]]; return o?o.ni_capex-o.ni_capex_principal:0;})); const cf=inc-exp-pr; ytdB={inc,exp,ni:inc-exp,pr,cf,coc:eq?cf/pm*12/eq:null};}
  const qProj=w=>{const p=(S.projections||{})[w]||{}; const v=idxQ.map(i=>p[T.months[i]]); return v.some(x=>x)?sum(v.map(x=>x?x.ni_capex_principal:0)):null;};
  return {period,pref,cx,rows,ytdA:win(idxY,true),ytdB,qA:win(idxQ),qOps:qProj("ops"),qInv:qProj("inv"),qLabel:T.quarter.label};
}

/* ---------- settings ---------- */
const BLANK_SETTINGS={equity:0,units:0,prefRate:0,prefAmount:0,combineRent:true,principal:{},capexBudget:{},projections:{ops:{},inv:{}}};
/* One property's row of the EQ file, and its column of the CapEx budget file, into the settings. */
function useEqRow(S,p){ S.equity=p.equity; S.units=p.units; S.prefRates=p.prefRates.slice(); S.prefRate=sum(p.prefRates); S.prefAmount=p.prefAmount; S.prefBasis=p.prefBasis; S.propBookName=p.name.trim(); }
function useCapexColumn(S,book,col){ S.capexCol=col; S.capexBudget={...book.columns[col].accounts}; S.capexProjects={...book.columns[col].projects};
  S.capexNames={...(S.capexNames||{}),...book.names}; S.capexBookStamp=book.stamp; }

/* ---------- workbooks embedded by build_report.py (dates travel as {"__date": "YYYY-MM-DD"}) ---------- */
function decodeAddr(a){ const m=String(a).match(/^([A-Z]+)(\d+)$/); let c=0; for(const ch of m[1])c=c*26+(ch.charCodeAt(0)-64); return {r:+m[2]-1,c:c-1}; }
function reviveCell(v){ if(v&&typeof v==="object"&&v.__date){ const [y,mo,d]=v.__date.split("-").map(Number); return new Date(y,mo-1,d); } return v; }
function wbFromEmbedded(e){ return {file:e.file,sheets:e.sheets.map(sh=>{ const rows=sh.rows.map(r=>r?r.map(reviveCell):r); return {name:sh.name,hidden:!!sh.hidden,rows,cell:a=>{const {r,c}=decodeAddr(a); return (rows[r]||[])[c];}}; })}; }

/* ---------- the state a report carries ---------- */
const sameName=(a,b)=>str(a).toLowerCase()===str(b).toLowerCase();
/* What a setup file parses to: the first sheet that works, visible and preferred sheets first. */
function fromSheets(file,parse,preferred){
  const rank=s=>(s.hidden?2:0)+(preferred&&!sameName(s.name,preferred)?1:0);
  for(const s of wbFromEmbedded(file.workbook).sheets.sort((a,b)=>rank(a)-rank(b))){ const d=parse(s.rows); if(d)return d; }
  return null;
}
function stateEqRow(state){
  const rows=state.eq?fromSheets(state.eq,parsePropertyBook):null;
  return (rows||[]).find(p=>sameName(p.name,state.property.eqName))||null;
}
/* Only a budget file of the report's own year counts; another year's budget is never borrowed. */
function stateCapex(state){
  if(!state.capex||+state.capex.year!==+state.month.slice(0,4))return {book:null,col:null};
  const book=fromSheets(state.capex,rows=>detect(rows)==="capexbudget"?parseCapexBudget(rows):null,"Summary");
  const col=book?Object.keys(book.columns).find(c=>sameName(c,state.property.capexColumn)):null;
  return {book,col:col||null};
}
/* A typed value counts when it is newer than the file, or when the file has nothing for this property. */
function typedValue(entry,file,found){
  if(!entry||entry.value==null)return null;
  return !found||Date.parse(entry.at)>Date.parse(file.at)?entry.value:null;
}
/* The CapEx budget typed for a year. An empty one counts as not typed. */
function typedBudgetOf(typed,year){ const e=(typed.capexBudget||{})[year]; return e&&e.value&&Object.keys(e.value).length?e:null; }
const copyOf=v=>JSON.parse(JSON.stringify(v));
function buildSettings(state){
  const saved=copyOf(state.settings||{}), typed=saved.typed||{}, S=copyOf(BLANK_SETTINGS);
  if(saved.combineRent!=null)S.combineRent=saved.combineRent;
  S.principal=saved.principal||{}; S.projections={ops:{},inv:{},...saved.projections};
  S.leasing={months:{},prior:null,budget:null,...saved.leasing};
  S.notes={[state.month]:copyOf(state.notes||{})}; S.cfHistory=copyOf(state.capexHistory||{});

  const row=stateEqRow(state); if(row)useEqRow(S,row);
  for(const k of ["equity","units","prefRates","prefAmount","prefBasis"]){ const v=typedValue(typed[k],state.eq,row); if(v!=null)S[k]=v; }
  S.prefRate=sum(prefRates(S));

  const {book,col}=stateCapex(state); if(book)S.capexNames={...book.names}; // the Cash Flow tab lists every account in the file
  if(col)useCapexColumn(S,{...book,stamp:state.capex.at},col);
  const budget=typedValue(typedBudgetOf(typed,state.month.slice(0,4)),state.capex,col); if(budget)S.capexBudget=copyOf(budget);
  return S;
}
/* What the reader should be told: what was saved with the report, then what is missing now. */
function reportWarnings(state){
  const out=[...(state.warnings||[])], typed=(state.settings||{}).typed||{}, year=state.month.slice(0,4);
  const has=e=>!!e&&e.value!=null;
  const {book,col}=stateCapex(state), typedBudget=!!typedBudgetOf(typed,year);
  if(!book&&!typedBudget)out.push(`No ${year} budget`);
  if(!stateEqRow(state)&&!(has(typed.equity)&&has(typed.units)))out.push("This property is not in the EQ file");
  if(book&&!col&&!typedBudget)out.push(`This property has no column in the ${year} CapEx budget file`);
  return out;
}
/*ENGINE-END*/
if(typeof module!=="undefined"&&module.exports)module.exports={ACCOUNT_RE,MONTH_HDR_RE,MON,NAMED,isDate,fixD,num,str,labelOf,makeLine,findHdr,ym,monthName,parseT12,varPct,parseBV,DQF,fmtCellDate,parseDQ,parseCapex,parseCOC,parseGL,glNote,noteLine,ledgerSign,FULL_MON,parseLeasing,parseConversion,parseRenewTargets,detect,div,sum,t12Calc,bvCalc,parseCFS,cfsCapex,parseCapexBudget,prefRates,prefFor,parseRates,parsePropertyBook,STOP,toks,namesMatch,capexCalc,GROUP,dqCalc,returnsCalc,BLANK_SETTINGS,useEqRow,useCapexColumn,decodeAddr,reviveCell,wbFromEmbedded,sameName,fromSheets,stateEqRow,stateCapex,typedValue,typedBudgetOf,copyOf,buildSettings,reportWarnings};
