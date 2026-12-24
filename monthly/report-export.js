/* The Excel and PDF files, made in the browser, and the outside libraries they need. */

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
const exportName=ending=>`${ctx.name.replace(/[^\w &-]+/g,"").trim()} - Report ${ctx.period||""}.${ending}`;

/* ---------- Excel ---------- */
const MONEY='#,##0;(#,##0);"-"', EXACT='#,##0.00;(#,##0.00);"-"', SHARE="0.00%", COUNT="0";
/* A row whose numbers have another format than money: one format, or {column: format}. */
const formatted=(format,...values)=>Object.assign(values,{format});
function addSheet(XLSX,book,name,rows,widths,usual=MONEY){
  const sheet=XLSX.utils.aoa_to_sheet(rows);
  rows.forEach((row,r)=>row.forEach((v,c)=>{ const at=sheet[XLSX.utils.encode_cell({r,c})]; if(at&&at.t==="n")at.z=(typeof row.format==="string"?row.format:row.format&&row.format[c])||usual; }));
  sheet["!cols"]=widths.map(wch=>({wch})); XLSX.utils.book_append_sheet(book,sheet,name);
}
/* A note for Excel: a person's own words, or every group of ledger lines. */
function fullNote(key){
  const own=ownNotes()[key]; if(own!=null)return own;
  const ledger=ledgerOf(codesOf(key)); return ledger?glNote(ledger).groups.map(g=>`${g.desc}${g.count>1?` x ${g.count}`:""} (${usd(g.net)})`).join("; "):"";
}
function buildWorkbook(XLSX){
  const {S,T,B,C,D,R,period,name,capexNames}=ctx, book=XLSX.utils.book_new(), notes=`Notes (${longMonth(period)})`;
  const head=[[name],[`${longMonth(period)}${REPORT?REPORT.version?`, final ${versionName(REPORT.version)}`:", draft":""}`],[`Exported ${new Date().toLocaleString("en-US")}`],[]];
  const add=(title,rows,widths,usual)=>addSheet(XLSX,book,title,[...head,...rows],widths,usual);
  if(T){
    const m=T.byMonth.at(-1), last=k=>T.row(k).at(-1), budget=k=>B&&B.L[k]?B.L[k].month.budget:null, share=(...v)=>formatted(SHARE,...v);
    const rows=[["Measure",longMonth(period),"Budget"],...["TOTAL INCOME","TOTAL EXPENSE","NET OPERATING INCOME","NET INCOME"].map(k=>[LINE_NAMES[k],last(k),budget(k)]),
      share("Economic occupancy",m.occupancy),share("Vacancy % of rental income",m.vacancy),share("Bad debt % of rental income",m.badDebt),share("Expense % of income",m.opex),
      share("Return on equity, month × 12",m.roe),share(`Return on equity, ${T.quarter.label}`,T.quarter.roe),share("Return on equity, 12 months",T.t12.roe),
      [],["Equity",S.equity||null],formatted(COUNT,"Units",S.units||null),formatted(EXACT,"Pref this month",R?R.pref:null)];
    if(D)rows.push([],[`Delinquency, ${snapshotDay(data.dq.data)}`],["Total owed",D.totals.total],formatted(COUNT,"Delinquent accounts",D.totals.count),share(`Owed as % of ${onlyMonth(period)} rent`,D.pctRent));
    if(C&&C.has)rows.push([],["CapEx this month",C.total.thisMonth],["CapEx this year",C.total.ytd],["CapEx budget to date",C.fromStatement?C.total.ta:C.total.tr]);
    add("Summary",rows,[40,16,16]);

    const lines=[["Account","Name",...T.months.map(longMonth),"12 months",notes]], ratio=(label,values,total)=>share("",label,...values,total);
    const line=(l,note)=>[l.code&&!l.isTotal?l.code:"",l.name,...T.vals[l.key],sum(T.vals[l.key]),note]; let accounts=[];
    for(const l of data.t12.data.lines.filter(l=>l.key in T.vals)){ if(!l.isTotal){ accounts.push(line(l,fullNote(l.key))); continue; }
      if(accounts.length)lines.push(["",sectionName(l)],...accounts); accounts=[]; lines.push(line(l,""));
      if(l.key==="4100-9999")lines.push(ratio("Vacancy % of rental income",T.byMonth.map(x=>x.vacancy),T.t12.vacancy));
      if(l.key==="4200-9999")lines.push(ratio("Bad debt % of rental income",T.byMonth.map(x=>x.badDebt),T.t12.badDebt));
      if(l.key==="TOTAL EXPENSE")lines.push(ratio("Expense % of income",T.byMonth.map(x=>x.opex),T.t12.opex)); }
    lines.push(...accounts,[],["","Net income × 12",...T.byMonth.map(x=>x.niAnn),T.t12.ni],ratio("Return on equity",T.byMonth.map(x=>x.roe),T.t12.roe));
    add("T12",lines,[11,42,...T.months.map(()=>12),13,60]);
  }
  if(B){
    const block=b=>b?[b.actual,b.budget,b.variance,b.var_pct]:[], rows=[["Account","Name",data.bv.data.period,"Budget","Variance","Var %","YTD actual","YTD budget","YTD variance","YTD var %"],
      ...data.bv.data.lines.map(l=>formatted({5:"0.0%",9:"0.0%"},l.isTotal?"":l.code,l.name,...block(l.month),...block(l.ytd)))];
    if(R){
      const w=(label,x)=>x?[formatted({7:SHARE},"",label,x.inc,x.exp,x.ni,x.pr,x.cf,x.coc)]:[];
      rows.push([],["","Cash-on-cash","Actual","× 12","Return","Budget","× 12","Return","Investor","× 12","Return"],
        ...R.rows.map((r,i)=>formatted({4:SHARE,7:SHARE,10:SHARE},"",RETURN_NAMES[i],...[r.a,r.o,r.i].flatMap(b=>b?[b.m,b.ann,b.roe]:[null,null,null]))),
        [],["","","Income","Expense and CapEx","Net income","Principal","Cash flow","Return a year"],...w("Year to date, budget",R.ytdB),...w("Year to date, actual",R.ytdA),...w(`${R.qLabel}, actual`,R.qA),...(R.gap?[["",R.gap]]:[]));
    }
    add("Budget vs Actual",rows,[11,42,...Array(9).fill(14)]);
  }
  if(data.cfs&&C)add("Cash Flow",statementRows(C,capexNames,period,notes),[11,42,14,14,14,14,12,60]);
  else if(C&&C.has){ const share=(...v)=>formatted({[C.pm+5]:"0%"},...v), amounts=c=>[...c.months,c.ytd,c.tr,c.yb,c.yb?c.pctY:null];
    add("Cash Flow",[["Account","Name",...C.total.months.map((_,i)=>longMonth(ym(C.year,i+1))),"Year to date","Budget to date","Yearly budget","Used"],...C.cats.map(c=>share(c.code,c.name,...amounts(c))),share("","Total CapEx",...amounts(C.total))],[11,36,...C.total.months.map(()=>13),13,13,13,10]); }
  if(D){
    const sums=rows=>["previous_balance","net_change","total"].map(k=>sum(rows.map(r=>r[k])));
    const rows=[[`Owed ${snapshotDay(data.dq.data)}`],[],["Group","Unit","Resident","Phone","Status","Lease start","Lease end","Move out","Owed before","Change","Owed","Times late","Notes"]];
    for(const g of RESIDENT_GROUPS.filter(g=>D.groups[g]))rows.push(...D.groups[g].rows.map(r=>formatted({11:COUNT},g,r.unit,r.resident,r.phone,r.status,r.lease_start,r.lease_end,r.move_out,r.previous_balance,r.net_change,r.total,r.times_late,r.notes)),
      [`Total ${g.toLowerCase()}`,"","","","","","","",...sums(D.groups[g].rows)]);
    rows.push(formatted({1:COUNT},"All accounts",D.totals.count,"","","","","","",D.totals.previous_balance,D.totals.net_change,D.totals.total));
    add("Delinquency",rows,[22,10,24,15,16,11,11,11,14,12,12,10,70],EXACT);
  }
  if(T){
    const months=(S.leasing&&S.leasing.months)||{}, budget=budgetOccupancy(ctx), format={12:COUNT,13:COUNT,14:COUNT,16:COUNT,17:COUNT};
    for(const c of [5,6,8,9,11,15,18])format[c]="0.0%";
    add("Chart data",[["Month","Income","Expense","NOI","Net income","Economic occupancy","Budget occupancy","Vacancy loss","Vacancy %","Expense ratio","Expense per unit a year","Return on equity","Prospects","Applicants","Signed","Conversion %","Renewals","Notices to vacate","Renewal %"],
      ...T.months.map((m,i)=>{ const x=T.byMonth[i], l=months[m]||{}, both=l.renewals!=null&&l.ntv!=null&&l.renewals+l.ntv;
        return formatted(format,longMonth(m),T.row("TOTAL INCOME")[i],T.row("TOTAL EXPENSE")[i],x.noi,x.ni,x.occupancy,budget[i],-T.row("4200-0010")[i],x.vacancy,x.opex,S.units?T.row("TOTAL EXPENSE")[i]/S.units*12:null,x.roe,
          l.prospects,l.applicants,l.signed,l.prospects&&l.signed!=null?l.signed/l.prospects:null,l.renewals,l.ntv,both?l.renewals/both:null); })],[15,...Array(18).fill(13)]);
  }
  return book;
}
function statementRows(C,capexNames,period,notes){
  const cf=data.cfs.data, inFile=Object.fromEntries(cf.lines.filter(isInvesting).map(l=>[l.code,l])), row=(...v)=>formatted({6:"0%"},...v), t=C.total; let capexShown=false;
  const rows=[["Account","Name",longMonth(period),"Year to date","Yearly budget","Budget to date","Used",notes]];
  for(const l of cf.lines){
    if(isInvesting(l)){ if(!capexShown)rows.push(...C.cats.map(c=>row(c.code,c.name||capexNames[c.code]||"",inFile[c.code]?inFile[c.code].month:0,inFile[c.code]?inFile[c.code].ytd:0,c.yb||null,c.yb?c.tr:null,c.yb?c.pctY:null,fullNote(c.code)))); capexShown=true; continue; }
    if(l.kind==="section"||l.kind==="sub"){ rows.push(["",l.label]); continue; }
    const budget=/^TOTAL INVESTING ACTIVITIES/.test(l.label);
    rows.push(row(l.code||"",l.code?l.name:l.label,l.month,l.ytd,...(budget&&t.yb?[t.yb,t.tr,t.pctY]:[null,null,null]),fullNote(l.key)));
    if(budget&&t.pb)rows.push(...Object.entries(C.projects).map(([k,v])=>["",`Project ${k}`,null,null,v,v/12*C.pm]),row("","Total CapEx with projects",-t.thisMonth,-t.ytd,t.ya,t.ta,t.pctYA));
  }
  return rows;
}
async function exportExcel(){
  const XLSX=await library("xlsx"), bytes=XLSX.write(buildWorkbook(XLSX),{bookType:"xlsx",type:"array"});
  await saveFile(exportName("xlsx"),new Blob([bytes],{type:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}));
}

/* ---------- PDF: every tab as pictures on US Letter pages, landscape ---------- */
const PAGE={margin:28,head:30,foot:18,width:1160};
/* A tab in the hidden frame, with every group open and nothing to click. As wide as its widest table. */
function drawPdfTab(doc,tab){
  const box=doc.createElement("div"); box.className="wrap"; put(box,VIEWS[tab](ctx)); doc.body.replaceChildren(box);
  for(const tr of $$("tbody tr",box))tr.hidden=tr.classList.contains("none");
  box.style.width=PAGE.width+"px"; box.style.width=Math.max(PAGE.width,...$$("table",box).map(t=>t.offsetWidth+2))+"px";
  // A chart becomes a picture of its own, without the page's styles, so every shape carries its own look.
  for(const chart of $$("svg",box)){ const {width,height}=chart.getBoundingClientRect(); chart.setAttribute("width",width); chart.setAttribute("height",height);
    for(const el of $$("*",chart)){ const look=doc.defaultView.getComputedStyle(el); for(const k of ["fill","stroke","strokeWidth","strokeLinejoin","fontFamily","fontSize","fontWeight","paintOrder"])el.style[k]=look[k]; } }
  return box;
}
/* Where pages end: below a card if one ends on the lower part of the page, otherwise below a table row.
   Never through a line of figures, below a heading, or between a table and its last line. */
function pageEnds(box,height,room){
  const top=box.getBoundingClientRect().top, bottoms=all=>all.map(el=>el.getBoundingClientRect().bottom-top).sort((a,b)=>a-b), ends=[];
  const cards=bottoms($$(".card",box)), rows=bottoms($$("tbody",box).flatMap(body=>[...body.rows].filter(tr=>!tr.hidden).slice(0,-1)));
  for(let start=0;start<height-2;start=ends.at(-1)){
    const left=height-start; if(left<=room){ ends.push(height); break; }
    const last=(cuts,from,to)=>cuts.filter(y=>y>start+from&&y<=start+to).at(-1);
    // When little more than a page is left, the last two pages share it.
    ends.push(last(cards,room*.55,room)||last(rows,room*.35,left<room*1.3?left/2+room*.08:room)||start+room);
  }
  return ends;
}
async function exportPdf(){
  const html2canvas=await library("html2canvas"), jsPDF=await library("jspdf");
  const pdf=new jsPDF({orientation:"landscape",unit:"pt",format:"letter",compress:true}), width=pdf.internal.pageSize.getWidth(), height=pdf.internal.pageSize.getHeight();
  const status=REPORT?REPORT.version?`Final ${versionName(REPORT.version)}`:"Draft":"", {margin,head,foot}=PAGE, inner=width-2*margin; let first=true;
  const write=(size,color,style,text,x,y,options)=>{ pdf.setFont("helvetica",style); pdf.setFontSize(size); pdf.setTextColor(...color); pdf.text(text,x,y,options); };
  const frame=document.createElement("iframe"); frame.tabIndex=-1; frame.setAttribute("aria-hidden","true"); frame.style.cssText="position:fixed;left:-20000px;top:0;width:1200px;height:900px;border:0";
  try{
    await new Promise(done=>{ frame.onload=done; frame.srcdoc='<!doctype html><html class="pdf"><head></head><body></body></html>'; document.body.append(frame); });
    const doc=frame.contentDocument, style=doc.createElement("style"); style.textContent=$("style").textContent; doc.head.append(style);
    for(const [tab,title] of TABS){
      if(!{summary:ctx.T,t12:ctx.T,bva:ctx.B,cash:ctx.C&&ctx.C.has,del:ctx.D,charts:ctx.T}[tab])continue;
      const box=drawPdfTab(doc,tab), wide=box.scrollWidth, scale=Math.min(1.8,2100/wide), color=doc.defaultView.getComputedStyle(doc.body).backgroundColor;
      const picture=await html2canvas(box,{scale,backgroundColor:color,logging:false,windowWidth:Math.max(1200,wide),scrollX:0,scrollY:0});
      const ratio=inner/wide, tall=picture.height/scale, ends=pageEnds(box,tall,(height-2*margin-head-foot)/ratio); let start=0;
      for(const end of ends){
        const part=document.createElement("canvas"); part.width=picture.width; part.height=Math.ceil((end-start)*scale);
        part.getContext("2d").drawImage(picture,0,Math.floor(start*scale),picture.width,part.height,0,0,picture.width,part.height);
        if(!first)pdf.addPage(); first=false;
        write(11,[15,23,42],"bold",ctx.name,margin,margin+10);
        write(9,[91,107,128],"normal",[title+(start?" (continued)":""),longMonth(ctx.period),tab==="del"&&snapshotDay(data.dq.data),status].filter(Boolean).join(" · "),margin,margin+22);
        pdf.addImage(part.toDataURL("image/jpeg",.88),"JPEG",margin,margin+head,inner,(end-start)*ratio,undefined,"FAST");
        start=end;
      }
    }
  }finally{ frame.remove(); }
  const pages=pdf.getNumberOfPages(), today=new Date().toLocaleDateString("en-US");
  for(let i=1;i<=pages;i++){ pdf.setPage(i); write(8,[91,107,128],"normal",`SNS Monthly Reports · exported ${today}`,margin,height-margin+6); write(8,[91,107,128],"normal",`Page ${i} of ${pages}`,width-margin,height-margin+6,{align:"right"}); }
  await saveFile(exportName("pdf"),new Blob([pdf.output("arraybuffer")],{type:"application/pdf"}));
}
