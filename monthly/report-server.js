/* What only a report opened through the app has: its downloads and Mark final. */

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
  await download(`${reportAddress()}&file=${what}&download=1`,`${ctx.name} - ${KINDS[what]?KINDS[what].name:"Report"} ${REPORT.month}.${{zip:"zip",report:"html"}[what]||"xlsx"}`);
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
  closeAccount(false); finalName=by; error.textContent=""; page.finalizing=true; drawFinalState();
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
