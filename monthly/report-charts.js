/* Charts as inline SVG: one scale each, a label on every value, a full-screen button on every card. */

const PLOT={width:680,wide:1400,height:230,top:22,side:6};
const tip=lines=>lines.filter(Boolean).join("\n");
const known=values=>values.filter(v=>!missing(v));
/* The plot area, the month names and up to two rows of text under each month: rows is [[label, texts], ...]. */
function plotFrame(labels,rows=[],width=PLOT.width){
  const wide=width===PLOT.wide, height=PLOT.height+(wide?30:0)+15*Math.max(0,rows.length-1), bottom=height-(wide&&!rows.length?24:38)-15*Math.max(0,rows.length-1), step=(width-2*PLOT.side)/labels.length;
  const mid=i=>PLOT.side+step*(i+.5);
  const lines=[0,.5,1].map(part=>h`<line class="grid" x1="${PLOT.side}" x2="${width-PLOT.side}" y1="${PLOT.top+(bottom-PLOT.top)*part}" y2="${PLOT.top+(bottom-PLOT.top)*part}"/>`);
  const names=labels.map((t,i)=>h`<text x="${mid(i)}" y="${bottom+16}" text-anchor="middle">${t}</text>${rows.map(([,texts],r)=>texts[i]?h`<text class="val" x="${mid(i)}" y="${bottom+31+15*r}" text-anchor="middle">${texts[i]}</text>`:"")}`);
  const hits=lineOf=>labels.map((t,i)=>h`<rect class="hit" x="${mid(i)-step/2}" y="0" width="${step}" height="${height}" data-tip="${tip([t,...[].concat(lineOf(i)),...rows.map(([label,texts])=>texts[i]&&`${label} ${texts[i]}`)])}"/>`);
  return {width,height,bottom,step,mid,lines,names,hits};
}
const svg=(name,f,...content)=>h`<svg viewBox="0 0 ${f.width} ${f.height}" role="img" aria-label="${name} by month">${content}</svg>`;
/* A scale that always holds zero; share is how much room to leave past the highest and lowest value. */
function zeroScale(values,bottom,share=1.08){
  const high=Math.max(0,...known(values))*share, low=Math.min(0,...known(values))*1.2, span=(high-low)||1;
  return v=>PLOT.top+(bottom-PLOT.top)*(high-v)/span;
}
/* A bar from zero to its value, rounded at the far end. */
function bar(x,width,zero,end,fill){
  const r=Math.min(4,Math.abs(zero-end)), up=end<=zero, turn=up?-r:r;
  return h`<path d="M${x},${zero}V${end-turn}q0,${turn} ${r},${turn}h${width-2*r}q${r},0 ${r},${-turn}V${zero}z" fill="var(${fill})"/>`;
}
const valueLabel=(x,y,v,text,cls)=>h`<text class="${cls}" x="${x}" y="${v<0?y+14:y-6}" text-anchor="middle">${text}</text>`;

const average=values=>{ const all=known(values); return all.length?sum(all)/all.length:null; };
const averageLine=(v,y,f)=>missing(v)?"":h`<line class="avg" x1="${PLOT.side}" x2="${f.width-PLOT.side}" y1="${y(v)}" y2="${y(v)}" stroke="var(--c3)" stroke-width="1.6" stroke-dasharray="0.1 4.5" stroke-linecap="round" opacity=".85"/>`;
/* mean: draws the average as a dotted line behind the bars. */
function barChart({name,labels,values,show=kilo,exact=usd,under=[],mean}){
  const f=plotFrame(labels,under), y=zeroScale(values,f.bottom), width=Math.min(24,f.step*.6), last=labels.length-1;
  return svg(name,f,f.lines,mean?averageLine(average(values),y,f):"",values.map((v,i)=>missing(v)?"":bar(f.mid(i)-width/2,width,y(0),y(v),i===last?"--c1":"--c1soft")),
    values.map((v,i)=>missing(v)?"":valueLabel(f.mid(i),y(v),v,show(v),(mean?"pt ":"")+(i===last?"hi":"val"))),
    f.names,f.hits(i=>`${name} ${exact(values[i])}`));
}
/* budget: one value per month. The same value all year is written once, otherwise under each month. */
function lineChart({name,labels,values,budget=[],under=[],show=pct,mean}){
  const all=known([...values,...budget]); if(!all.length)return h`<p class="empty">No figures yet.</p>`;
  const steady=budgetIsSteady(budget), rows=known(budget).length&&!steady?[["Budget",budget.map(v=>missing(v)?"":show(v))],...under]:under;
  const f=plotFrame(labels,rows), room=(Math.max(...all)-Math.min(...all)||.01)*.25, high=Math.max(...all)+room, low=Math.min(...all)-room;
  const y=v=>PLOT.top+(f.bottom-PLOT.top)*(high-v)/(high-low), last=labels.length-1;
  const dashes=budget.map((v,i)=>missing(v)?"":h`<line x1="${f.mid(i)-f.step/2}" x2="${f.mid(i)+f.step/2}" y1="${y(v)}" y2="${y(v)}" stroke="var(--good)" stroke-width="1" stroke-dasharray="6 4"/>`);
  const segments=[]; values.forEach((v,i)=>{ if(missing(v))return; if(!i||missing(values[i-1]))segments.push([]); segments.at(-1).push(`${f.mid(i)},${y(v)}`); });
  const point=(v,i)=>{ if(missing(v))return "";
    const before=values[i-1], after=values[i+1], falls=before>v&&after<v, climbs=before<v&&after>v, dip=!(before<v)&&!(after<v)&&(before>v||after>v);
    return h`<circle cx="${f.mid(i)}" cy="${y(v)}" r="${i===last?5:4}" fill="var(--c1)" stroke="var(--card)" stroke-width="2"/>
      <text class="pt ${i===last?"hi":"val"}" x="${f.mid(i)+(falls?13:climbs?-13:0)}" y="${y(v)+(dip?19:-10)}" text-anchor="middle">${show(v)}</text>`; };
  return svg(name,f,f.lines,mean?averageLine(average(values),y,f):"",dashes,steady?h`<text class="pt" x="${PLOT.side}" y="${y(budget[0])-7}">Budget ${show(budget[0])}</text>`:"",
    segments.map(s=>h`<polyline points="${s.join(" ")}" fill="none" stroke="var(--c1)" stroke-width="2" stroke-linejoin="round"/>`),values.map(point),f.names,
    f.hits(i=>[`${name} ${show(values[i])}`,steady&&`Budget ${show(budget[i])}`]));
}
const budgetIsSteady=budget=>budget.length>0&&budget.every(v=>v!=null&&v===budget[0]);
/* Several bars a month next to each other. series: [[name, values, color], ...] */
function groupChart({name,labels,series}){
  const f=plotFrame(labels,[],PLOT.wide), y=zeroScale(series.flatMap(s=>s[1]),f.bottom,1.06), width=22, pitch=36, last=labels.length-1;
  return svg(name,f,f.lines,labels.map((_,i)=>series.map(([,values,color],j)=>{ const x=f.mid(i)+(j-(series.length-1)/2)*pitch, v=values[i];
    return missing(v)?"":h`${bar(x-width/2,width,y(0),y(v),color)}${valueLabel(x,y(v),v,kilo(v),i===last?"hi":"val")}`; })),f.names,
    f.hits(i=>series.map(([label,values])=>`${label} ${usd(values[i])}`)));
}
/* Two counts on top of each other, each written inside its part, with the total above. */
function stackChart({name,labels,series,under}){
  const [[lowName,low,lowColor],[highName,high,highColor]]=series, totals=labels.map((_,i)=>missing(low[i])&&missing(high[i])?null:(low[i]||0)+(high[i]||0));
  const f=plotFrame(labels,under,PLOT.wide), y=zeroScale(totals,f.bottom,1.1), width=36;
  const inside=(x,from,to,v)=>from-to>=14?h`<text class="on" x="${x}" y="${(from+to)/2+4}" text-anchor="middle">${v}</text>`:"";
  return svg(name,f,f.lines,totals.map((t,i)=>{ if(!t)return ""; const x=f.mid(i), a=y(low[i]||0), b=y(t);
    return h`<rect x="${x-width/2}" y="${a}" width="${width}" height="${y(0)-a}" fill="var(${lowColor})"/>${high[i]?bar(x-width/2,width,a-2,Math.min(a-2,b),highColor):""}${inside(x,y(0),a,low[i])}${inside(x,a-2,b,high[i])}${valueLabel(x,b,t,t,"val")}`; }),
    f.names,f.hits(i=>[`${lowName} ${low[i]??"—"}`,`${highName} ${high[i]??"—"}`]));
}
/* steps: [name, count, remark] */
function funnelChart(steps){
  const f={width:PLOT.width,height:PLOT.height}, most=Math.max(1,...known(steps.map(s=>s[1])));
  return h`<svg viewBox="0 0 ${f.width} ${f.height}" role="img" aria-label="Leasing funnel">${steps.map(([name,v,remark],i)=>{ const y=30+i*62, w=Math.max(8,(v||0)/most*330);
    return h`<text class="val" x="${PLOT.side}" y="${y+15}">${name}</text><path d="M100,${y}h${w-4}q4,0 4,4v14q0,4 -4,4h${4-w}z" fill="var(--c1)"/><text class="hi" x="${108+w}" y="${y+15}">${v??"—"}</text>${remark?h`<text x="${140+w}" y="${y+15}">${remark}</text>`:""}`; })}</svg>`;
}

/* ---------- cards ---------- */
const legend=items=>h`<div class="leg">${items.map(([name,color,cls])=>h`<span><i class="${cls||""}" style="${cls?"border-color":"background"}:var(${color})"></i>${name}</span>`)}</div>`;
/* foot: [name, average] for the line below the chart. */
const chartCard=(title,sub,chart,{marks=[],wide,foot=[]}={})=>h`<section class="card chart ${wide?"wide":""}"><div class="head"><h2 class="grow">${title}${sub?h` <span>${sub}</span>`:""}</h2>${marks.length?legend(marks):""}
  <button type="button" class="btn sm sq" data-do="full" aria-label="${title}, full screen" data-hint="Full screen">${icon("full")}</button></div><div class="plot">${chart}</div>${foot.length?h`<p class="foot">Average by month: ${foot.map(([what,v],i)=>h`${i?", ":""}${what?`${what} `:""}<strong>${v}</strong>`)}</p>`:""}</section>`;
function openFullScreen(card){
  const dialog=document.createElement("dialog"); dialog.className=`card full ${card.classList.contains("wide")?"wide":""}`; dialog.setAttribute("aria-label",$("h2",card).textContent);
  dialog.append(...[...card.children].map(c=>c.cloneNode(true)));
  const close=$("[data-do=full]",dialog); close.dataset.do="full-close"; close.setAttribute("aria-label","Close full screen"); close.dataset.hint="Close"; put(close,icon("close"));
  const zoom=document.createElement("span"); zoom.className="acts tight"; zoom.id="zoom"; close.before(zoom); drawZoom(zoom,1);
  dialog.addEventListener("wheel",e=>{ if(!e.ctrlKey)return; e.preventDefault(); zoomChart(dialog,e.deltaY<0?1:-1,e.clientX); },{passive:false});   // also a pinch on a touch pad
  dialog.addEventListener("keydown",e=>{ const by={"+":1,"=":1,"-":-1,"0":0}[e.key]; if(by!=null&&!e.ctrlKey&&!e.metaKey)zoomChart(dialog,by); });
  dialog.addEventListener("close",()=>dialog.remove());
  document.body.append(dialog); dialog.showModal();
}
ACTIONS["full-close"]=el=>el.closest("dialog").close();
const ZOOMS=[1,1.5,2,3,4];
function drawZoom(box,now){
  const button=(by,name,face,off)=>h`<button type="button" class="btn sm ${by?"sq":""}" id="zoom-${by}" data-do="zoom" data-by="${by}" aria-label="${name}" data-hint="${name}" ${off?h`disabled`:""}>${face}</button>`;
  const had=box.contains(document.activeElement)&&document.activeElement.id; put(box,h`${button(-1,"Zoom out",icon("minus"),now===ZOOMS[0])}${button(0,"Fit to the screen",`${now*100}%`)}${button(1,"Zoom in",icon("plus"),now===ZOOMS.at(-1))}`);
  if(had){ const again=document.getElementById(had); (again.disabled?$("#zoom-0"):again).focus(); }
}
/* by: a step in or out, 0 for all of the chart. What is at x, or else in the middle, stays where it is. */
function zoomChart(dialog,by,x){
  const plot=$(".plot",dialog), chart=$("svg",plot), now=+dialog.dataset.zoom||1, next=by?ZOOMS[Math.max(0,Math.min(ZOOMS.length-1,ZOOMS.indexOf(now)+by))]:1; if(next===now)return;
  const box=plot.getBoundingClientRect(), at=x==null?box.width/2:x-box.left, there=(plot.scrollLeft+at)/plot.scrollWidth, width=chart.getBoundingClientRect().width/now*next; hideTip();
  dialog.dataset.zoom=next; chart.style.cssText=next>1?`width:${width}px;min-width:${width}px;max-height:none`:""; drawZoom($("#zoom"),next);
  plot.scrollLeft=there*plot.scrollWidth-at; plot.scrollTop=(plot.scrollHeight-plot.clientHeight)/2;
}
ACTIONS.zoom=el=>zoomChart(el.closest("dialog"),+el.dataset.by);

/* The budget occupancy: from the leasing figures, and for the report month otherwise from the Budget Variance. */
function budgetOccupancy({S,T,B}){
  const leasing=(S.leasing&&S.leasing.months)||{};
  return T.months.map((m,i)=>{ if(leasing[m]&&leasing[m].budgetOcc!=null)return leasing[m].budgetOcc;
    const income=B&&B.L["4100-9999"], vacancy=B&&B.L["4200-0010"];
    return i===T.months.length-1&&income&&vacancy&&income.month.budget?1+vacancy.month.budget/income.month.budget:null; });
}
const occupancyChart=(all,mean)=>lineChart({name:"Occupancy",mean,labels:all.T.months.map(shortMonth),values:all.T.byMonth.map(m=>m.occupancy),budget:budgetOccupancy(all)});
function occupancyLegend(all){ const budget=budgetOccupancy(all); return {marks:known(budget).length&&!budgetIsSteady(budget)?[["Budget, below each month","--good","dash"]]:[]}; }

/* ---------- Charts tab ---------- */
function viewCharts({S,T,B,C}){
  if(!T)return need("t12");
  const labels=T.months.map(shortMonth), row=k=>T.row(k), leasing=S.leasing||{}, of=f=>T.months.map(m=>{ const v=(leasing.months||{})[m]; return v&&v[f]!=null?v[f]:null; });
  const prospects=of("prospects"), signed=of("signed"), applicants=of("applicants"), renewals=of("renewals"), notices=of("ntv");
  const some=values=>values.some(v=>v!=null), where=REPORT?"Setup":"Files", series=[["Income",row("TOTAL INCOME"),"--c1"],["Expense",row("TOTAL EXPENSE"),"--c2"],["NOI",row("NET OPERATING INCOME"),"--c3"]];
  const line=["Average","--c3","thin"], vacancy=row("4200-0010").map(v=>-v), mean=(values,show)=>[["",show(average(values))]], {marks}=occupancyLegend({S,T,B}), ratio=f=>T.byMonth.map(m=>m[f]);
  const out=[chartCard("Income, expense and NOI","by month",groupChart({name:"Income, expense and NOI",labels,series}),{wide:true,marks:series.map(([n,,c])=>[n,c]),foot:series.map(([n,values])=>[n,usd(average(values))])}),
    chartCard("Economic occupancy","against budget",occupancyChart({S,T,B},true),{marks:[...marks,line],foot:mean(ratio("occupancy"),v=>pct(v))}),
    chartCard("Vacancy loss","with % of rental income",barChart({name:"Vacancy loss",mean:true,labels,values:vacancy,under:[["Of rental income",T.byMonth.map(m=>pct(m.vacancy))]]}),{marks:[line],foot:[["",usd(average(vacancy))],["or",`${pct(average(ratio("vacancy")))} of rental income`]]}),
    chartCard("Expense ratio",S.units?"expenses ÷ income, with yearly cost per unit below":"expenses ÷ income",lineChart({name:"Expense ratio",mean:true,labels,values:T.byMonth.map(m=>m.opex),under:S.units?[["Per unit a year",row("TOTAL EXPENSE").map(v=>usd(v/S.units*12))]]:[]}),{marks:[line],foot:mean(ratio("opex"),v=>pct(v))}),
    S.equity?chartCard("Return on equity",`net income × 12, on ${usd(S.equity)}, with net income below`,barChart({name:"Return",mean:true,labels,values:T.byMonth.map(m=>m.roe),show:v=>pct(v),exact:v=>pct(v,2),under:[["Net income",row("NET INCOME").map(kilo)]]}),{marks:[line],foot:mean(ratio("roe"),v=>pct(v,2))})
      :h`<section class="card empty"><h2>Return on equity</h2><p>Enter the equity in ${where} to see this chart.</p></section>`];
  if(some(prospects)){
    const at=prospects.findLastIndex(v=>v!=null), p=prospects[at], a=applicants[at], s=signed[at], share=(x,y,of,digits=1)=>x!=null&&y?`${pct(x/y,digits)} of ${of}`:"";
    out.push(chartCard("Prospects","by month, with signed leases below",barChart({name:"Prospects",labels,values:prospects,show:String,exact:String,
        under:[["Signed",signed.map(v=>v==null?"":`${v} signed`)],["Conversion",signed.map((v,i)=>v!=null&&prospects[i]?pct(v/prospects[i]):"")]]})),
      chartCard("Leasing funnel",s?`${onlyMonth(T.months[at])}, 1 signed lease for every ${(p/s).toFixed(1)} prospects`:onlyMonth(T.months[at]),
        funnelChart([["Prospects",p],...(a==null?[]:[["Applicants",a,share(a,p,"prospects")]]),["Signed",s,[a==null?"":share(s,a,"applicants"),share(s,p,"prospects",2)].filter(Boolean).join(", ")]])));
  }
  if(some(renewals)||some(notices)){
    const targets=[["last year",leasing.prior],["budget",leasing.budget]].filter(([,v])=>v!=null).map(([n,v])=>`${n} ${pct(v,0)}`), counts=[["Renewed",renewals,"--c1"],["Notice to vacate",notices,"--c2"]];
    const rate=renewals.map((r,i)=>r!=null&&notices[i]!=null&&r+notices[i]?pct(r/(r+notices[i]),0):"");
    out.push(chartCard("Renewals and notices",["with renewal rate",...targets].join(", "),stackChart({name:"Renewals and notices",labels,series:counts,under:[["Renewal rate",rate]]}),{wide:true,marks:counts.map(([n,,c])=>[n,c])}));
  }
  if(!some(prospects)||!some(renewals)&&!some(notices))out.push(h`<section class="card empty wide"><h2>Leasing charts</h2><p>${REPORT?"Prospects, renewals and the leasing funnel need the leasing figures from Setup.":"Prospects, renewals and the leasing funnel need the monthly leasing workbook. Add it in Files."}</p></section>`);
  return h`<div class="two">${out}</div>`;
}
