/* Everything that talks to the app: requests with sign-in, downloads and Mark final. */

/* A problem the person can read. status and body are what the server answered, if it did. */
function problem(message,status,body){ return Object.assign(new Error(message),{status,body:body||{}}); }
async function ask(path,body,seconds){
  const options={credentials:"same-origin",signal:AbortSignal.timeout(seconds*1000)};
  if(body)Object.assign(options,{method:"POST",headers:{"Content-Type":"application/json","X-Monthly":"1"},body:JSON.stringify(body)});
  try{ return await fetch(path,options); }catch(_){ throw problem("Could not reach the server. Check your connection and try again."); }
}
async function refusal(answer){
  const body=await answer.json().catch(()=>null);
  return problem(body&&body.error||`Something went wrong (${answer.status}). Try again.`,answer.status,body);
}
/* POST with a body, GET without. When the sign-in has expired, asks for the password and repeats the request once. */
async function request(path,body,seconds=30){
  let answer=await ask(path,body,seconds);
  if(answer.status===401){ await signIn(); answer=await ask(path,body,seconds); }
  if(!answer.ok)throw await refusal(answer);
  return answer;
}

/* ---------- sign in ---------- */
let signingIn=null;   // requests that wait at the same time share one box
function signIn(){ return signingIn??=askPassword().finally(()=>{ signingIn=null; }); }
function askPassword(){
  return new Promise((done,refuse)=>{
    const box=document.createElement("dialog"); box.id="gate"; box.className="gate"; box.setAttribute("aria-labelledby","gate-title");
    put(box,h`<form class="card"><div class="hd"><span class="lock">${icon("lock")}</span><div><h2 id="gate-title">SNS Monthly Reports</h2><p>Your sign-in has expired. Nothing you typed is lost.</p></div></div>
      <label class="lab" for="gate-password">Password</label><input class="inp" type="password" id="gate-password" autocomplete="current-password" required>
      <p class="error" id="gate-error" role="alert"></p><button class="btn pri">Unlock</button><button type="button" class="link" data-do="close-gate">Not now</button></form>`);
    document.body.append(box); box.showModal(); $("#gate-password").focus();
    let signedIn=false;
    box.addEventListener("close",()=>{ box.remove(); signedIn?done():refuse(problem("You are not signed in.",401)); });
    $("form",box).addEventListener("submit",async e=>{
      e.preventDefault(); const field=$("#gate-password"), button=$(".btn",box), error=$("#gate-error"); button.disabled=true; error.textContent="";
      try{ const answer=await ask("/api/monthly_session",{password:field.value},30); if(!answer.ok)throw await refusal(answer); signedIn=true; box.close(); }
      catch(e2){ error.textContent=e2.message; button.disabled=false; field.select(); }
    });
  });
}
ACTIONS["close-gate"]=()=>$("#gate").close();

/* ---------- downloads ---------- */
const SOURCES=["t12","bv","cfs","dq","gl"];
function downloadMenu(){
  const item=(text,what,i="file")=>h`<button type="button" class="it" data-do="download" data-what="${what}">${icon(i)}${text}</button>`, served=REPORT&&SERVED;
  return h`<div class="pw">${menuButton("download","Download","down")}<div class="pop" id="download-menu" hidden>
    ${served?h`${item("Everything (.zip)","zip","down")}<hr>${item("Report (HTML)","report")}`:""}${item("Report (PDF)","pdf")}${item("Report (Excel)","excel")}
    ${served?h`<hr><div class="cap">Original ResMan files</div>${SOURCES.filter(k=>data[k]).map(k=>item(KINDS[k].name,k))}`:""}</div></div>`;
}
const reportAddress=()=>"/api/monthly_report?"+(REPORT.version?`final=${encodeURI(`${REPORT.property.code}/${REPORT.month}/${versionName(REPORT.version)}`)}`:`run=${encodeURIComponent(REPORT.run)}`);
async function fetchFile(what){
  await saves;   // a note that is being saved belongs in the file
  const answer=await request(`${reportAddress()}&file=${what}&download=1`,null,120), named=answer.headers.get("Content-Disposition")||"";
  const encoded=named.match(/filename\*=UTF-8''([^;]+)/i), plain=named.match(/filename="?([^";]+)"?/i);
  await saveFile(encoded?decodeURIComponent(encoded[1]):plain?plain[1]:`${ctx.name} - ${KINDS[what]?KINDS[what].name:"Report"} ${REPORT.month}.${{zip:"zip",report:"html"}[what]||"xlsx"}`,await answer.blob());
}
ACTIONS.download=async el=>{
  const what=el.dataset.what, button=$("#download"); if(button.disabled)return;
  closeMenus(); say(""); const label=button.lastChild; button.disabled=true; label.textContent="Preparing";
  try{ await (what==="pdf"?exportPdf():what==="excel"?exportExcel():fetchFile(what)); }catch(e){ say(e.message,true); }
  button.disabled=false; label.textContent="Download"; if(document.activeElement===document.body)button.focus();
};

/* ---------- mark final ---------- */
let finalName="";
const finalMenu=()=>h`<div class="pw">${menuButton("mark-final","Mark final","check","pri")}<div class="pop form" id="final" role="dialog" aria-labelledby="final-title" hidden></div></div>`;
function drawFinal(){
  const list=warnings(), kinds=SOURCES.filter(k=>data[k]).length;
  put($("#final"),h`<form id="final-form"><h2 id="final-title">Save as the final report?</h2><p>It goes to History with your notes and the ${kinds} ResMan files.</p>
    ${list.length?h`<div class="notice warn">${icon("alert")}<ul>${list.map(w=>h`<li>${w}</li>`)}</ul></div>`:""}
    <div id="final-blocked"></div><label class="lab" for="final-name">Your name</label><input class="inp" id="final-name" value="${finalName}" autocomplete="name" maxlength="60" required>
    <p class="error" id="final-error" role="alert"></p><button class="btn pri" id="final-save">Save as final</button></form>`);
  drawFinalState();
}
/* What has to happen first: a note that is not saved would be missing from the final report, and a colleague's change has not been seen yet. */
function drawFinalState(){
  const box=$("#final-blocked"); if(!box)return;
  const saving=[...unsaved().values()].every(n=>n.state==="saving"), keys=[...unsaved().keys()];
  put(box,h`${page.outdated?h`<div class="notice info">${outdatedNotice()}</div>`:""}${!keys.length?"":h`<div class="notice bad">${icon("alert")}<div>${saving?"A note is still being saved.":h`${keys.length===1?"A note is":"Some notes are"} not saved yet: ${keys.map((k,i)=>h`${i?", ":""}<button type="button" class="link" data-do="note" data-key="${k}">${accountTitle(k)}</button>`)}`}</div></div>`}`);
  $("#final-save").disabled=page.finalizing||page.outdated||keys.length>0; $("#final-name").readOnly=page.finalizing;
  $("#final-save").textContent=page.finalizing?"Saving":"Save as final";
}
async function markFinal(){
  const by=$("#final-name").value.trim(), error=$("#final-error"); if(!by||page.finalizing||page.outdated||unsaved().size)return;
  closeSide(false); finalName=by; error.textContent=""; page.finalizing=true; drawFinalState();
  try{
    const answer=await (await request("/api/monthly_final",{run:REPORT.run,by,rev:REPORT.rev,built:REPORT.builtAt,capexIncomplete:REPORT.capexIncomplete===true},90)).json();
    // what is stored: someone else may have been first with the same draft
    Object.assign(REPORT,{mode:"view",version:answer.version,finalBy:answer.finalBy,finalAt:answer.finalAt}); page.finalizing=false;
    try{ history.replaceState(null,"",reportAddress()+"#"+page.tab); }catch(_){ /* the address stays */ }
    drawFrame(); drawView(); say(`Saved as final ${versionName(answer.version)}. You can find it in History.`); $("#download").focus();
  }catch(e){
    page.finalizing=false; drawFinalState();
    error.textContent=e.status?e.message:"No answer from the server. Look in History before you try again.";
    if(e.status===409)error.insertAdjacentHTML("beforeend",` <button type="button" class="link" data-do="reload">Reload</button>`);
    if(!$("#final").hidden)$("[data-do=reload]",$("#final"))?.focus();
  }
}
document.addEventListener("submit",e=>{ if(e.target.id==="final-form"){ e.preventDefault(); markFinal(); } });
ACTIONS.reload=()=>askFirst("Reload without saving?","Reload",leave(()=>location.reload()));
ACTIONS.back=(el,e)=>{ if(e.ctrlKey||e.metaKey||e.shiftKey)return;   // opens another tab, nothing is lost
  e.preventDefault(); askFirst("Leave without saving?","Leave",leave(()=>location.assign(el.href))); };
