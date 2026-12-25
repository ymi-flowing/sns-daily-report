/* Notes: the ledger note by default, a person's own words instead of it, and the ledger lines behind both.
   The side panel shows one account. Typed text that is not saved yet lives in `typed` until it is. */

/* The rent line sits inside Gross Potential Rent, so both accounts share one note and one list of ledger lines. */
const rentTogether=()=>ctx.S.combineRent&&!!data.t12&&data.t12.data.lines.some(l=>l.key==="4100-0001");
const noteKey=code=>code==="4100-0001"&&rentTogether()?"4100-0010":code;
const codesOf=key=>key==="4100-0010"&&rentTogether()?["4100-0010","4100-0001"]:[key];
function ledgerOf(codes){
  const all=data.gl?codes.map(c=>data.gl.data.accounts[c]).filter(Boolean):[];
  return all.length?{txns:all.flatMap(a=>a.txns),net:sum(all.map(a=>a.net))}:null;
}
/* People's own notes for the month on screen, by account. */
function ownNotes(){ if(REPORT)return REPORT.notes; const all=ctx.S.notes=ctx.S.notes||{}; return all[ctx.period]=all[ctx.period]||{}; }
function noteOf(key){
  const ledger=ledgerOf(codesOf(key)), summary=ledger?glNote(ledger):null, own=ownNotes()[key];
  const fromLedger=summary&&summary.groups.length?summary.short:"";
  return {own,fromLedger,text:own??fromLedger,lines:ledger?ledger.txns:[]};
}
const NOTE_STATES={typed:"Not saved",saving:"Saving",failed:"Not saved",clash:"Not saved"};
/* Per property and month, so that switching on the stand-alone page neither loses a note nor moves it to another property:
   shelf -> account -> {text, sent: the text last handed to the server, state: a key of NOTE_STATES, was, theirs, error} */
const typed=new Map();
const shelf=()=>REPORT?"report":files.current||`${EXAMPLE}|${ctx.period}`;
function unsaved(){ const name=shelf(); if(!typed.has(name))typed.set(name,new Map()); return typed.get(name); }

/* ---------- in the tables ---------- */
const noteCell=key=>h`<td class="l" data-note-cell="${key}">${noteButton(key)}</td>`;
function noteButton(key){
  const {own,text,lines}=noteOf(key), waiting=unsaved().get(key);
  if(!text&&!waiting&&!lines.length)return canEdit()?h`<button type="button" class="note add" data-do="note" data-key="${key}">Add note</button>`:"";
  return h`<button type="button" class="note" data-do="note" data-key="${key}"><span>${text||(lines.length?"Entries net to $0":"")}</span>${waiting?h` <span class="chip bad">${NOTE_STATES[waiting.state]}</span>`:own!=null?h` <span class="chip off">Edited</span>`:""}</button>`;
}
/* The report month's figure of an account. With ledger lines behind it, they show on hover and open with a click. */
function ledgerValue(key,value,codes=codesOf(key)){
  const ledger=ledgerOf(codes), month=ledger&&reportMonth("gl",data.gl.data);
  return ledger&&ledger.txns.length&&(!month||month===ctx.period)?h`<button type="button" class="led" data-do="note" data-key="${noteKey(key)}" data-ledger="${codes.join(",")}">${money(value)}</button>`:money(value);
}
const ledgerRow=t=>h`<tr><td>${t.date.slice(0,5)}</td><td class="l">${[t.vendor,t.desc].filter(Boolean).join(", ")}</td><td>${money(t.net,true)}</td></tr>`;
function ledgerTip(codes){
  const {txns,net}=ledgerOf(codes), more=txns.length-12;
  return h`<strong>General Ledger</strong><table><tbody>${txns.slice(0,12).map(ledgerRow)}${more>0?h`<tr><td></td><td class="l">and ${plural(more,"more line")}</td><td></td></tr>`:""}<tr><td></td><td class="l"><strong>Together</strong></td><td><strong>${money(net,true)}</strong></td></tr></tbody></table>`;
}
function accountTitle(key){
  const lines=["t12","bv","cfs"].filter(k=>data[k]).flatMap(k=>data[k].data.lines), line=lines.find(l=>l.key===key);
  return line?(line.code?line.name:statementName(line)):ctx.capexNames[key]||key;
}

/* ---------- side panel ---------- */
let side=null;   // {key, opener}
const sideKey=()=>side&&side.key;
function openNote(key,opener){
  closeSide(false);
  side={key,opener}; const note=noteOf(key), waiting=unsaved().get(key), editable=canEdit(), code=/^cf:/.test(key)?"":key;
  const why=()=>page.finalizing?"The report is being saved as final.":REPORT.version?"This report is final, so notes can't be changed.":"Notes can only be changed in Monthly Reports.";
  const panel=document.createElement("aside"); panel.id="side"; panel.className="side"; panel.tabIndex=-1; panel.setAttribute("role","dialog"); panel.setAttribute("aria-labelledby","side-title");
  put(panel,h`<div class="acts" style="flex-wrap:nowrap;align-items:flex-start;margin:0"><div class="grow"><h2 id="side-title">${accountTitle(key)}</h2><p class="mut">${[code,longMonth(ctx.period)].filter(Boolean).join(", ")}</p></div>
      <button type="button" class="btn sm sq" data-do="close-side" aria-label="Close" title="Close">${icon("close")}</button></div>
    <label class="lab" for="note-text">Note in the report</label><textarea id="note-text" ${editable?"":h`readonly`}></textarea>
    ${editable?h`<div class="acts"><button type="button" class="btn sm pri" id="note-save" data-do="save-note">Save note</button><span class="status" id="note-status" role="status"></span>
        <button type="button" class="link" id="note-retry" data-do="save-note">Retry</button><button type="button" class="link" id="note-undo" data-do="undo-note">Undo my change</button>
        <button type="button" class="link" id="note-ledger" data-do="ledger-note">Use the General Ledger note</button></div>
      <p class="error" id="note-error"></p><div class="notice warn" id="note-clash" role="alert" hidden></div><div class="notice info" id="note-outdated" hidden>${outdatedNotice()}</div>`:h`<p class="mut" style="margin-top:8px">${why()}</p>`}
    ${note.lines.length?h`<h3>General Ledger lines</h3><table><thead><tr>${col("Date")}${col("Vendor","l")}${col("Description","l")}${col("Amount")}</tr></thead>
      <tbody>${note.lines.map(t=>h`<tr><td>${t.date}</td><td class="l">${t.vendor}</td><td class="l">${t.desc}</td><td>${money(t.net,true)}</td></tr>`)}</tbody></table>`:""}`);
  document.body.append(panel);
  const field=$("#note-text"); field.value=waiting?waiting.text:note.text; field.placeholder=note.fromLedger||(editable?"Write a note":"No note");
  drawNoteState();
  (editable&&!matchMedia("(hover:none)").matches?field:panel).focus();
}
function closeSide(giveBack=true){
  if(!side)return; const {key,opener}=side, panel=$("#side"), hadFocus=panel.contains(document.activeElement); side=null; panel.remove();
  if(giveBack&&hadFocus)(opener&&opener.isConnected?opener:$$("[data-note-cell]").find(el=>el.dataset.noteCell===key)?.firstElementChild)?.focus();
}
/* Everything around the text field that changes while a note is typed and saved. The field itself is left alone. */
function drawNoteState(saved){
  if(!side||!$("#note-save"))return;
  const waiting=unsaved().get(side.key), state=waiting&&waiting.state, note=noteOf(side.key);
  $("#note-status").textContent=waiting?(state==="typed"?"":state==="failed"?"Not saved.":NOTE_STATES[state]):saved?"Saved":"";
  $("#note-save").hidden=state==="clash"; $("#note-save").disabled=page.finalizing;
  $("#note-retry").hidden=state!=="failed"; $("#note-undo").hidden=!["typed","failed"].includes(state);
  $("#note-ledger").hidden=note.own==null||!note.fromLedger||!!waiting;
  $("#note-outdated").hidden=!page.outdated;
  $("#note-error").textContent=(state==="failed"&&waiting.error)||"";
  const clash=$("#note-clash"); if(clash.hidden===(state==="clash")){ clash.hidden=state!=="clash";
    if(state==="clash")put(clash,h`<div><strong>${waiting.error}</strong><p>Their note, saved now:</p><blockquote>${waiting.theirs||"(no note)"}</blockquote><p>Yours is still in the field above.</p>
      <div class="acts"><button type="button" class="btn sm" data-do="keep-note" data-keep="mine">Keep mine</button><button type="button" class="btn sm" data-do="keep-note" data-keep="theirs">Keep theirs</button></div></div>`); }
}
function noteChanged(key,saved){
  for(const el of $$("[data-note-cell]"))if(el.dataset.noteCell===key)put(el,noteButton(key));
  if(sideKey()===key){ if(saved)$("#note-text").value=noteOf(key).text; drawNoteState(saved); }
  drawFinalState();
  const question=$("#question-text"); if(question)question.textContent=unsavedText(question.dataset.only);
}
document.addEventListener("input",e=>{
  if(e.target.id!=="note-text"||!side)return;
  const {key}=side, note=noteOf(key), notes=unsaved(), waiting=notes.get(key), text=e.target.value;
  if(waiting&&["saving","clash"].includes(waiting.state))waiting.text=text;   // sent text is compared when the answer comes
  else if(text.trim()===note.text||(!text.trim()&&note.own==null))notes.delete(key);
  else notes.set(key,{text,state:"typed",was:waiting&&waiting.was});
  noteChanged(key);
});
document.addEventListener("keydown",e=>{ if(e.target.id==="note-text"&&e.key==="Enter"&&(e.ctrlKey||e.metaKey)&&!$("#note-save")?.hidden)ACTIONS["save-note"](); });

/* ---------- saving: one note at a time, so that REPORT.rev is always the newest ---------- */
let saves=Promise.resolve();
const outdatedNotice=()=>h`<div class="grow">Someone else changed this report. Reload to see it.</div><button type="button" class="btn sm" data-do="reload">Reload</button>`;
/* REPORT.rev stands for what this page shows. Once someone else's change is stored too, no newer rev is taken: the page has not seen it. */
function takeRev({rev,changed}){
  if(changed&&!page.outdated){ page.outdated=true; put($("#outdated"),outdatedNotice()).hidden=false; }
  if(!page.outdated)REPORT.rev=rev;
}
/* was: the colleague's text the person has seen and decided about. */
function saveNote(key,text,was){
  text=text.trim(); if(!canEdit())return;
  const notes=unsaved(), own=ownNotes(), waiting=notes.get(key)||{}, saving=waiting.state==="saving";
  if(saving&&waiting.sent===text)return;   // already on its way, as after a double click
  if(!saving&&was==null&&text===(own[key]??"")){ notes.delete(key); noteChanged(key,true); return; }   // nothing new to save
  notes.set(key,Object.assign(waiting,{text,sent:text,was,state:"saving",error:""})); noteChanged(key);
  saves=saves.then(()=>sendNote(key,text,notes,own)).catch(e=>console.error(e));   // whatever happens, the next note can be saved
}
/* notes and own belong to the property and month the note was written for, whatever is on screen by now. */
async function sendNote(key,text,notes,own){
  const waiting=notes.get(key);
  // Nothing to do for a save in line that a newer text has replaced. And a clash is for the person to decide, not for a save that was waiting.
  if(!waiting||waiting.sent!==text||waiting.state==="clash")return;
  waiting.state="saving";
  try{
    if(REPORT)takeRev(await (await request("/api/monthly_notes",{code:REPORT.property.code,month:REPORT.month,key,text,was:waiting.was??own[key]??"",rev:REPORT.rev})).json());
    if(text)own[key]=text; else delete own[key];
    if(!REPORT)saveSettings();
    delete waiting.was;
    if(waiting.sent===text){ if(waiting.text.trim()===text)notes.delete(key); else waiting.state="typed"; }   // otherwise a newer text is next in line
  }catch(e){
    if(e.status===409&&typeof e.body.text==="string")Object.assign(waiting,{state:"clash",theirs:e.body.text,was:e.body.text,error:e.message});
    else Object.assign(waiting,{state:"failed",error:e.message});
  }
  if(notes===unsaved())noteChanged(key,!notes.has(key));
}

/* ---------- before typed text is lost: asked on the page itself, because not every phone shows the browser's own question ---------- */
/* What is not saved yet, in words. only: one property and month instead of all of them. */
function unsavedText(only){
  const shelves=[...typed].filter(([name,notes])=>notes.size&&(!only||name===only)), all=shelves.flatMap(([,notes])=>[...notes.values()]);
  if(!all.length)return "Everything is saved now.";
  if(all.every(n=>n.state==="saving"))return all.length===1?"A note is still being saved.":"Some notes are still being saved.";
  const names=shelves.flatMap(([name,notes])=>{ if(name===shelf())return [...notes.keys()].map(accountTitle); const [property,month]=splitKey(name); return [`${plural(notes.size,"note")} for ${property}, ${longMonth(month)}`]; });
  return `Not saved yet: ${names.join(", ")}.`;
}
const anyUnsaved=only=>[...typed].some(([name,notes])=>notes.size&&(!only||name===only));
/* Does it at once when nothing would be lost, and otherwise asks first. */
function askFirst(title,button,act,only){
  if(!anyUnsaved(only)){ act(); return; }
  const box=document.createElement("dialog"); box.id="question"; box.className="card ask"; box.setAttribute("aria-labelledby","question-title");
  put(box,h`<form method="dialog"><h2 id="question-title">${title}</h2><p id="question-text" role="status" data-only="${only||""}">${unsavedText(only)}</p>
    <div class="acts"><button class="btn pri" value="stay">Stay</button><button class="btn" value="go">${button}</button></div></form>`);
  box.addEventListener("close",()=>{ box.remove(); if(box.returnValue==="go")act(); });
  document.body.append(box); box.showModal();
}
/* The person has decided, so the browser does not ask again. */
const leave=go=>()=>{ page.leaving=true; go(); };
addEventListener("beforeunload",e=>{ if(anyUnsaved()&&!page.leaving)e.preventDefault(); });
addEventListener("pageshow",()=>{ page.leaving=false; });   // also when the browser brings this page back
Object.assign(ACTIONS,{
  note(el){ closeMenus(); openNote(el.dataset.key,el); },
  "close-side":()=>closeSide(),
  "save-note":()=>saveNote(sideKey(),$("#note-text").value,unsaved().get(sideKey())?.was),
  "undo-note"(){ const key=sideKey(); unsaved().delete(key); $("#note-text").value=noteOf(key).text; noteChanged(key); $("#note-text").focus(); },
  "ledger-note"(){ $("#note-text").focus(); saveNote(sideKey(),""); },
  "keep-note"(el){ const {text,theirs}=unsaved().get(sideKey()), keep=el.dataset.keep==="mine"?text:theirs; $("#note-text").value=keep; $("#note-text").focus(); saveNote(sideKey(),keep,theirs); },
});
