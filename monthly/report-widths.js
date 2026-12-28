/* The first column of a table can be made wider or narrower: drag the line at its right end, or use the arrow keys on it.
   A double click, or Home, makes it as wide as its names again. Each table keeps its width in this browser. */

const WIDTHS_KEY="monthly-column-widths", NARROWEST=110, WIDEST=640;
let widths={}; try{ widths=JSON.parse(localStorage.getItem(WIDTHS_KEY))||{}; }catch(_){ /* nothing kept */ }
const keepWidths=()=>{ try{ localStorage.setItem(WIDTHS_KEY,JSON.stringify(widths)); }catch(_){ /* only until the page is closed */ } };
const widthName=table=>table.closest(".scroll").getAttribute("aria-label");
const firstHead=table=>table.tHead.rows[table.tHead.rows.length-1].cells[0];
const firstWidth=table=>Math.round(firstHead(table).getBoundingClientRect().width);
/* px: null for as wide as its names. */
function setWidth(table,px){
  const wide=px==null?null:Math.round(Math.max(NARROWEST,Math.min(WIDEST,px)));
  if(wide==null)delete widths[widthName(table)]; else widths[widthName(table)]=wide;
  table.classList.toggle("sized",wide!=null); table.style.setProperty("--first",(wide??0)+"px");
  $(".grip",table).setAttribute("aria-valuenow",firstWidth(table)); freezeHeads();
}
/* After the tables are drawn. Not in the PDF, where the column is always as wide as its names. The Delinquency begins with unit numbers. */
function addGrips(){
  for(const table of $$("#view .scroll table:not(.residents)")){
    if(!table.tHead)continue; const grip=document.createElement("span"), kept=widths[widthName(table)];
    grip.className="grip"; grip.tabIndex=0; grip.dataset.hint="Drag to change the width. Double-click to reset.";
    for(const [name,value] of Object.entries({role:"separator","aria-orientation":"vertical","aria-label":"Width of the first column","aria-valuemin":NARROWEST,"aria-valuemax":WIDEST}))grip.setAttribute(name,value);
    firstHead(table).append(grip); if(Number.isFinite(kept))setWidth(table,kept);
  }
}
/* The headings that stay in sight are a copy, so the line there moves the column of the table itself. */
const tableOfGrip=grip=>$("table",grip.closest(".frozen")?.nextElementSibling||grip.closest(".scroll"));
let sizing=null;   // {table, x, wide} while the line is dragged
document.addEventListener("pointerdown",e=>{
  const grip=e.target.closest(".grip"); if(!grip||e.button)return;
  e.preventDefault(); const table=tableOfGrip(grip); sizing={table,x:e.clientX,wide:firstWidth(table)}; document.documentElement.classList.add("sizing");
});
document.addEventListener("pointermove",e=>{ if(sizing&&e.clientX!==sizing.x)setWidth(sizing.table,sizing.wide+e.clientX-sizing.x); });
for(const kind of ["pointerup","pointercancel"])document.addEventListener(kind,()=>{ if(!sizing)return; sizing=null; document.documentElement.classList.remove("sizing"); keepWidths(); });
document.addEventListener("dblclick",e=>{ const grip=e.target.closest(".grip"); if(grip){ setWidth(tableOfGrip(grip),null); keepWidths(); } });
document.addEventListener("keydown",e=>{
  const grip=e.target.closest(".grip"), step={ArrowLeft:-16,ArrowRight:16,Home:0}[e.key]; if(!grip||step==null)return;
  e.preventDefault(); const table=tableOfGrip(grip); setWidth(table,step?firstWidth(table)+step:null); keepWidths();
});
