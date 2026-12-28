/* Marking figures in a table, as in Excel: a bar at the bottom shows their sum, average and count.
   Drag over cells, click with Shift for all in between, with Ctrl to add or take away one. On a phone, tap them one by one. */

/* from: where marking began. kept: what was marked before and stays. drags: the button is down. marked: this press marked something, so its click opens nothing. */
const marks={cells:new Set(),from:null,kept:[],drags:false,marked:false,touch:false};
/* {unit, value}, or null for a cell that holds no figure. Amounts carry their exact value; the rest is read as shown. */
function figureOf(td){
  const exact=$("data",td), text=td.textContent.trim(); if(exact)return {unit:"$",value:+exact.value};
  return /^-?[\d.]+%$/.test(text)?{unit:"%",value:parseFloat(text)/100}:/^\d+$/.test(text)?{unit:"",value:+text}:null;
}
const figureCell=target=>{ const td=target.closest("#view td,dialog.table td,#account tbody td"); return td&&figureOf(td)?td:null; };
const tableOf=el=>el&&el.isConnected?el.closest("table"):null;
/* Every figure in the rectangle between two cells, whatever columns the rows are made of. */
function cellsBetween(a,b){
  const p=a.getBoundingClientRect(), q=b.getBoundingClientRect(), left=Math.min(p.left,q.left), right=Math.max(p.right,q.right), top=Math.min(p.top,q.top), bottom=Math.max(p.bottom,q.bottom);
  return $$("td",tableOf(a)).filter(td=>{ const r=td.getBoundingClientRect(), x=(r.left+r.right)/2, y=(r.top+r.bottom)/2; return r.height>0&&x>left&&x<right&&y>top&&y<bottom&&figureOf(td); });
}
function mark(cells){
  const next=new Set(cells); for(const td of marks.cells)if(!next.has(td))td.classList.remove("marked");
  for(const td of next)td.classList.add("marked"); marks.cells=next; drawMarks();
}
const clearMarks=()=>{ if(marks.cells.size)mark([]); marks.from=null; };
const MARK_FORMATS={"$":v=>usd(v,true),"%":v=>pct(v,2),"":v=>v.toLocaleString("en-US",{maximumFractionDigits:2})};
function drawMarks(){
  let bar=$("#marks"); if(marks.cells.size<2){ bar?.remove(); return; }
  if(!bar){ bar=document.createElement("div"); bar.id="marks"; bar.className="marks"; bar.setAttribute("role","status"); }
  const [first]=marks.cells, home=first.closest("dialog")||document.body, figures=[...marks.cells].map(figureOf); if(bar.parentElement!==home)home.append(bar);
  const all=Object.keys(MARK_FORMATS).map(unit=>[unit,figures.filter(f=>f.unit===unit).map(f=>f.value)]).filter(([,values])=>values.length);
  put(bar,h`<div>${all.map(([unit,values])=>h`<dl>${[["Sum",MARK_FORMATS[unit](sum(values))],["Average",MARK_FORMATS[unit](sum(values)/values.length)],["Count",values.length]].map(([name,value])=>h`<div><dt>${name}</dt><dd>${value}</dd></div>`)}</dl>`)}
    <button type="button" class="link" data-do="clear-marks">Clear</button></div>`);
}
const toggled=td=>{ const same=tableOf(marks.from)===tableOf(td)?[...marks.cells]:[]; return same.includes(td)?same.filter(x=>x!==td):[...same,td]; };
document.addEventListener("pointerdown",e=>{ marks.touch=e.pointerType==="touch"; },true);
document.addEventListener("mousedown",e=>{
  marks.marked=marks.drags=false; const td=e.button||marks.touch?null:figureCell(e.target); if(!td)return;
  const more=e.ctrlKey||e.metaKey, here=tableOf(marks.from)===tableOf(td);
  if(e.shiftKey&&here){ e.preventDefault(); marks.marked=true; mark(cellsBetween(marks.from,td)); return; }
  marks.kept=more&&here?[...marks.cells].filter(x=>x!==td):[]; marks.drags=true;
  if(more){ e.preventDefault(); marks.marked=true; mark(toggled(td)); }
  else if(!e.target.closest("button")){ e.preventDefault(); mark(marks.cells.size===1&&marks.cells.has(td)?[]:[td]); }   // on a button, a click still opens it
  marks.from=td;
});
document.addEventListener("mousemove",e=>{
  if(!marks.drags)return; if(!(e.buttons&1)){ marks.drags=false; return; }
  const td=e.target.closest&&e.target.closest("td"); if(!td||tableOf(td)!==tableOf(marks.from)||td===marks.from&&!marks.marked)return;
  marks.marked=true; hideTip(); mark([...marks.kept,...cellsBetween(marks.from,td)]);
});
document.addEventListener("mouseup",()=>{ marks.drags=false; });
document.addEventListener("click",e=>{
  if(marks.marked&&e.target.closest("td"))e.stopPropagation();
  else if(marks.touch&&!e.target.closest("button")){ const td=figureCell(e.target); if(td){ const next=toggled(td); marks.from=td; mark(next); } }
  marks.marked=false;
},true);
document.addEventListener("keydown",e=>{ if(e.key==="Escape"&&!$("dialog[open]"))clearMarks(); });
ACTIONS["clear-marks"]=clearMarks;
