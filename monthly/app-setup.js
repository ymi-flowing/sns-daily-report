/* Setup: the EQ file and the CapEx budgets in use, and what each property has from them or typed.
   app-settings.js is the page of one property. */

const setup={data:null,trouble:""};   // data: as /api/monthly_setup gives it
async function loadSetup(){ setup.data=await (await request("/api/monthly_setup",null,60)).json(); }
/* What engine.js needs to work out a property's settings, as a report of that month would. */
function stateFor(property,month,settings){
  const {files,workbooks}=setup.data, year=month.slice(0,4), eq=files.eq, capex=files.capex[year];
  return {property,month,settings,notes:{},capexHistory:{},eq:eq?{at:eq.at,workbook:workbooks.eq}:null,capex:capex?{year:+year,at:capex.at,workbook:workbooks.capex[year]}:null};
}
const budgetTotal=S=>sum(Object.values(S.capexBudget))+sum(Object.values(S.capexProjects||{}));

function viewSetup(){
  if(!setup.data)return h`<section class="card">${setup.trouble?tryAgain(setup.trouble,"setup"):loading()}</section>`;
  const {files,settings}=setup.data, years=Object.keys(files.capex).sort().reverse(), month=lastMonth(), year=years[0]||month.slice(0,4);
  const card=(title,file)=>h`<section class="card"><div class="top"><div class="grow"><h2>${title}</h2><p class="meta">${file?`${file.file}, updated ${dayOf(file.at)}`:"No file yet"}</p></div></div></section>`;
  const missing=h`<span class="chip warn">Missing</span>`;
  const row=property=>{
    const own=settings[property.code]||{}, state=stateFor(property,month,own), S=buildSettings(state), inFile=stateEqRow(state), has=key=>inFile||typedValue((own.typed||{})[key],state.eq,inFile)!=null;
    const budgetState=stateFor(property,ym(year,1),own), hasBudget=stateCapex(budgetState).col||typedBudgetOf(own.typed||{},year), pref=prefFor(S,month);
    return h`<tr><th scope="row" class="key"><a href="#setup/${property.code}">${property.name}</a>${isUnsaved(property.code)?h` <span class="chip warn">Not saved</span>`:""}</th><td class="l">${regionChip(property.region)}</td>
      <td>${has("equity")?usd(S.equity):missing}</td><td>${has("units")?WHOLE.format(S.units):missing}</td><td>${pref?usd(pref):inFile||has("prefAmount")?h`<span class="mut">None</span>`:missing}</td><td>${hasBudget?usd(budgetTotal(buildSettings(budgetState))):missing}</td></tr>`;
  };
  return h`${setup.trouble?h`<div class="card notice bad" role="alert"><p class="grow">${sentence(setup.trouble)}</p><button type="button" class="btn sm" id="try-again" data-do="setup">Try again</button></div>`:""}
    <div class="two">${card("EQ Unit file",files.eq)}${(years.length?years:[year]).map(y=>card(`CapEx budget ${y}`,files.capex[y]))}</div>
    ${section("What each property has","",scroller("What each property has",h`<table class="big"><thead><tr>${col("Property")}${col("Region","l")}${col("Equity")}${col("Units")}${col("Pref per month")}${col(`CapEx budget ${year}`)}</tr></thead><tbody>${app.properties.map(row)}</tbody></table>`))}`;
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
VIEWS.setup={title:"Setup",seen:openSetup,open(){
  put($("#view"),h`<div class="stack" id="setup"></div><div class="acts end"><button type="button" class="link" id="sign-out" data-do="sign-out">Sign out</button></div>`);
  openSetup();
}};
