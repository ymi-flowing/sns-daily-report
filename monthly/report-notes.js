/* Notes: the ledger note by default, a person's own words instead of it, and the ledger lines behind both.
   A popup shows one account. Typed text that is not saved yet lives in `typed` until it is. */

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
/* The report month's figure of an account. With ledger lines behind it, the note shows on hover and the lines open with a click. */
function ledgerValue(key,value,codes=codesOf(key)){
  const ledger=ledgerOf(codes), month=ledger&&reportMonth("gl",data.gl.data);
  return ledger&&ledger.txns.length&&(!month||month===ctx.period)?h`<button type="button" class="led" data-do="note" data-key="${noteKey(key)}" data-ledger="${codes.join(",")}">${money(value)}</button>`:money(value);
}
/* On hover: the note as it is in the report. */
const noteTip=key=>{ const {text,lines}=noteOf(key); return text||(lines.length?"Entries net to $0":"No note"); };
function accountTitle(key){
  const lines=["t12","bv","cfs"].filter(k=>data[k]).flatMap(k=>data[k].data.lines), line=lines.find(l=>l.key===key);
  return line?(line.code?line.name:statementName(line)):ctx.capexNames[key]||key;
}

/* ---------- one account in a popup: its note, and the ledger lines behind the figure ---------- */
let account=null;   // {key, opener, lines, sort: {by, down}, editing}; the note is locked until its pen is clicked
const openKey=()=>account&&account.key;
/* name, class, and what the column is sorted by */
const LINE_COLUMNS={date:["Date","",t=>t.date.replace(/^(..).(..).(.{4})$/,"$3$1$2")],vendor:["Vendor","l",t=>t.vendor],desc:["Description","l",t=>t.desc],net:["Amount","",t=>t.net]};
const inOrder=new Intl.Collator("en",{numeric:true,sensitivity:"base"}).compare;
function openAccount(key,opener){
  closeAccount(false);
  // two accounts can share a note, but a figure in the tables is of one of them
  const shared=codesOf(key), codes=opener?.dataset.ledger?.split(",")||shared, shown=codes.length===1?codes[0]:key, ledger=ledgerOf(codes), lines=ledger?ledger.txns:[], editable=canEdit();
  const waiting=unsaved().get(key), note=noteOf(key);
  account={key,opener,lines,sort:null,editing:editable&&(!!waiting||!!opener?.classList.contains("add"))};
  const why=()=>page.finalizing?"The report is being saved as final.":REPORT.version?"This report is final, so notes can't be changed.":"Notes can only be changed in Monthly Reports.";
  const box=document.createElement("dialog"); box.id="account"; box.className="card account"; box.setAttribute("aria-labelledby","account-title");
  put(box,h`<div class="head"><div class="grow"><h2 id="account-title">${accountTitle(shown)}</h2><p class="mut">${[/^cf:/.test(shown)?"":shown,longMonth(ctx.period)].filter(Boolean).join(", ")}</p></div>
      <button type="button" class="btn sm sq" data-do="close-account" aria-label="Close" title="Close">${icon("close")}</button></div>
    <div class="write"><label class="lab" for="note-text">Note in the report${shared.length>1?`, shared by ${shared.map(accountTitle).join(" and ")}`:""}</label>
      <div class="lock-box"><textarea id="note-text"></textarea>${editable?h`<button type="button" class="btn sm sq" id="note-edit" data-do="edit-note" aria-label="Edit the note" title="Edit the note">${icon("pen")}</button>`:""}</div>
      ${editable?h`<div class="acts"><button type="button" class="btn sm pri" id="note-save" data-do="save-note">Save note</button><span class="status" id="note-status" role="status"></span>
          <button type="button" class="link" id="note-retry" data-do="save-note">Retry</button><button type="button" class="link" id="note-undo" data-do="undo-note">Cancel</button>
          <button type="button" class="link" id="note-ledger" data-do="ledger-note">Use the General Ledger note</button></div>
        <p class="error" id="note-error"></p><div class="notice warn" id="note-clash" role="alert" hidden></div><div class="notice info" id="note-outdated" hidden>${outdatedNotice()}</div>`:h`<p class="mut">${why()}</p>`}</div>
    ${lines.length?h`<div class="lines" tabindex="0" role="region" aria-label="General Ledger lines"><table><thead><tr>${Object.entries(LINE_COLUMNS).map(([by,[name,cls]])=>h`<th scope="col" class="${cls}"><button type="button" class="sort" data-do="sort" data-by="${by}">${name}${icon("open")}</button></th>`)}</tr></thead>
      <tbody></tbody><tfoot><tr><td class="l" colspan="3">${plural(lines.length,"General Ledger line")}</td><td>${money(ledger.net,true)}</td></tr></tfoot></table></div>`:""}`);
  let pressed=null; box.addEventListener("mousedown",e=>{ pressed=e.target; });   // selecting text may end beside the popup
  box.addEventListener("click",e=>{ if(e.target===box&&pressed===box)closeAccount(); });
  // with Escape: told a moment later, when the browser has given the focus back unless the button was drawn anew
  box.addEventListener("close",()=>{ if($("#account")===box)closeAccount(document.activeElement===document.body); });
  document.body.append(box); if(lines.length)drawLines();
  $("#note-text").value=waiting?waiting.text:note.text;
  drawNoteState(); box.showModal();
  if(account.editing&&!matchMedia("(hover:none)").matches)$("#note-text").focus(); else if(editable&&!account.editing)$("#note-edit").focus();
}
function closeAccount(giveBack=true){
  if(!account)return; const {key,opener}=account; account=null; $("#account").remove();
  if(giveBack)(opener&&opener.isConnected?opener:$$("[data-note-cell]").find(el=>el.dataset.noteCell===key)?.firstElementChild)?.focus();
}
function drawLines(){
  const {lines,sort}=account, of=sort&&LINE_COLUMNS[sort.by][2], way=sort&&sort.down?-1:1;
  const sorted=!sort?lines:[...lines].sort((a,b)=>{ const x=of(a), y=of(b); return typeof x==="number"?way*(x-y):!x-!y||way*inOrder(x,y); });   // empty ones last
  for(const button of $$("#account .sort"))sort&&sort.by===button.dataset.by?button.parentElement.setAttribute("aria-sort",sort.down?"descending":"ascending"):button.parentElement.removeAttribute("aria-sort");
  put($("#account tbody"),sorted.map(t=>h`<tr><td>${t.date}</td><td class="l">${t.vendor}</td><td class="l">${t.desc}</td><td>${money(t.net,true)}</td></tr>`));
}
/* Everything around the text field that changes while a note is typed and saved. The words in the field are left alone. */
function drawNoteState(saved){
  if(!account)return;
  const {key,editing}=account, field=$("#note-text"), note=noteOf(key), waiting=unsaved().get(key), state=waiting&&waiting.state;
  field.readOnly=!editing; field.placeholder=editing?note.fromLedger||"Write a note":noteTip(key);
  if(!$("#note-save"))return;
  $("#note-edit").hidden=editing; $("#note-edit").disabled=page.finalizing;
  $("#note-status").textContent=waiting?(state==="typed"?"":state==="failed"?"Not saved.":NOTE_STATES[state]):saved?"Saved":"";
  $("#note-save").hidden=!editing||state==="clash"; $("#note-save").disabled=page.finalizing;
  $("#note-retry").hidden=state!=="failed"; $("#note-undo").hidden=!editing||["saving","clash"].includes(state);
  $("#note-ledger").hidden=!editing||note.own==null||!note.fromLedger||!!waiting;
  $("#note-outdated").hidden=!page.outdated;
  $("#note-error").textContent=(state==="failed"&&waiting.error)||"";
  const clash=$("#note-clash"); if(clash.hidden===(state==="clash")){ clash.hidden=state!=="clash";
    if(state==="clash")put(clash,h`<div><strong>${waiting.error}</strong><p>Their note, saved now:</p><blockquote>${waiting.theirs||"(no note)"}</blockquote><p>Yours is still in the field above.</p>
      <div class="acts"><button type="button" class="btn sm" data-do="keep-note" data-keep="mine">Keep mine</button><button type="button" class="btn sm" data-do="keep-note" data-keep="theirs">Keep theirs</button></div></div>`); }
}
/* Back to the stored words. */
function lockNote(saved){
  const wasHere=$("#account .write").contains(document.activeElement);
  account.editing=false; $("#note-text").value=noteOf(account.key).text; drawNoteState(saved);
  if(wasHere)$("#note-edit").focus();
}
function noteChanged(key,saved){
  for(const el of $$("[data-note-cell]"))if(el.dataset.noteCell===key)put(el,noteButton(key));
  if(openKey()===key)saved?lockNote(true):drawNoteState();
  drawFinalState();
  const question=$("#question-text"); if(question)question.textContent=unsavedText(question.dataset.only);
}
document.addEventListener("input",e=>{
  if(e.target.id!=="note-text"||!account)return;
  const {key}=account, note=noteOf(key), notes=unsaved(), waiting=notes.get(key), text=e.target.value;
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
  note(el){ closeMenus(); hideTip(); openAccount(el.dataset.key,el); },
  "close-account":()=>closeAccount(),
  /* The first click on Amount puts the biggest on top, which for credits is the lowest number. */
  sort({dataset:{by}}){ const was=account.sort; account.sort={by,down:was&&was.by===by?!was.down:by==="net"&&sum(account.lines.map(t=>t.net))>=0}; drawLines(); $("#account .lines").scrollTop=0; },
  "edit-note"(){ account.editing=true; drawNoteState(); const field=$("#note-text"); field.focus(); field.setSelectionRange(field.value.length,field.value.length); },
  "save-note":()=>saveNote(openKey(),$("#note-text").value,unsaved().get(openKey())?.was),
  "undo-note"(){ const key=openKey(); unsaved().delete(key); lockNote(); noteChanged(key); },
  "ledger-note"(){ $("#note-text").focus(); saveNote(openKey(),""); },
  "keep-note"(el){ const {text,theirs}=unsaved().get(openKey()), keep=el.dataset.keep==="mine"?text:theirs; $("#note-text").value=keep; $("#note-text").focus(); saveNote(openKey(),keep,theirs); },
});
