/* Setup: the EQ file and the CapEx budgets in use, and what each property has from them or typed.
   app-settings.js is the page of one property. */

const setup={data:null,trouble:"",year:null};   // data: as /api/monthly_setup gives it. year: the one chosen for the budgets
async function loadSetup(){ setup.data=await (await request("/api/monthly_setup",null,60)).json(); }
/* What engine.js needs to work out a property's settings, as a report of that month would. */
function stateFor(property,month,settings){
  const {files,workbooks}=setup.data, year=month.slice(0,4), eq=files.eq, capex=files.capex[year];
  return {property,month,settings,notes:{},capexHistory:{},eq:eq?{at:eq.at,workbook:workbooks.eq}:null,capex:capex?{year:+year,at:capex.at,workbook:workbooks.capex[year]}:null};
}
const budgetTotal=S=>sum(Object.values(S.capexBudget))+sum(Object.values(S.capexProjects||{}));

/* What a report would use for a property, and which of it is typed. The pref is that of last month, the budget that of the year. */
function worksWith(property,year){
  const settings=setup.data.settings[property.code]||{}, typed=settings.typed||{}, state=stateFor(property,lastMonth(),settings), row=stateEqRow(state), S=buildSettings(state);
  const isTyped=key=>typedValue(typed[key],state.eq,row)!=null, has=key=>!!row||isTyped(key);
  const ofYear=stateFor(property,ym(year,1),settings), {book,col}=stateCapex(ofYear), budgetTyped=typedValue(typedBudgetOf(typed,year),ofYear.capex,col)!=null;
  return {property,S,isTyped,has,B:buildSettings(ofYear),hasBudget:!!col||budgetTyped,budgetTyped,names:book?book.names:{}};
}
const typedMark=typed=>typed?h`<span class="chip off">Typed</span> `:"";
function propertyRow({property,S,isTyped,has,B,hasBudget,budgetTyped}){
  const none=h`<span class="mut">None</span>`, dash=h`<span class="mut">–</span>`, rates=prefRates(S), pref=prefFor(S,lastMonth()), hasPref=rates.length>0&&!!S.prefAmount;
  const show=(key,text)=>h`<td>${has(key)?h`${typedMark(isTyped(key))}${text}`:h`<span class="chip warn">Missing</span>`}</td>`;
  return h`<tr><th scope="row" class="key"><a href="#setup/${property.code}">${property.name}</a>${isUnsaved(property.code)?h` <span class="chip warn">Not saved</span>`:""}</th><td class="l">${regionChip(property.region)}</td>
    ${show("equity",usd(S.equity))}${show("units",WHOLE.format(S.units))}${show("prefRates",rates.length?rates.map(r=>`${+(r*100).toFixed(4)}%`).join(" + "):none)}${show("prefAmount",S.prefAmount?usd(S.prefAmount):none)}
    <td class="l">${hasPref?h`${typedMark(isTyped("prefBasis"))}${S.prefBasis==="actual/360"?"By days":"Monthly"}`:dash}</td><td>${pref?usd(pref,true):dash}</td>
    <td>${hasBudget?h`${typedMark(budgetTyped)}${usd(budgetTotal(B))}`:h`<span class="chip warn">Missing</span>`}</td></tr>`;
}
/* The 1750 accounts by property, then the projects and the totals. */
function budgetTable(all,year,years){
  const codes=[...new Set(all.flatMap(p=>[...Object.keys(p.names),...Object.keys(p.B.capexBudget)]))].sort(), projects=[...new Set(all.flatMap(p=>Object.keys(p.B.capexProjects||{})))].sort(), names=Object.assign({},...all.map(p=>p.names));
  const line=(name,valueOf,cls="")=>h`<tr class="${cls}"><th scope="row">${name}</th>${all.map(p=>cell(p.hasBudget?money(valueOf(p.B)):"–",p.hasBudget?"":"mut"))}</tr>`, empty=code=>all.every(p=>!p.B.capexBudget[code]);
  return section("CapEx budget",year,codes.length?scroller(`CapEx budget ${year} by account`,h`<table class="by-property"><thead><tr>${col("Account")}${all.map(p=>col(h`${p.property.name}${p.budgetTyped?h` <span class="chip off">Typed</span>`:""}`))}</tr></thead><tbody>
      ${codes.map(code=>line(h`<span class="code">${code}</span>${names[code]||""}`,B=>B.capexBudget[code]||0,empty(code)?"mut":""))}${line("Total accounts",B=>sum(Object.values(B.capexBudget)),"sum")}
      ${projects.map(name=>line(`Project ${name}`,B=>(B.capexProjects||{})[name]||0))}${line("Total with projects",budgetTotal,"sum")}</tbody></table>`):h`<p class="empty">There is no CapEx budget for ${year} yet.</p>`,
    years.length>1?select("budget-year",years.map(y=>[y,y]),year,"Year of the CapEx budget"):"");
}
function viewSetup(){
  if(!setup.data)return h`<section class="card">${setup.trouble?tryAgain(setup.trouble,"setup"):loading()}</section>`;
  const {files,settings}=setup.data, uploaded=Object.keys(files.capex), typed=Object.values(settings).flatMap(s=>Object.keys(s.typed?.capexBudget||{}).filter(y=>typedBudgetOf(s.typed,y)));
  const years=[...new Set([...uploaded,...typed])].sort().reverse(); if(!years.length)years.push(lastMonth().slice(0,4));
  const year=years.includes(setup.year)?setup.year:years[0], all=app.properties.map(p=>worksWith(p,year));
  const card=(title,file)=>h`<section class="card"><div class="top"><div class="grow"><h2>${title}</h2><p class="meta">${file?`${file.file}, updated ${dayOf(file.at)}`:"No file yet"}</p></div></div></section>`;
  return h`${setup.trouble?h`<div class="card notice bad" role="alert"><p class="grow">${sentence(setup.trouble)}</p><button type="button" class="btn sm" id="try-again" data-do="setup">Try again</button></div>`:""}
    <div class="two">${card("EQ Unit file",files.eq)}${years.map(y=>card(`CapEx budget ${y}`,files.capex[y]))}</div>
    ${section("What each property has","",h`${scroller("What each property has",h`<table class="big"><thead><tr>${col("Property")}${col("Region","l")}${col("Equity")}${col("Units")}${col("Pref rates")}${col("Pref amount")}${col("Pref interest","l")}${col("Pref per month")}${col(`CapEx budget ${year}`)}</tr></thead><tbody>${all.map(propertyRow)}</tbody></table>`)}
      <p class="foot">Pref per month is for ${longMonth(lastMonth())}. The CapEx budget includes the projects.</p>`)}
    ${budgetTable(all,year,years)}`;
}
function drawSetup(){ if(app.view==="setup")redraw($("#setup"),viewSetup()); }
async function openSetup(){ setup.trouble=""; drawSetup(); try{ await loadSetup(); }catch(e){ setup.trouble=e.message; } drawSetup(); }
Object.assign(ACTIONS,{
  setup:openSetup,
  async "sign-out"(){
    const waiting=[...edits.keys()].filter(isUnsaved); if(waiting.length){ say(`Save or discard your changes first: ${waiting.map(nameOf).join(", ")}.`,true); return; }
    let answer; try{ answer=await fetch("/api/monthly_session",{method:"DELETE",headers:{"X-Monthly":"1"}}); }catch(_){ /* no answer */ }
    if(!answer||!answer.ok){ say("You are still signed in: the server could not be reached. Try again.",true); return; }
    app.signedOut=true; location.replace("/monthly.html");
  },
});
document.addEventListener("change",e=>{ if(e.target.id==="budget-year"){ setup.year=e.target.value; drawSetup(); } });
VIEWS.setup={title:"Setup",seen:openSetup,open(){
  put($("#view"),h`<div class="stack" id="setup"></div><div class="acts end"><button type="button" class="link" id="sign-out" data-do="sign-out">Sign out</button></div>`);
  openSetup();
}};
