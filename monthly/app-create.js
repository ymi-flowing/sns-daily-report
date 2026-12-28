/* Create report: starts a run, follows it, and shows where every property stands in a month.
   One report is made at a time, for all properties, so while one is being made nobody can start another. */

const EVERY=10000, GIVE_UP=60000;   // milliseconds: between two looks at a run, and how long a new one may take to show up
const STEPS=["Sign in","Run reports in ResMan","Download","Check files","Build report"];
const CHIPS={final:["good","Final"],draft:["info","Draft"],running:["warn","Running"],failed:["bad","Failed"]};
const statusChip=status=>CHIPS[status]?h`<span class="chip ${CHIPS[status][0]}">${CHIPS[status][1]}</span>`:h`<span class="mut">Not started</span>`;
/* rows: the table of `month`, null while it is not known. busy: the report being made now, whoever asked for it.
   run: the one shown under the form, {id, code, month, status, steps, error}. Until its id is known also asked (when) and
   before (the runs there were, null if that is not known), and its status turns to "lost" when it never shows up.
   open: the properties whose earlier runs are shown. reasons: why a run failed, by its id. */
const create={code:null,month:null,months:[],rows:null,trouble:"",run:null,hitch:"",said:"",busy:null,open:new Set(),reasons:{}};
const isGoing=run=>!!run&&run.status==="running";
const isLocked=()=>isGoing(create.run)||!!create.busy;

/* ---------- what is drawn ---------- */
function drawCreate(){
  if(app.view!=="create")return;
  const {code,month,months,run}=create, making=isGoing(run)&&run.code===code&&run.month===month;
  redraw($("#pick"),h`<div><label class="lab" for="property">Property</label>${select("property",app.properties.map(p=>[p.code,p.name]),code)}</div>
    <div><label class="lab" for="month">Month</label>${select("month",months.length?months.map(m=>[m,longMonth(m)]):[["",create.trouble?"Not loaded":"Loading"]],month)}</div>
    <button type="button" class="btn pri" id="create" data-do="create" ${!month||isLocked()?h`disabled`:""}>${making?"Creating…":"Create report"}</button>`);
  redraw($("#run"),h`${create.said?h`<p class="said" role="alert">${sentence(create.said)}</p>`:""}${run?viewRun(run):""}${create.busy&&!(run&&run.id===create.busy.id)&&!isGoing(run)?viewBusy(create.busy):""}`);
  $("#run").hidden=!$("#run").textContent;
  redraw($("#month-card"),viewMonth());
  const at=run&&run.steps.findIndex(s=>s.state==="running");
  if(run)announce(`${nameOf(run.code)}, ${longMonth(run.month)}. ${isGoing(run)&&at>=0?`Step ${at+1} of ${STEPS.length}, ${STEPS[at]}.`:isGoing(run)?"The report is being made.":runSentence(run)}`);
}
const ONE_AT_A_TIME="Only one report is made at a time, so the next one can start after it.";
const viewBusy=busy=>h`<p><strong>${busy.name}, ${longMonth(busy.month)}</strong> is being made now. This takes about 3 minutes. ${ONE_AT_A_TIME}</p>`;
function runSentence(run){
  if(run.status==="draft")return "The report is ready.";
  if(run.status==="failed")return sentence(run.error?.message||"The run stopped unexpectedly");
  if(run.status==="lost")return "This report did not show up here. Check the table below before you create it again.";
  return `${run.steps.every(s=>s.state==="waiting")?"Getting ready.":"Getting the reports from ResMan."} This takes about 3 minutes, and you can leave this page. ${ONE_AT_A_TIME}`;
}
const askedAndGot=error=>error&&(error.asked||error.got)?h`<dl class="facts">${error.asked?h`<div><dt>Asked for</dt><dd>${error.asked}</dd></div>`:""}${error.got?h`<div><dt>Got</dt><dd>${error.got}</dd></div>`:""}</dl>`:"";
function viewRun(run){
  const again=text=>h`<button type="button" class="btn sm" id="run-again" data-do="run-again" ${isLocked()?h`disabled`:""}>${icon("redo")}${text}</button>`;
  const step=s=>{ const failed=s.state==="failed"||run.status==="failed"&&run.error?.step===s.name, state=failed?"fail":{done:"done",running:"now"}[s.state]||"";
    return h`<li class="${state}" ${state==="now"?h`aria-current="step"`:""}>${s.name}<span class="unseen">${{done:", done",now:", now",fail:", failed"}[state]||""}</span></li>`; };
  return h`<div class="acts"><div class="grow"><p><strong>${nameOf(run.code)}, ${longMonth(run.month)}.</strong> ${runSentence(run)}</p>${run.status==="failed"?askedAndGot(run.error):""}</div>
      ${run.status==="failed"?again("Run again"):run.status==="lost"?again("Create again"):run.status==="draft"?h`<a class="btn sm pri" id="open-run" data-do="open" href="${draftAddress(run.id)}">Open report</a>`:""}</div>
    <ol class="steps">${run.steps.map(step)}</ol>
    ${create.hitch?h`<p class="error" role="alert">${sentence(create.hitch)} <button type="button" class="link" id="look-again" data-do="refresh">Try again</button></p>`:""}`;
}

function viewMonth(){
  const {month,rows,trouble}=create, title=month?longMonth(month):"This month";
  if(!rows)return h`<div class="head"><h2>${title}</h2></div>${trouble?tryAgain(trouble,"refresh"):loading()}`;
  // the run under the form can be newer than the table
  const {run}=create, isNews=r=>run&&run.code===r.code&&run.month===month&&run.status!=="lost"&&(isGoing(run)||![r.runId,...r.earlier.map(e=>e.runId)].includes(run.id));
  const shown=rows.map(r=>isNews(r)?{...r,status:run.status,runId:run.id,now:true}:r);
  const count=(status,text)=>{ const n=shown.filter(r=>r.status===status).length; return n?`${n} ${text}`:""; };
  const counts=[count("final","final"),count("draft","draft"),count("running","running"),count("failed","failed"),count("none","not started")].filter(Boolean);
  return h`<div class="head"><h2 class="grow">${title} <span>${shown.every(r=>r.status==="none")?"Nothing created yet":counts.join(", ")}</span></h2></div>
    ${trouble?h`<div class="notice bad" role="alert"><p class="grow">${sentence(trouble)}</p><button type="button" class="btn sm" id="try-again" data-do="refresh">Try again</button></div>`:""}
    ${scroller(`Reports of ${title}`,h`<table class="big runs"><thead><tr>${col("Property")}${col("Region","l")}${col("Status","l")}${col("Last run","l")}<td></td></tr></thead><tbody>${shown.map(monthRow)}</tbody></table>`)}`;
}
function monthRow(row){
  const {code,status,runId,finalVersion,earlier}=row, what=`${nameOf(code)}, ${longMonth(create.month)}`, time=status==="running"||row.now?"Now":row.lastRun?timeOf(row.lastRun):"";
  const more=earlier.length>0||status==="failed"||finalVersion&&status!=="final", isOpen=more&&create.open.has(code);
  const start=text=>h`<button type="button" class="btn sm" id="start-${code}" data-do="pick" data-code="${code}" aria-label="${text} ${what}" ${isLocked()?h`disabled`:""}>${text}</button>`;
  return h`<tr>${propertyCells(code)}<td class="l">${statusChip(status)}</td>
      <td class="l mut">${more&&time?h`<button type="button" class="tg" id="earlier-${code}" data-do="earlier" data-code="${code}" aria-expanded="${isOpen}" data-hint="Earlier runs">${time}<span class="unseen">, earlier runs</span>${icon("right")}</button>`:time}</td>
      <td>${status==="none"?start("Create"):status==="failed"?start("Run again"):status==="running"?"":reportButtons(status==="final"?finalAddress(code,create.month,finalVersion):draftAddress(runId),what,code)}</td></tr>
    ${isOpen?earlierRows(row,what):""}`;
}
function earlierRows({code,status,runId,finalVersion,earlier},what){
  const line=(name,state,time,button)=>h`<tr class="older"><th scope="row">${name}</th><td></td><td class="l">${statusChip(state)}</td><td class="l mut">${time}</td><td>${button}</td></tr>`, reason=create.reasons[runId];
  return h`${status==="failed"?h`<tr class="older why"><td colspan="5"><div>${reason?h`<p>${sentence(reason.message)}</p>${askedAndGot(reason)}`:"Loading"}</div></td></tr>`:""}
    ${finalVersion&&status!=="final"?line(`Final ${versionName(finalVersion)}`,"final","",openButton(finalAddress(code,create.month,finalVersion),`final ${versionName(finalVersion)} of ${what}`,`${code}-final`)):""}
    ${earlier.map(r=>line("Earlier run",r.status,timeOf(r.at),r.status==="draft"?openButton(draftAddress(r.runId),`the run of ${timeOf(r.at)}, ${what}`,r.runId):""))}`;
}

/* ---------- what is asked ---------- */
const askRuns=async query=>(await request("/api/monthly_runs"+query,null,60)).json();
/* What an answer about a month says, also about the report being made. */
function takeMonth(answer){ Object.assign(create,{months:answer.months,month:answer.month,rows:answer.rows,trouble:""}); takeBusy(answer.busy); }
function takeBusy(busy){
  create.busy=busy||null; if(!busy)return;
  const {run}=create, same=run&&run.code===busy.code&&run.month===busy.month;
  if(isGoing(run)&&run.id==null&&same)create.run={...run,id:busy.id};
  // nothing else is shown under the form: follow what is being made, whoever asked for it
  else if(!run||run.status==="lost")create.run={id:busy.id,code:busy.code,month:busy.month,status:"running",steps:STEPS.map(name=>({name,state:"waiting"})),error:null};
}
let turn=0;   // only the newest choice of a month is shown
async function showMonth(month){
  const mine=++turn; if(month!==create.month)Object.assign(create,{month,rows:null}); create.trouble=""; drawCreate();
  try{ const answer=await askRuns(month?`?month=${month}`:""); if(mine===turn)takeMonth(answer); }
  catch(e){ if(mine===turn)create.trouble=e.message; }
  drawCreate();
}
/* One look at the report being made. When it is over, the table and the buttons follow. Not signed in: no more looks until asked. */
let looking=false, signedOut=false;
async function look(){
  const run=create.run, id=isGoing(run)?run.id:create.busy&&create.busy.id;
  if(looking||!isLocked())return;
  looking=true; signedOut=false;
  try{
    if(id==null)await find(run);
    else{
      const now=await askRuns(`?id=${encodeURIComponent(id)}`);
      if(create.run===run&&run&&run.id===id)create.run={...run,...now};
      create.busy=now.busy&&now.busy.id!==id||now.status==="running"?now.busy:null;
      if(now.status!=="running"){ create.said=""; await showMonth(create.month); }
    }
    create.hitch="";
  }catch(e){
    if(e.status===404){   // that run is gone; a result shown of another run stays
      if(create.run===run&&run&&run.id===id)create.run={...run,status:"failed",error:{message:e.message}};
      create.busy=null; await showMonth(create.month);
    }
    else { create.hitch=e.message; signedOut=e.status===401; }
  }
  looking=false; drawCreate();
  if(id==null&&isGoing(create.run)&&create.run.id!=null)await look();   // found: how far is it?
}
/* GitHub had not listed the new run yet when it was started: looks for it among the runs of its month. Without knowing which
   runs there were before, only the one being made now can be it: any other could be an old one. */
async function find(run){
  const answer=await askRuns(`?month=${run.month}`); if(create.run!==run)return;
  if(answer.month===create.month)takeMonth(answer); else takeBusy(answer.busy);
  if(create.run.id!=null)return;
  const row=answer.rows.find(r=>r.code===run.code), id=run.before&&[row.runId,...row.earlier.map(r=>r.runId)].find(id=>id&&!run.before.includes(id));
  if(id)create.run={...run,id};
  else if(Date.now()-run.asked>=GIVE_UP)create.run={...run,status:"lost"};
}
/* Looks again every ten seconds, only while a report is being made and this view is in front. */
let timer=null;
function follow(){
  clearTimeout(timer);
  timer=setTimeout(async()=>{ if(!watching())return; await look(); if(!signedOut)follow(); },EVERY);
}
const watching=()=>app.view==="create"&&!document.hidden&&isLocked();
async function refresh(month=create.month){ clearTimeout(timer); create.hitch=""; await showMonth(month); await look(); if(watching())follow(); }

async function startRun(code,month){
  if(isLocked())return;
  const row=month===create.month&&create.rows?create.rows.find(r=>r.code===code):null, before=row?[row.runId,...row.earlier.map(r=>r.runId)].filter(Boolean):null;
  const run={id:null,code,month,status:"running",steps:STEPS.map(name=>({name,state:"waiting"})),error:null,asked:Date.now(),before};
  Object.assign(create,{run,code,said:"",hitch:""}); drawCreate(); scrollTo(0,0); $("#run").focus({preventScroll:true});
  try{ const answer=await (await request("/api/monthly_runs",{code,month},60)).json(); create.run={...run,...answer}; create.busy=answer.busy; }
  catch(e){
    Object.assign(create,{run:null,said:e.message}); if(e.body?.busy)takeBusy(e.body.busy);
    if(!e.status)await showMonth(month);   // no answer: it may have been started all the same
  }
  drawCreate();
  if(month!==create.month)showMonth(month);
  if(!watching())return;
  if(create.run.id!=null&&!create.run.asked)await look();   // someone else's: its steps are not known yet
  follow();
}
Object.assign(ACTIONS,{
  refresh:()=>refresh(),
  create:()=>startRun(create.code,create.month),
  pick:el=>startRun(el.dataset.code,create.month),
  "run-again":()=>startRun(create.run.code,create.run.month),
  async earlier(el){
    const {code}=el.dataset, row=create.rows.find(r=>r.code===code); create.open.has(code)?create.open.delete(code):create.open.add(code); drawCreate();
    if(row.status!=="failed"||create.reasons[row.runId]||!create.open.has(code))return;
    try{ create.reasons[row.runId]=(await askRuns(`?id=${encodeURIComponent(row.runId)}`)).error||{message:"The run stopped unexpectedly"}; drawCreate(); }
    catch(e){ create.open.delete(code); drawCreate(); say(sentence(e.message),true); }
  },
});
document.addEventListener("change",e=>{
  if(e.target.id==="property"){ create.code=e.target.value; drawCreate(); }
  if(e.target.id==="month"){ create.open.clear(); refresh(e.target.value); }
});
VIEWS.create={title:"Monthly Reports",seen:()=>refresh(),open(){
  create.code??=app.properties[0].code;
  put($("#view"),h`<section class="card"><div class="pick" id="pick"></div><div class="run" id="run" tabindex="-1" role="group" aria-label="The report being made" hidden></div></section><section class="card clip" id="month-card"></section>`);
  refresh();
}};
