(function(){
"use strict";
/* Tablero de la bandeja: la página del tablero de claude.ai, con su estructura y su
   visual, servida por el núcleo. Lee /api/datos y sondea /api/cambios; no escribe nunca (`bandeja tablero`
   es la única puerta de escritura). Scroll Builder y Chat los pinta app.js (window.SBN) como nodos
   persistentes dentro de #content, para que repintar el tablero no borre borradores ni corte el directo. */
const SBN=window.SBN;
const SBNAV=window.SBNAV; /* nav-movil.js: la barra inferior del móvil, la hoja «Más» y la medición de uso */
/* ---------- Utilidades ---------- */
const $=(s,el=document)=>el.querySelector(s);
const esc=s=>String(s==null?"":s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const pd=s=>{const [y,m,d]=String(s).split("-").map(Number);return new Date(y,m-1,d);};
/* Lo que viene de datos y va a HTML pasa por esc(); los números, por num(); los colores, por col(). */
const num=v=>{const n=+v;return isFinite(n)?n:0;};
const col=c=>/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(String(c==null?"":c))?String(c):"#8f98a6";
const okD=v=>/^\d{4}-\d{2}-\d{2}$/.test(String(v==null?"":v))&&!isNaN(pd(v).getTime()); /* una fecha inválida congelaba el Cronograma */
const own=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
const iso=d=>d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0");
const addD=(d,n)=>{const x=new Date(d);x.setDate(x.getDate()+n);return x;};
const diff=(a,b)=>Math.round((pd(b)-pd(a))/864e5);
const today=()=>iso(new Date());
const fmtShort=s=>pd(s).toLocaleDateString("es-ES",{day:"numeric",month:"short"}).replace(".","");
const fmtLong=s=>pd(s).toLocaleDateString("es-ES",{weekday:"short",day:"numeric",month:"short"}).replace(/\./g,"");
const lsGet=k=>{try{return localStorage.getItem(k);}catch(e){return null;}};
const lsSet=(k,v)=>{try{localStorage.setItem(k,v);}catch(e){}};
const slug=s=>String(s).toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g,"").replace(/[^a-z0-9]+/g,"-").replace(/^-|-$/g,"").slice(0,60)||"x";
function toast(msg,ms){const t=document.createElement("div");t.className="toast";t.setAttribute("role","status");t.textContent=msg;document.body.appendChild(t);setTimeout(()=>t.remove(),ms||2200);}

const ST={pending:/*tr*/"Bloqueada",frontier:/*tr*/"Por hacer",running:/*tr*/"En marcha","blocked-question":/*tr*/"Con pregunta",done:/*tr*/"Hecha",failed:/*tr*/"Ha fallado",cancelled:/*tr*/"Cancelada"};
const STD={pending:/*tr*/"Espera a otra tarea: aún no puede empezar",frontier:/*tr*/"Lista para empezar",running:/*tr*/"Se está haciendo ahora mismo","blocked-question":/*tr*/"Esperando la respuesta a una pregunta",done:/*tr*/"Cerrada y comprobada",failed:/*tr*/"Falló: alguien tiene que mirarla",cancelled:/*tr*/"Cancelada: sale de las listas, no cuenta como hecha y no desbloquea a las que la esperan"};
const SORDER=["blocked-question","failed","running","frontier","pending","done","cancelled"];
const SRANK={"blocked-question":0,failed:1,running:2,frontier:3,pending:4,done:5,cancelled:6};
const OLDST={backlog:"pending",todo:"frontier",progress:"running"};
const KIND={
  research:{n:"research",d:/*tr*/"Pregunta con respuesta verificable: la resuelve un agente en paralelo.",rule:"Es una pregunta con respuesta verificable. Devuelve la respuesta, la evidencia (enlace, dato o comando reproducible) y cómo se comprueba. No decides nada: si la respuesta abre un trade-off, propón una issue de tipo decision. Puede trabajarse en paralelo con otras."},
  decision:{n:"decision",d:/*tr*/"Trade-off que decide el humano: sin oráculo no hay autonomía.",rule:"Es un trade-off que decide el usuario. Tu trabajo es dejarla lista para decidir: opciones A/B/C, el criterio, los datos de cada una, los riesgos y tu recomendación. No ejecutes nada hasta que esté decidida."},
  task:{n:"task",d:/*tr*/"Trabajo que desbloquea (alta, credencial, dato): hace, no decide.",rule:"Es trabajo que desbloquea a otras issues (una alta, una credencial, un dato). Hazlo sin cambiar el alcance. Si exige pagar, firmar algo legal o crear una cuenta a nombre del usuario, para y pregunta."},
  "plan-epic":{n:"plan epic",d:/*tr*/"Crea el plan de una epic con sus issues hijas.",rule:"Es el plan de una epic. Entrega: destino (qué es «hecho»), lo que aún no sabemos y las issues hijas, cada una con tipo (research, decision, task, build o loop), responsable, «bloqueada por», oráculo (cómo se verifica) y su prompt. Máximo unas 10 issues. Créalas en el tablero con bandeja tablero (colección tasks, siguiente número libre del prefijo, status frontier, blockedBy y epic igual a esta issue) y lista sus IDs al cerrar."},
  build:{n:"build",d:/*tr*/"Implementable con criterios de aceptación: un agente con TDD en su worktree.",rule:"Es una issue implementable con criterios de aceptación. Trabaja con TDD (los tests de los criterios de aceptación antes que el código) en tu propio worktree. Verifica ejecutando, no suponiendo, y deja un PR."},
  recordatorio:{n:"recordatorio",d:/*tr*/"Insiste al usuario desde su fecha hasta que decide; nunca bloquea a la IA.",rule:"Es un recordatorio del usuario: no lo trabajas ni esperas por él. Si algo tuyo depende de su respuesta, aparca esa tarea (later) hasta que decida; no la bloquees con blockedBy."},
  loop:{n:"loop",d:/*tr*/"Build con batería: itera hasta converger contra un expected aprobado.",rule:"Es un build con batería de pruebas. Itera contra el expected aprobado hasta converger o hasta el tope de iteraciones. En cada iteración apunta la métrica frente al expected. No cambies el expected: si crees que está mal, pregúntalo."}
};
const KIND_ES={research:"investigar",decision:"decidir",task:"hacer","plan-epic":"planificar",build:"construir",loop:"iterar",recordatorio:"recordar"};
const KORDER=["research","decision","task","plan-epic","build","loop","recordatorio"];
const PRI={1:"Urgente",2:"Alta",3:"Media",4:"Baja"};
/* En la barra lateral solo van Mazo, Chat, En directo, lo que la persona fije y «Más» (el buscador de vistas, nav-movil.js).
   La vista abierta a pantalla completa se ve siempre en ella, aunque no esté fijada. Las vistas de extensión (BandejaExt.vista) se añaden en syncViews(): las que nadie
   registra no salen. */
const VIEWS_BASE=[["bandeja","Bandeja"],["chat","Chat"],["ajustes","Ajustes"],["silla","Mi silla"],["directo","En directo"],["empresas","Por empresa"],["roles","Por responsable"],["todas","Todas"]];
const MAS_BASE=["empresas","roles","todas"];
/* Estas vistas siguen existiendo (y sus ids quedan reservados), pero no salen en el menú. */
const VIEWS_OCULTAS=new Set(["silla","empresas","roles"]);
let VIEWS=VIEWS_BASE.slice(), INTERNAS=new Set(), EXT_IDS=new Set(), EXT_ICON=Object.create(null), EXT_IMG=Object.create(null), EXT_FIJAS=[], FEED_ROTO=false;
/* Un icono de extensión es el SVG interior de 14 por 14: solo formas básicas con atributos de dibujo, nada de
   scripts, estilos ni enlaces. Si no cumple, se usa el icono genérico (el contenido lo escribe quien instala la extensión). */
const SVG_ATTRS="d|fill|stroke|stroke-width|stroke-linecap|stroke-linejoin|stroke-dasharray|fill-rule|clip-rule|opacity|fill-opacity|stroke-opacity|cx|cy|r|rx|ry|x|y|x1|x2|y1|y2|width|height|points|transform";
const SVG_VAL='"[^"<>&\\\\]*"';
const SVG_TAG=new RegExp("<(?:path|circle|rect|line|polyline|polygon|ellipse|g)(?:\\s+(?:"+SVG_ATTRS+")="+SVG_VAL+")*\\s*/?>|</g>","g");
function iconoSeguro(v){
  if(typeof v!=="string"||!v||v.length>1500) return "";
  const rest=v.replace(SVG_TAG,"").trim();
  return rest===""&&!/url\s*\(|javascript:|data:/i.test(v)?v:"";
}
const ICONO_GENERICO='<rect x="2.5" y="2.5" width="9" height="9" rx="2" fill="none" stroke="currentColor" stroke-width="1.4"/><circle cx="7" cy="7" r="1.2" fill="currentColor"/>';
const ICONO_IMG=/^\/api\/plugins\/[a-z0-9-]{2,40}\/icono(\?v=[\w.-]{1,60})?$/;
/* La insignia de una vista de extensión (`insignia()` -> {n?, punto?, titulo?}): un número o un punto, con su texto. */
function insigniaNav(k,clase){
  const x=EXT_IDS.has(k)&&SBN.insigniaVista?SBN.insigniaVista(k):null;
  if(!x) return "";
  const tit=typeof x.titulo==="string"?x.titulo:"";
  if(x.punto) return `<span class="cnt-punto${k===/*id*/"proyectos"||k===/*id*/"objetivos"?" parado":""}" title="${esc(tit)}" role="img" aria-label="${esc(tit)}"></span>`;
  return Number(x.n)>0?`<span class="${clase||"cnt"}" title="${esc(tit)}">${Number(x.n)}</span>`:"";
}
function syncViews(){
  const ext=(SBN.vistasExt?SBN.vistasExt():[]).filter(v=>v&&typeof v.id==="string"&&!VIEWS_BASE.some(b=>b[0]===v.id));
  const par=v=>[v.id,String(v.nombre||v.id)];
  /* `despues`: la pestaña va justo tras la de esa vista del núcleo (p. ej. la Bandeja) o tras la de otra vista de
     extensión ya colocada (Aprendizajes tras el Feed); si no es ninguna de ellas, queda en su sitio de siempre.*/
  const sueltas=ext.filter(v=>v.grupo!=="mas"), base=VIEWS_BASE.filter(v=>!MAS_BASE.includes(v[0])), enBase=new Set(base.map(b=>b[0]));
  const ppal=base.flatMap(b=>[b,...sueltas.filter(v=>v.despues===b[0]).map(par)]);
  const trasExt=sueltas.filter(v=>!enBase.has(v.despues)&&v.despues&&sueltas.some(o=>o.id===v.despues&&o.id!==v.id));
  ppal.push(...sueltas.filter(v=>!enBase.has(v.despues)&&!trasExt.includes(v)).map(par));
  [...trasExt].reverse().forEach(v=>{const i=ppal.findIndex(p=>p[0]===v.despues); if(i<0) ppal.push(par(v)); else ppal.splice(i+1,0,par(v));}); /* al revés: varias tras la misma quedan en su orden */
  const mas=ext.filter(v=>v.grupo==="mas");
  VIEWS=ppal.concat(VIEWS_BASE.filter(v=>MAS_BASE.includes(v[0])),mas.map(par));
  EXT_FIJAS=ext.filter(v=>v.fijada).map(v=>v.id); INTERNAS=new Set(ext.filter(v=>v.interna).map(v=>v.id)); /* sin menú: solo con /#id */
  FEED_ROTO=ext.some(v=>v.id==="cartas"&&v.rota);
  EXT_IDS=new Set(ext.map(v=>v.id)); EXT_ICON=Object.create(null); EXT_IMG=Object.create(null);
  /* El icono de un plugin es de un desconocido: solo como imagen y solo desde su ruta del núcleo. */
  ext.forEach(v=>{EXT_ICON[v.id]=iconoSeguro(v.icono); if(ICONO_IMG.test(v.imagen||"")) EXT_IMG[v.id]=v.imagen;});
}

/* ---------- Estado ---------- */
const COLS=["scopes","roles","goals","tasks","config","gpu"];
const D={}; COLS.forEach(c=>D[c]=Object.create(null)); /* sin prototipo: un id «constructor» no es un documento */
const got={}; COLS.forEach(c=>got[c]=false);
const canWrite=false; /* Crear, borrar y mover el tablero de los agentes, solo con `bandeja tablero`*/
/* Las tareas del usuario (ámbito personal o responsable «yo») sí se editan en su ficha, con
   PATCH /api/tareas/{id} y la versión que trajo /api/datos. El núcleo comprueba lo mismo (es_tuya). */
const VER=Object.create(null), SRV=Object.create(null); /* versión y copia del servidor de cada tarea */
let conn="loading", seq=0;
let curScope=lsGet("sl2-scope")||null, empTab=lsGet("sl2-emptab")||/*id*/"tareas";
const ssGet=k=>{try{return sessionStorage.getItem(k);}catch(e){return null;}};
const ssSet=(k,v)=>{try{sessionStorage.setItem(k,v);}catch(e){}};
/* La vista se recuerda solo en esta pestaña: al abrir la app se entra siempre por el Mazo (si no está, por la bandeja). */
let view=ssGet("sb-vista")||"cartas"; /* se valida en boot(), cuando ya están registradas las vistas de extensión */
let masAbierta=false, masQ="", masSel=0; /* «Más», el buscador de vistas (nav-movil.js): abierto, lo escrito y la fila elegida */
/* En el escritorio, una vista elegida en «Más» se abre en un panel reducido sobre lo que había (`flotaDe`: a dónde se vuelve al
   cerrarlo). Es la misma vista de siempre con otro marco: «Pantalla completa» la abre entera y «Fijar» la deja en la barra. */
let flota=false, flotaDe=null;
const esMovil=()=>typeof matchMedia==="function"&&matchMedia("(max-width:760px)").matches;
let sideOpen=false, sideWant=false, sideT=0, ptrSide=false, ptrTouch=false;
let fScope="all", fOwner="all", fArea="all", q="";
let openTask=null, openRole=null;
const openFolds=new Set((lsGet("sl2-folds")||"").split("|").filter(Boolean));
const dxAbre=new Set((lsGet("sb-dx-abiertas")||"").split("|").filter(Boolean)); /* En directo: bloques desplegados; los demás, plegados en una línea */
const dxSave=()=>lsSet("sb-dx-abiertas",[...dxAbre].join("|"));
const dxOpen=k=>dxAbre.has(k)?" open":"";
function dxSyncAll(){const ks=[...document.querySelectorAll("#content details[data-dxfold]")].map(d=>d.dataset.dxfold);document.querySelectorAll('.dx-all [data-act="dxall"]').forEach(x=>{x.disabled=x.dataset.id==="abrir"?ks.every(k=>dxAbre.has(k)):!ks.some(k=>dxAbre.has(k));});}

const cfg=()=>D.config.main||{};
// `focus` es un scope o, una lista: varias empresas en foco a la vez.
const focusIds=()=>{const f=cfg().focus;return (Array.isArray(f)?f:[f]).filter(x=>typeof x==="string"&&x);};
const isFocus=id=>focusIds().includes(id);
const focusScopes=()=>focusIds().map(id=>D.scopes[id]).filter(Boolean);
const focusScope=()=>focusScopes()[0]||null;
const focusNames=()=>focusScopes().map(s=>s.name).join(" y ");
const scope=id=>{const s=D.scopes[id]||{id:id,name:id||"Sin ámbito",type:"personal"};return Object.assign({},s,{color:col(s.color)});};
/* Primero los que más tokens tienen asignados (app.js); a igualdad, el orden de siempre. */
const asignadoDe=s=>window.SBN&&SBN.asignadoDe?SBN.asignadoDe(s.id):0;
const scopesArr=()=>Object.values(D.scopes).filter(s=>!s.fuera).sort((a,b)=>asignadoDe(b)-asignadoDe(a)||rankScope(a)-rankScope(b));
function rankScope(s){ if(isFocus(s.id)) return -100+focusIds().indexOf(s.id); if(s.type==="personal") return -50+(s.order||0); return s.order||0; }
const rolesArr=()=>Object.values(D.roles).sort((a,b)=>rankScope(scope(a.scope))-rankScope(scope(b.scope))||(a.order||99)-(b.order||99)||a.name.localeCompare(b.name));
const tasksArr=()=>Object.values(D.tasks);
const goalOf=id=>{const g=D.goals[id];return g&&!g.oculto?g:null;}; /* `oculto`: un objetivo quitado */
const goalsOf=id=>Object.values(D.goals).filter(g=>g.scope===id&&!g.oculto).sort((a,b)=>(a.order||99)-(b.order||99)||(a.due||"9").localeCompare(b.due||"9"));
const isPaused=s=>!!s&&s.type==="company"&&!isFocus(s.id);
const taskPaused=t=>!!t.later||isPaused(D.scopes[t.scope]);
const pausedLabel=()=>"En pausa hasta completar "+(focusNames()||"la empresa en foco");
const laterLabel=()=>"Después de "+(focusNames()||"la empresa en foco");
const conClaude=()=>!!(SBN.tareasDeClaude&&SBN.tareasDeClaude()); /* sin otro lanzador, quien no es «yo» ni un rol es Claude */
function ownerName(o,short){ if(!o||o==="yo") return "Yo"; const r=D.roles[o]; if(!r) return conClaude()?"Claude":o; const n=SBAreas.nombre(r.name); return short?n:n+" de "+scope(r.scope).name; }
/* Quién lleva la tarea: si es de un rol y tiene un área escrita, la del área (es la que la trabaja). */
const respDe=t=>!isMine(t)&&SBAreas.areaDe({owner:t.owner})&&!SBAreas.esZona(t)?SBAreas.nombreArea(SBAreas.areaDe(t))+" de "+scope(t.scope).name:ownerName(t.owner);
function areaOf(t){ const s=D.scopes[t.scope]; return s&&s.areas&&t.area?s.areas.find(a=>a.k===t.area)||null:null; }
const colorOf=t=>{const a=areaOf(t);return a&&a.c?col(a.c):scope(t.scope).color;};
const idcmp=(a,b)=>a.id.localeCompare(b.id,undefined,{numeric:true});
const impact=t=>(isFocus(t.scope)?2:0)+(t.goal?1:0);
const byPri=(a,b)=>(a.priority||9)-(b.priority||9)||impact(b)-impact(a)||(a.due||"9").localeCompare(b.due||"9")||idcmp(a,b);
const byDue=(a,b)=>(a.due||"9").localeCompare(b.due||"9")||(a.priority||9)-(b.priority||9)||idcmp(a,b);
const isMine=t=>!t.owner||t.owner==="yo";
const canEdit=t=>!!t&&(isMine(t)||!!(D.scopes[t.scope]&&D.scopes[t.scope].type==="personal"))&&rawSt(t)!=="cancelled"; /* una cancelada no se edita: se reabre */
const rawSt=t=>{const s=own(OLDST,t.status)?OLDST[t.status]:t.status;return own(ST,s)?s:"frontier";}; /* solo estados conocidos: van a atributos */
const openBlockers=t=>(Array.isArray(t.blockedBy)?t.blockedBy:[]).filter(id=>id!==t.id&&D.tasks[id]&&D.tasks[id].kind!=="recordatorio"&&rawSt(D.tasks[id])!=="done"); /* un recordatorio nunca bloquea*/
function stOf(t){const s=rawSt(t); if((s==="pending"||s==="frontier")&&Array.isArray(t.blockedBy)&&t.blockedBy.length) return openBlockers(t).length?"pending":"frontier"; return s;}
const isDone=t=>rawSt(t)==="done";
const isClosed=t=>{const s=rawSt(t);return s==="done"||s==="cancelled";}; /* una cancelada está cerrada, pero no hecha */
const lateOf=t=>!!t.due&&!isClosed(t)&&t.due<today();
const ovdTag=t=>lateOf(t)?`<span class="tag overdue" title="Vencía el ${esc(fmtLong(t.due))}">fuera de fecha</span>`:"";
const TL_DW=30;
const qOpen=t=>!!(t.question&&t.question.text&&!t.question.answer);
const asksMe=t=>qOpen(t)&&t.question.to==="yo"&&!isClosed(t); /* una cancelada ya no pregunta */
const cosOf=sc=>Object.values(D.roles).find(r=>r.scope===sc&&SBAreas.esCoordinacion(r.id))||null;
function nextQ(){let n=0;tasksArr().forEach(t=>[t.question].concat(t.qlog||[]).forEach(q=>{const m=q&&/^q(\d+)$/i.exec(q.id||"");if(m)n=Math.max(n,+m[1]);}));return "q"+(n+1);}
/* ---------- Entregable, coste y procedencia ---------- */
function fmtTok(n){n=+n||0;const f=(v,u)=>v.toLocaleString("es-ES",{maximumFractionDigits:1})+" "+u;if(Math.abs(n)>=1e6)return f(n/1e6,"M");if(Math.abs(n)>=1e3)return f(n/1e3,"k");return n.toLocaleString("es-ES");}
const tokHtml=n=>`<span title="${esc((+n||0).toLocaleString("es-ES"))} tokens">${esc(fmtTok(n))}</span>`;
function fmtDur(s){s=Math.round(+s||0);if(s<60)return s+" s";const m=Math.round(s/60);if(m<60)return m+" min";const h=Math.floor(m/60),r=m%60;return h+" h"+(r?" "+r+" min":"");}
const fmtAt=a=>/^\d{4}-\d{2}-\d{2}/.test(String(a||""))?esc(fmtShort(String(a).slice(0,10))):"";
const taskLink=id=>D.tasks[id]?`<button type="button" class="tlink" data-open="${esc(id)}" title="${esc(D.tasks[id].title)}">${esc(id)}</button>`:`<span class="tlink off">${esc(id)}</span>`;
const evHtml=x=>/^https?:\/\/\S+$/i.test(String(x))?`<a href="${esc(x)}" target="_blank" rel="noopener">${esc(x)}</a>`:esc(x);
const VERD={cumple:"Cumple",parcial:"Parcial",falla:"Falla"};
const noDelTag=t=>{const v=(cfg().issueModel||{}).v2Since;return v&&isDone(t)&&!t.deliverable&&t.doneOn&&t.doneOn>=v?`<span class="tag nodel" title="Cerrada sin entregable (resumen de lo hecho y la comprobación)">sin entregable</span>`:"";};
function delivHtml(d,t){
  const c=d.check&&typeof d.check==="object"?d.check:null, au=d.audit&&typeof d.audit==="object"?d.audit:null;
  const vcls=VERD[d.verdict]?d.verdict:"";
  const lst=(a,h)=>Array.isArray(a)&&a.length?`<div class="dv-l"><b>${h}</b><ul>${a.map(x=>`<li>${esc(x)}</li>`).join("")}</ul></div>`:"";
  let chk="";
  if(c){
    const res=c.result==="pasa"?"✅ Pasa":c.result==="no-pasa"?"❌ No pasa":esc(c.result||"Sin resultado");
    chk=`<div class="dv-chk"><div class="dv-h"><span>Comprobación: ${res}</span>${c.ownOracle?`<span class="tag" title="El oráculo (cómo se verifica) lo escribió quien hizo la tarea, no venía con ella: la auditoría lo revisa primero">oráculo propio</span>`:""}</div>
      ${c.oracle?`<div><span class="k">Oráculo:</span> ${esc(c.oracle)}${t&&t.oracleBy?` <span class="tag" title="Quién fijó el oráculo">${esc(ownerName(t.oracleBy,true))}</span>`:""}</div>`:""}
      ${c.how?`<div><span class="k">Cómo:</span> ${esc(c.how)}</div>`:""}
      ${Array.isArray(c.evidence)&&c.evidence.length?`<div><span class="k">Evidencia:</span><ul class="dv-ev">${c.evidence.map(x=>`<li>${evHtml(x)}</li>`).join("")}</ul></div>`:""}</div>`;
  }
  const fu=Array.isArray(d.followUps)&&d.followUps.length?`<div class="dv-l"><b>Seguimiento:</b> ${d.followUps.map(taskLink).join(" ")}</div>`:"";
  const aud=au?`<div class="dv-aud ${esc(au.result||"")}"><b>Auditoría: ${esc(au.result==="reabierta"?/*tr*/"reabierta":au.result==="ok"?"ok":au.result||"-")}</b>${au.by?" · "+esc(ownerName(au.by,true)):""}${fmtAt(au.at)?" · "+fmtAt(au.at):""}${au.note?`<div class="note" style="margin-top:2px">${esc(au.note)}</div>`:""}</div>`:"";
  return `<div class="dv-h0"><span class="vd ${esc(vcls)}">${esc(VERD[d.verdict]||d.verdict||"Sin veredicto")}</span> <span class="by">${d.by?esc(ownerName(d.by,true)):""}${fmtAt(d.at)?" · "+fmtAt(d.at):""}</span></div>${lst(d.done,"Hecho")}${lst(d.notDone,"No hecho")}${chk}${fu}${aud}`;
}
function costHtml(c){
  if(!c||typeof c!=="object") return "";
  const bm=c.byModel&&typeof c.byModel==="object"?c.byModel:{};
  const ms=Object.keys(bm).sort((a,b)=>(+bm[b].output||0)-(+bm[a].output||0));
  const sum=k=>ms.reduce((n,m)=>n+(+bm[m][k]||0),0);
  const tot=c.total&&typeof c.total==="object"?c.total:{input:sum("input"),output:sum("output"),cacheRead:sum("cacheRead"),cacheWrite:sum("cacheWrite")};
  const tr=(n,x,cls)=>`<tr class="${cls}"><th scope="row">${n}</th><td>${tokHtml(x.output)}</td><td>${tokHtml(x.input)}</td><td>${tokHtml(x.cacheRead)}</td><td>${tokHtml(x.cacheWrite)}</td></tr>`;
  const sup=!!c.naturaleza&&c.naturaleza!=="medido";
  const ses=Array.isArray(c.sessions)?c.sessions.length:0;
  const meta=[c.wallSeconds!=null?"Tiempo "+fmtDur(c.wallSeconds):"",ses?ses+(ses===1?/*tr*/" sesión":/*tr*/" sesiones"):""].filter(Boolean).join(" · ");
  return `<h4>Coste${sup?/*tr*/` <span class="tag sup" title="${esc(c.reason||"Coste estimado, no medido")}">supuesto</span>`:""}</h4>
    <div class="tbl"><table class="ctab"><thead><tr><th scope="col">Modelo</th><th scope="col" title="Tokens que genera el modelo">Salida</th><th scope="col" title="Tokens que lee el modelo">Entrada</th><th scope="col" title="Entrada reutilizada de la caché">Caché lect.</th><th scope="col" title="Entrada guardada en la caché">Caché escr.</th></tr></thead>
    <tbody>${ms.map(m=>tr(esc(m),bm[m]||{},"")).join("")}${tr("Total",tot,"tot")}</tbody></table></div>
    ${meta||(sup&&c.reason)?`<p class="note">${esc(meta)}${sup&&c.reason?`${meta?" · ":""}${esc(c.reason)}`:""}</p>`:""}`;
}
function deliverableSection(t){
  const d=t.deliverable&&typeof t.deliverable==="object"?t.deliverable:null;
  const log=Array.isArray(t.deliverableLog)?t.deliverableLog.filter(e=>e&&typeof e==="object"):[];
  if(!d&&!log.length) return "";
  const old=log.length?`<details class="dlog"><summary>Entregables anteriores (${log.length})</summary>${log.map(e=>`<div class="old">${delivHtml(e,t)}${e.costAtClose?costHtml(e.costAtClose):""}</div>`).join("")}</details>`:"";
  return `<section class="dv">${d?delivHtml(d,t):""}${old}</section>`;
}
function teamCost(sid){
  const ts=tasksArr().filter(t=>t.scope===sid&&t.cost&&typeof t.cost==="object");
  if(!ts.length) return "";
  const by={};
  ts.forEach(t=>{
    const o=t.owner||"yo", b=by[o]||(by[o]={n:0,out:0,inp:0,models:{}}), c=t.cost, bm=c.byModel||{};
    b.n++;
    const sm=k=>Object.keys(bm).reduce((n,m)=>n+(+(bm[m]||{})[k]||0),0);
    b.out+=c.total?+c.total.output||0:sm("output"); b.inp+=c.total?+c.total.input||0:sm("input");
    Object.keys(bm).forEach(m=>{const x=b.models[m]||(b.models[m]={n:0,out:0,inp:0});x.n++;x.out+=+(bm[m]||{}).output||0;x.inp+=+(bm[m]||{}).input||0;});
  });
  const nsup=ts.filter(t=>t.cost.naturaleza&&t.cost.naturaleza!=="medido").length;
  const rows=Object.keys(by).sort((a,b)=>by[b].out-by[a].out).map(o=>{
    const b=by[o];
    return `<tr class="tot"><th scope="row">${esc(ownerName(o,true))}</th><td>${tokHtml(b.out)}</td><td>${tokHtml(b.inp)}</td><td>${b.n}</td></tr>`+
      Object.keys(b.models).sort((x,y)=>b.models[y].out-b.models[x].out).map(m=>`<tr class="sub"><th scope="row">${esc(m)}</th><td>${tokHtml(b.models[m].out)}</td><td>${tokHtml(b.models[m].inp)}</td><td>${b.models[m].n}</td></tr>`).join("");
  }).join("");
  return `<div class="inbox tcost"><div class="ihead"><div style="min-width:0;flex:1"><h3>Coste en tokens por responsable y modelo</h3><div class="sub">Suma de ${ts.length} ${ts.length===1?"tarea con coste registrado":"tareas con coste registrado"}${nsup?` (${nsup} con coste supuesto)`:""}. Salida = tokens que genera el modelo; entrada = tokens que lee.</div></div></div>
    <div class="tbl"><table class="ctab"><thead><tr><th scope="col">Responsable / modelo</th><th scope="col">Salida</th><th scope="col">Entrada</th><th scope="col">Tareas</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
}
/* ---------- GitHub ----------*/
const PRST={open:/*tr*/"abierto",merged:/*tr*/"fusionado",closed:/*tr*/"cerrado"};
/* Fase de entrega: el paso del camino rama → PR → CI → fusión → despliegue en el que está atascado el cambio.*/
const FASE={"sin-subir":"Hay commits solo en local: falta subir la rama","sin-pr":"La rama está subida pero sin PR","ci-roto":"El CI del PR falla","fusionado":"Fusionado, pero aún no desplegado","listo-para-fusionar":"CI verde: falta fusionar","ci-en-curso":"El CI lleva mucho en cola o corriendo","pr-abierto":"PR abierto sin avance","pr-abierto-hecha":"Marcada como hecha, pero su PR sigue sin fusionar"};
/* En qué punto del camino va el cambio (lo dice la ficha; la etiqueta de arriba solo avisa de lo atascado). */
const FASE_AHORA={"sin-subir":/*tr*/"Commits sin subir","sin-pr":/*tr*/"Rama subida, sin PR","ci-roto":/*tr*/"El CI del PR falla","ci-en-curso":/*tr*/"CI en marcha","pr-abierto":/*tr*/"PR abierto","listo-para-fusionar":/*tr*/"CI verde, listo para fusionar","fusionado":/*tr*/"Fusionado, sin desplegar","desplegado":/*tr*/"Desplegado","integrado":/*tr*/"Fusionado"};
const gitOf=t=>t.git&&typeof t.git==="object"?t.git:null;
const safeUrl=u=>/^https:\/\/github\.com\//.test(String(u||""))?u:"#";
const isCode=t=>t.kind==="build"||t.kind==="loop";
const gitCount=g=>+g.commitCount||(Array.isArray(g.commits)?g.commits.filter(Boolean).length:0);
/* Sin PR: solo cuenta en tareas de código (los docs pueden ir directos a main). */
function noPr(t,g){
  const prs=(Array.isArray(g.prs)?g.prs:[]).filter(Boolean);
  if(prs.length||!isCode(t)||gitCount(g)<=0) return "";
  const br=(Array.isArray(g.branches)?g.branches:[]).filter(Boolean);
  return br.some(b=>+b.ahead>0)?"Sin PR: la rama tiene commits que aún no se han propuesto para revisión.":"Sin PR registrado para esta tarea de código: sus commits no han pasado revisión.";
}
function gitTag(t){
  const g=gitOf(t); if(!g) return "";
  const prs=(Array.isArray(g.prs)?g.prs:[]).filter(Boolean), br=(Array.isArray(g.branches)?g.branches:[]).filter(Boolean);
  const unp=br.some(b=>b&&b.pushed===false&&b.ahead>0);
  const pr=prs.find(p=>p&&p.state==="open")||prs.find(p=>p&&p.state==="merged")||prs[0];
  let o="";
  if(pr) o+=`<span class="tag pr-${esc(pr.state)}" title="${esc(pr.title||"")}">PR #${esc(pr.n)} ${esc(PRST[pr.state]||pr.state)}</span>`;
  if(noPr(t,g)) o+=`<span class="tag nopr" title="${esc(noPr(t,g))}">sin PR</span>`;
  if(unp) o+=`<span class="tag unpushed" title="Hay commits en local que no están en GitHub">sin subir</span>`;
  /* Cerrada y sin estar en producción: se dice aunque esté «hecha» (sin-pr y sin-subir no: casi siempre son ramas viejas). */
  const open=prs.some(p=>p.state==="open");
  if(rawSt(t)==="done"&&(open||g.fase==="fusionado")) o+=`<span class="tag unpushed" title="${esc(open?FASE["pr-abierto-hecha"]:FASE.fusionado)}">sin desplegar</span>`;
  if(g.atascada&&!isClosed(t)&&FASE[g.fase]) o+=`<span class="tag unpushed" title="${esc(FASE[g.fase])}">atascada: ${esc(g.fase)}</span>`;
  return o;
}
function gitSection(t){
  const g=gitOf(t); if(!g) return "";
  const br=(Array.isArray(g.branches)?g.branches:[]).filter(Boolean);
  const prs=(Array.isArray(g.prs)?g.prs:[]).filter(Boolean);
  const cs=(Array.isArray(g.commits)?g.commits:[]).filter(Boolean);
  if(!br.length&&!prs.length&&!cs.length) return "";
  const rn=r=>esc(String(r||"").split("/").pop());
  const d=s=>s?esc(fmtShort(String(s).slice(0,10))):"";
  const lb=br.map(b=>`<li><span class="k">Rama</span><span><a href="${esc(safeUrl(b.url))}" target="_blank" rel="noopener">${esc(b.name)}</a> <code>${rn(b.repo)}</code> · ${+b.ahead||0} ${(+b.ahead===1)?"commit":"commits"} sobre main${b.pushed===false?` <span class="tag unpushed">sin subir</span>`:""}</span></li>`).join("");
  const lp=prs.map(p=>`<li><span class="k">PR</span><span><span class="tag pr-${esc(p.state)}">#${esc(p.n)} ${esc(PRST[p.state]||p.state)}</span> <a href="${esc(safeUrl(p.url))}" target="_blank" rel="noopener">${esc(p.title)}</a> <code>${rn(p.repo)}</code> ${d(p.at)}</span></li>`).join("");
  const lc=cs.map(c=>`<li><span class="k"><a href="${esc(safeUrl(c.url))}" target="_blank" rel="noopener"><code>${esc(c.sha)}</code></a></span><span>${esc(c.msg)} <code>${rn(c.repo)}</code> ${d(c.at)}</span></li>`).join("");
  const n=gitCount(g), more=n>cs.length?`<p class="sub">y ${n-cs.length} commits más</p>`:"";
  return `<section class="gh"><h4>GitHub<span class="by">${g.syncedAt?/*tr*/"actualizado "+d(g.syncedAt):""}</span></h4>
    ${FASE_AHORA[g.fase]?`<p class="sub">Fase: <b>${esc(FASE_AHORA[g.fase])}</b></p>`:""}
    ${br.length||prs.length?`<ul>${lb}${lp}</ul>`:""}${noPr(t,g)?`<p class="sub nopr">${esc(noPr(t,g))}</p>`:(!prs.length&&br.some(b=>+b.ahead>0)?`<p class="sub">Sin PR todavía.</p>`:"")}
    ${cs.length?`<h4 style="margin-top:12px">Últimos commits <span class="by">${n} en total</span></h4><ul>${lc}</ul>${more}`:""}</section>`;
}
const kindTag=t=>t.kind&&own(KIND,t.kind)?`<span class="tag kind ${esc(t.kind)}" title="${esc(KIND[t.kind].d)}">${esc(KIND[t.kind].n)}</span>`:"";
function onDay(t,day){
  if(isClosed(t)) return false;
  if(t.due===day) return true;
  return !!(t.start&&t.start<=day&&t.due&&t.due>=day&&(stOf(t)==="running"||t.priority===1));
}

/* ---------- Iconos ---------- */
function statusIcon(s){
  s=OLDST[s]||s;
  const c=s==="cancelled"?"var(--muted)":s==="done"?"var(--s-done)":s==="running"?"var(--s-prog)":s==="frontier"?"var(--ok)":s==="failed"?"var(--urgent)":s==="blocked-question"?"var(--s-q)":"var(--s-todo)";
  if(s==="failed") return `<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="6.2" fill="${c}"/><path d="M4.8 4.8l4.4 4.4M9.2 4.8l-4.4 4.4" stroke="var(--panel)" stroke-width="1.6" stroke-linecap="round"/></svg>`;
  if(s==="cancelled") return `<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="5.5" fill="none" stroke="${c}" stroke-width="1.5"/><path d="M3.8 10.2l6.4-6.4" stroke="${c}" stroke-width="1.5" stroke-linecap="round"/></svg>`;
  if(s==="blocked-question") return `<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="5.5" fill="none" stroke="${c}" stroke-width="1.5"/><path d="M5.4 5.6a1.7 1.7 0 1 1 2.4 1.5c-.5.3-.8.6-.8 1.2" fill="none" stroke="${c}" stroke-width="1.4" stroke-linecap="round"/><circle cx="7" cy="10.1" r=".8" fill="${c}"/></svg>`;
  if(s==="pending") return `<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="5.5" fill="none" stroke="${c}" stroke-width="1.5" stroke-dasharray="2 2"/></svg>`;
  if(s==="frontier") return `<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="5.5" fill="none" stroke="${c}" stroke-width="1.5"/></svg>`;
  if(s==="running") return `<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="5.5" fill="none" stroke="${c}" stroke-width="1.5"/><path d="M7 3.5 A3.5 3.5 0 0 1 7 10.5 Z" fill="${c}"/></svg>`;
  return `<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="6.2" fill="${c}"/><path d="M4.3 7.2l1.8 1.8 3.6-3.8" fill="none" stroke="var(--panel)" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
}
function priIcon(p){
  p=[1,2,3,4].includes(p)?p:0;
  if(p===1) return `<svg width="14" height="14" viewBox="0 0 14 14" role="img" aria-label="Urgente"><rect x="1" y="1" width="12" height="12" rx="3" fill="var(--urgent)"/><rect x="6.2" y="3.5" width="1.6" height="4.6" rx=".8" fill="var(--panel)"/><circle cx="7" cy="10.2" r=".95" fill="var(--panel)"/></svg>`;
  const lv=p===2?3:p===3?2:1;
  let out=`<svg width="14" height="14" viewBox="0 0 14 14" role="img" aria-label="${PRI[p]||"Sin prioridad"}">`;
  [[2,8,4],[6,5,7],[10,2,10]].forEach((b,i)=>{out+=`<rect x="${b[0]}" y="${b[1]+1}" width="2.6" height="${b[2]}" rx=".8" fill="${i<lv?"var(--muted)":"var(--line)"}"/>`;});
  return out+"</svg>";
}
function navIcon(k){
  /* Reuniones, una onda de voz: un micrófono se confundiría con el botón de pedir. */
  if(k==="reunion") return `<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">${SBNAV.icono(k)}</svg>`;
  if(EXT_IMG[k]) return `<img class="nav-img" src="${esc(EXT_IMG[k])}" alt="" width="14" height="14">`;
  const p={bandeja:'<path d="M2 8.5l1.6-5h6.8L12 8.5V11a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M2 8.5h3l.8 1.5h2.4l.8-1.5h3" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>',
    chat:'<path d="M2.5 3.5a1 1 0 0 1 1-1h7a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H6l-2.5 2v-2h0a1 1 0 0 1-1-1z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>',
    ajustes:'<path d="M2 4h6M11 4h1M2 10h1M6 10h6" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="9.5" cy="4" r="1.6" fill="none" stroke="currentColor" stroke-width="1.4"/><circle cx="4.5" cy="10" r="1.6" fill="none" stroke="currentColor" stroke-width="1.4"/>',
    silla:'<path d="M3 2.5v5.5h8V2.5M3 8v3.5M11 8v3.5M2 8h10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    empresas:'<rect x="2" y="4" width="10" height="8" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M5 4V2.5h4V4" fill="none" stroke="currentColor" stroke-width="1.4"/>',
    roles:'<circle cx="7" cy="5" r="2.4" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M2.5 12c.6-2.3 2.3-3.4 4.5-3.4s3.9 1.1 4.5 3.4" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    crono:'<path d="M2 3.5h5M4 7h6M6 10.5h6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    todas:'<rect x="2" y="2" width="10" height="10" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.4"/>',
    directo:'<circle cx="7" cy="7" r="2" fill="currentColor"/><path d="M3.6 3.6a4.8 4.8 0 0 0 0 6.8M10.4 3.6a4.8 4.8 0 0 1 0 6.8" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>'}[k]||EXT_ICON[k]||ICONO_GENERICO;
  return `<svg width=\"14\" height=\"14\" viewBox=\"0 0 14 14\" aria-hidden=\"true\">${p}</svg>`;
}
function md(src){
  const TLD="com|es|cat|co|org|net|io|eu|dev|app|ai|tv|xyz|online|site|tech|shop|cloud|edu|gov|biz|uk|fr|mx|us|nl|ch|ca|be|ar|eus|gal"; /* igual que enlaces.js */
  const RESTO="(?:(?!&(?:quot|#39|lt|gt);)[^\\s<>\"'`()\\[\\]{}])";
  const URLS=new RegExp(`\\[([^\\]]+)\\]\\((https?:[^)\\s]+)\\)|(^|[\\s(*]|&quot;|&#39;)(https?:\\/\\/${RESTO}+|(?![A-Z][A-Z0-9]*-\\d+\\.)(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\\.)+(?:${TLD})(?![\\w@-]|\\.\\w)(?::\\d{1,5})?(?:[/?#]${RESTO}*)?)`,"g");
  const inline=t=>esc(t).replace(URLS,(m,txt,url,pre,bare)=>{
    if(txt)return `<a href="${url}" target="_blank" rel="noopener">${txt}</a>`;
    const fin=bare.match(/(?:[.,!?*_:]|&#39;|(?<!&(?:amp|lt|gt|quot|#39));)+$/),u=fin?bare.slice(0,-fin[0].length):bare; /* la puntuación final no es de la URL */
    return `${pre}<a href="${/^https?:/.test(u)?u:"https://"+u}" target="_blank" rel="noopener noreferrer">${u}</a>${fin?fin[0]:""}`;}).replace(/\*\*([^*]+)\*\*/g,"<strong>$1</strong>").replace(/`([^`]+)`/g,"<code>$1</code>");
  const lines=String(src||"").split("\n"); let html="",list=null,para=[];
  const flushP=()=>{if(para.length){html+="<p>"+para.map(inline).join("<br>")+"</p>";para=[];}};
  const flushL=()=>{if(list){html+="</"+list+">";list=null;}};
  for(const raw of lines){
    const l=raw.trimEnd(); let m;
    if(!l.trim()){flushP();flushL();continue;}
    if((m=l.match(/^#{2,4}\s+(.*)/))){flushP();flushL();html+="<h4>"+inline(m[1])+"</h4>";continue;}
    if((m=l.match(/^\s*-\s+(.*)/))){flushP();if(list!=="ul"){flushL();html+="<ul>";list="ul";}html+="<li>"+inline(m[1])+"</li>";continue;}
    if((m=l.match(/^\s*\d+\.\s+(.*)/))){flushP();if(list!=="ol"){flushL();html+="<ol>";list="ol";}html+="<li>"+inline(m[1])+"</li>";continue;}
    flushL();para.push(l);
  }
  flushP();flushL();return html;
}

/* ---------- Sincronización ---------- */
function syncHtml(){
  const [c,t]=conn==="loading"?["saving","Cargando…"]:conn==="off"?["bad","Sin conexión con el PC"]:["ok","Al día"];
  return `<span id="sync" class="sync ${c}" role="status" title="Tus tareas se editan en su ficha; las de los agentes, con bandeja tablero o respondiendo en Scroll Builder"><i></i>${t}</span>`;
}
function setSync(){const el=$("#sync");if(el)el.outerHTML=syncHtml();}

/* ---------- Render principal ---------- */
/* ---------- La barra lateral, «Más» y el panel ---------- */
const hayMazo=()=>EXT_IDS.has("cartas")&&!FEED_ROTO; /* un Feed que no arrancó no cuenta: ahí no se podría contestar */
/* Con Feed, la vista Bandeja no existe (ni en el móvil): quien la pide (un enlace, un aviso, «atrás») va al Feed. Solo queda
   para quien quita la extensión del Feed: sin ella no habría dónde contestar. */
const sinBandeja=()=>hayMazo()&&!window.__sbBandejaEnEscritorio; /* la marca es de las pruebas: la lista de quien no tiene Feed */
const vistaReal=v=>v==="bandeja"&&sinBandeja()?"cartas":v==="cartas"&&FEED_ROTO?"bandeja":v; /* y con el Feed roto, al revés */
const ocultas=()=>new Set([...VIEWS_OCULTAS,...INTERNAS,...(sinBandeja()?["bandeja"]:[])]);
const ESP=window.SBESP||{activo:null,nombre:()=>null,inicio:()=>null}; /* el espacio de un plugin, si la persona lo activó (espacios.js) */
/* La barra sencilla la dice la instalación (`config/barra`, barra.py): hasta saberlo, la de siempre. */
const barraDe=()=>D.config.barra||{};
const sitiosVistas=()=>SBNAV.distribuir(VIEWS,ocultas(),ESP.activo,{simple:barraDe().simple===true,movil:esMovil()});
/* La sencilla, solo si se eligió y esta instalación tiene con qué (Feed y Objetivos). */
const esSencilla=()=>barraDe().simple===true&&sitiosVistas().sencilla;
const claveVista=()=>view==="empresa"?"empresa:"+curScope:view;
const nombreVista=k=>k.startsWith("empresa:")?scope(k.slice(8)).name:ESP.nombre(k)||(sitiosVistas().barra.find(v=>v[0]===k)||VIEWS.find(v=>v[0]===k)||[k,k])[1];
function fijadas(rep){if(ESP.activo) return []; /* lo fijado es de la vista habitual: vuelve al salir del espacio */
  const ids=new Set(VIEWS.map(v=>v[0])),fuera=new Set([...ocultas(),...rep.barra.map(b=>b[0])]);
  return SBNAV.fijas.lista(EXT_FIJAS,k=>k.startsWith("empresa:")?!!D.scopes[k.slice(8)]:ids.has(k)&&!fuera.has(k));}
/* Los avisos de las vistas que solo están en «Más»: {suma, puntos, quien}. La Bandeja no cuenta: su número es el del Mazo. */
function avisosMas(rep,sin){
  let suma=0,puntos=0,parado=0;const quien=[];
  rep.grupos.forEach(g=>g.vistas.forEach(([k,n])=>{if(k==="bandeja"||sin.includes(k))return;const x=datoInsignia(k);if(!x)return;if(x.punto){puntos++;if(k===/*id*/"proyectos"||k===/*id*/"objetivos") parado++;quien.push(n);}else if(num(x.n)>0){suma+=num(x.n);quien.push(n);}}));
  return {suma,puntos,soloParado:puntos>0&&puntos===parado,tit:esc("Avisos en: "+quien.join(", "))};
}
function lateralHtml(rep,insignia){
  const fijos=rep.barra.map(b=>b[0]), pins=fijadas(rep), ahora=flota&&flotaDe?flotaDe.clave:claveVista();
  /* La abierta a pantalla completa sale al final mientras se está en ella. Ajustes no: es el engranaje de arriba. */
  const suelta=[...fijos,...pins].includes(ahora)||ahora==="ajustes"||(ahora.startsWith("empresa:")&&!D.scopes[ahora.slice(8)])?[]:[ahora];
  const boton=k=>{const e=k.startsWith("empresa:")?k.slice(8):"",on=k===ahora;
    return `<button class="nav-i ${on?"on":""}" ${e?`data-act="goscope" data-id="${esc(e)}"`:`data-view="${esc(k)}"`} type="button"${on?' aria-current="page"':""} title="${esc(nombreVista(k))}">${e?`<span class="dot" style="background:${scope(e).color}"></span>`:fijos.includes(k)?navIcon(k):iconoMas(k)}<span class="nav-t">${esc(nombreVista(k))}</span>${e?"":insignia(k)}</button>`;};
  const av=avisosMas(rep,pins), aviso=av.suma?`<span class="cnt warn" title="${av.tit}">${av.suma+av.puntos}</span>`:av.puntos?`<span class="cnt-punto${av.soloParado?" parado":""}" title="${av.tit}" role="img" aria-label="${av.tit}"></span>`:"";
  const otras=[...pins,...suelta];
  return `<nav class="nav">${fijos.map(boton).join("")}</nav>${otras.length?`<nav class="nav nav-fijas" aria-label="Vistas fijadas">${otras.map(boton).join("")}</nav>`:""}
      <nav class="nav"><button class="nav-i nav-mas${flota||masAbierta?" on":""}" data-act="mas" type="button" aria-haspopup="dialog" aria-expanded="${masAbierta}" title="Más vistas (Ctrl K)"><svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">${SBNAV.MAS_ICONO}</svg><span class="nav-t">Más</span>${aviso}</button></nav>${ESP.activo?`<nav class="nav nav-volver"><button class="nav-i" data-act="espaciosalir" type="button" title="Volver a Scroll Builder"><svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">${SBNAV.VOLVER}</svg><span class="nav-t">Volver a Scroll Builder</span></button></nav>`:""}`;
}
/* La cabecera del panel reducido: volver al buscador, fijar, ampliar y cerrar. */
function cabPanel(titulo){
  const k=claveVista(), f=fijadas(sitiosVistas()).includes(k);
  return `<div class="top flota-cab"><button class="btn sm" data-act="mas" type="button" aria-label="Volver al buscador de vistas">‹ Vistas</button><h1>${esc(titulo)}</h1><span class="spacer"></span>${k==="ajustes"||ESP.activo?"":`<button class="btn sm flota-pin${f?" on":""}" data-act="fijar" data-id="${esc(k)}" type="button" aria-pressed="${f}">${SBNAV.PIN}<span>${f?"Fijada":"Fijar en la barra"}</span></button>`}<button class="btn sm" data-act="flotaentera" type="button">Pantalla completa</button><button class="mas-x" data-act="flotano" type="button" aria-label="Cerrar el panel"><svg viewBox="0 0 14 14" aria-hidden="true"><path d="M3.5 3.5l7 7M10.5 3.5l-7 7" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" fill="none"/></svg></button></div>`;
}
/* Detrás del panel queda una copia quieta de lo que había (sin ids, datos ni vídeos: nada la encuentra ni la pulsa). */
function ponerFondo(){
  quitarFondo();
  const m=$(".main"); if(!m||!m.cloneNode||m.querySelectorAll("*").length>8000) return;
  const f=document.createElement("div"); f.id="flota-fondo"; f.setAttribute("aria-hidden","true"); f.inert=true;
  const c=m.cloneNode(true);
  c.querySelectorAll("iframe,video,audio,script,.bbar").forEach(x=>x.remove());
  c.querySelectorAll("*").forEach(x=>{[...x.attributes].forEach(a=>{if(a.name==="id"||a.name==="name"||a.name==="for"||a.name.startsWith("data-"))x.removeAttribute(a.name);});});
  const de=$("#content"), a=[...m.querySelectorAll("*")].filter(x=>x.scrollTop>0).slice(0,20).map(x=>[camino(x,m),x.scrollTop]);
  if(de) f.dataset.alto=String(de.scrollTop);
  f.appendChild(c); document.body.appendChild(f);
  a.forEach(([ruta,y])=>{let n=c;for(const i of ruta){n=n&&n.children[i];}if(n)n.scrollTop=y;});
}
function camino(x,raiz){const r=[];while(x&&x!==raiz){r.unshift([...x.parentNode.children].indexOf(x));x=x.parentNode;}return r;}
function quitarFondo(){const f=$("#flota-fondo"); if(f) f.remove();}
function cerrarPanel(){
  const st=history.state, de=flotaDe||{v:"cartas"};
  if(st&&st.sb&&st.f&&st.d>0&&st.a&&!st.a.f&&st.a.v===de.v){history.back();return;} /* lo de detrás es justo lo que había */
  if(de.v==="empresa"){curScope=de.s;empTab=de.e;}
  setView(de.v,{origen:"interno",reemplazar:true});
}
function urgentOn(day){return tasksArr().filter(t=>isMine(t)&&!taskPaused(t)&&t.priority===1&&onDay(t,day));}
function render(alTeclear){
  syncViews();
  if(alTeclear!==true&&SBN.escribiendo()){ /* `alTeclear`: el buscador filtra mientras se escribe en él */ SBN.alSoltar(render); return; } /* no se repinta con un borrador en la mano */
  const root=$("#root");
  if(conn==="off"&&!got.tasks){root.innerHTML=offlineHtml();return;}
  const sc=$("#content"); const keep=sc?sc.scrollTop:0, keepL=sc?sc.scrollLeft:0;
  const T=today(), M=iso(addD(pd(T),1));
  const lim=num(cfg().urgentLimit)||3;
  const nb=SBN.pendientes(), nch=SBN.terminadas(); /* nch: conversaciones que terminaron sin verse */
  const em=SBN.enMarcha?SBN.enMarcha():{n:null,objetivo:0}, nvivo=em.n!==null?em.n:tasksArr().filter(t=>stOf(t)==="running").length; /* En marcha ahora; sin dato del núcleo, las running que se ven*/
  const vivoTxt=`Tareas en marcha ahora${em.objetivo?` (objetivo ${em.objetivo})`:""}`;
  const insigniaLat=k=>k==="bandeja"?(nb?`<span class="cnt warn">${nb}</span>`:""):k==="chat"?(nch?`<span class="cnt fin" title="Conversaciones que terminaron sin que las vieras">${nch}</span>`:""):k==="directo"?`<span class="cnt vivo${nvivo?" on":""}" title="${esc(vivoTxt)}" aria-label="${esc(vivoTxt)}: ${nvivo}">${nvivo}</span>`:insigniaNav(k,"cnt warn");
  if(view==="empresa"&&got.scopes&&!D.scopes[curScope]) view="bandeja";
  view=vistaReal(view); if(flota&&esMovil()){flota=false;quitarFondo();} /* la ventana se estrechó o se ensanchó */
  const isEmp=view==="empresa";
  const title=isEmp?scope(curScope).name:ESP.nombre(view)||(VIEWS.find(v=>v[0]===view)||VIEWS[0])[1];
  const tlw=isEmp&&empTab==="crono"; /* el cronograma global ya no existe: solo el de cada empresa */
  const montado=view==="bandeja"||view==="chat"||view==="ajustes"||EXT_IDS.has(view);
  const body=montado?`<div id="montaje"></div>`:isEmp?viewEmpresa():view==="silla"?viewSilla():view==="directo"?viewDirecto():view==="empresas"?viewEmpresas():view==="roles"?viewRoles():viewTodas();
  const vivo=(view==="plugins"||view==="reunion"||view.startsWith("p-"))&&root.querySelector&&root.querySelector("#content.montado-"+view+" [data-vivo]");
  const html=`<div class="app${flota?" flota":""}${esSencilla()?" simple":""}${hayMic()?" con-mic":""}">${flota?'<div class="flota-vela" data-act="flotano"></div>':""}
    <aside class="side${sideOpen?" abierta":""}" aria-label="Navegación">
      <div class="ws"><button class="ws-logo" data-act="side" type="button" aria-label="Menú" aria-expanded="${sideOpen}">${logoHtml()}</button><div><div class="ws-name">${esc(ESP.activo?ESP.activo.nombre:"Scroll Builder")}</div><div class="ws-sub">${ESP.activo?"Espacio de un plugin":`Foco: ${esc(focusNames()||"sin foco")}`}</div></div></div>
      ${lateralHtml(sitiosVistas(),insigniaLat)}
    </aside>
    <main class="main"${flota?` tabindex="-1" role="dialog" aria-label="${esc(title)}"`:""}>
      ${flota?cabPanel(title):`<div class="top">${isEmp?`<button class="btn sm" data-view="bandeja" type="button" aria-label="Volver">‹</button><span class="dot" style="background:${col(scope(curScope).color)}"></span>`:""}<h1>${esc(title)}</h1><span class="date">${fmtLong(T)}</span><span class="spacer"></span><span id="uso-host"></span>${syncHtml()}<button class="top-aj${view==="ajustes"?" on":""}" data-view="ajustes" type="button" title="Ajustes" aria-label="Ajustes"${view==="ajustes"?' aria-current="page"':""}>${navIcon("ajustes")}</button></div>`}
      ${view==="todas"?filtersHtml():""}${isEmp?empHeader():""}
      <div class="${tlw?"tl-wrap":"scroll"}${montado?" montado-"+esc(view):""}" id="content">${body}</div>
      ${barraMovil(nb,nch,nvivo,vivoTxt)}
    </main>
  </div>`;
  /* Chat, Bandeja y Feed: su nodo ya está puesto; se queda quieto (con su scroll y sus marcos) y solo se pone al día. */
  const quieta=!vivo&&montado&&SBN.montada&&SBN.montada(view)&&root.querySelector&&root.querySelector("#content.montado-"+view);
  if(vivo) repintarAlrededor(root,html);
  else if(quieta){ repintarAlrededor(root,html); SBN.montar(view,null); }
  else { root.innerHTML=html; if(montado) SBN.montar(view,$("#montaje")); }
  pintarMas();
  SBN.montarUso($("#uso-host"));
  if(view==="directo"&&SBN.secciones){ /* secciones de extensión: un fallo no corta el resto. Los controles van encima del resumen; el resto, plegado debajo */
    const arriba=d=>Number.isFinite(d.orden)&&d.orden<DX_ARRIBA&&!d.titulo;
    try{ const cx=ctxDirecto(); SBN.secciones("directo",$("#dx-ext-top"),cx,false,arriba); SBN.secciones("directo",$("#dx-ext"),cx,false,d=>!arriba(d)); }catch(e){ console.error("directo",e); } }
  const nc=$("#content"); if(nc&&view!=="chat"){if(!quieta) nc.scrollTop=keep; /* una vista quieta conserva su scroll, y el Feed lo mueve al contestar */ if(tlw){ if(keepL) nc.scrollLeft=keepL; else {const t=$(".tl-today"); if(t) nc.scrollLeft=Math.max(0,t.offsetLeft-260);} }}
  const fs=$("#q"); if(fs&&document.activeElement!==fs&&fs.dataset.focus){fs.focus();}
  renderSheet();
}
/* Un plugin abierto es un marco aislado: sacarlo de la página lo recarga y pierde lo que tuviera a medias (y en «Plugins»
   se perdería el cursor del buscador). Con uno de ellos a la vista
   se cambia todo lo de alrededor (barra lateral, cabecera, barra del móvil) sin tocar ni mover su contenedor (#content). */
function repintarAlrededor(root,html){
  const molde=document.createElement("template"); molde.innerHTML=html;
  const nuevo=molde.content.firstElementChild, viejo=root.querySelector(".app");
  const cambia=(de,a,queda)=>{
    const quieto=[...de.children].find(queda), hijos=[...a.children], i=hijos.findIndex(queda);
    [...de.children].forEach(x=>{if(x!==quieto) x.remove();});
    hijos.slice(0,i).forEach(x=>de.insertBefore(x,quieto));
    hijos.slice(i+1).forEach(x=>de.appendChild(x));
  };
  const main=viejo.querySelector(":scope>main"), otro=nuevo.querySelector(":scope>main");
  viejo.className=nuevo.className;
  ["role","aria-label","tabindex"].forEach(a=>{if(otro.hasAttribute(a)) main.setAttribute(a,otro.getAttribute(a)); else main.removeAttribute(a);});
  cambia(viejo,nuevo,x=>x.tagName==="MAIN");
  cambia(main,otro,x=>x.id==="content");
}
/* Barra inferior del móvil (nav-movil.js): Mazo, Chat, En directo y Más. Un solo contador de pendientes: el del Mazo. */
function barraMovil(nb,nch,nvivo,vivoTxt){
  const rep=sitiosVistas();
  const insignia=k=>k==="chat"?(nch?`<span class="bb-cnt bb-fin" title="Conversaciones que terminaron sin que las vieras">${nch}</span>`:""):k==="directo"?(nvivo?`<span class="bb-cnt vivo" title="${esc(vivoTxt)}" aria-label="${esc(vivoTxt)}: ${nvivo}">${nvivo}</span>`:""):k==="bandeja"?(nb?`<span class="bb-cnt">${nb}</span>`:""):insigniaNav(k,"bb-cnt");
  const destinos=rep.barra.map(([k,n])=>({id:k,nombre:n,icono:navIcon(k),insignia:insignia(k),on:view===k}));
  const av=avisosMas(rep,[]), suma=av.suma; /* «Más» avisa si alguna vista de dentro tiene aviso */
  const sinVer=nch&&!rep.barra.some(b=>b[0]==="chat"); /* con Chat en «Más», su aviso va en «Más» */
  const puntos=av.puntos+(sinVer?1:0), tit=sinVer&&!suma&&!av.puntos?esc("Avisos en: Chat"):av.tit;
  const masInsignia=suma>0?`<span class="bb-cnt" title="${tit}" role="img" aria-label="${tit}">${suma+puntos}</span>`:puntos?`<span class="cnt-punto${av.soloParado&&!sinVer?" parado":""}" title="${tit}" role="img" aria-label="${tit}"></span>`:"";
  return SBNAV.barraHtml({esc,destinos,mic:hayMic(),masOn:rep.enMas.has(view)||view==="empresa",masAbierta,masInsignia,volver:!!ESP.activo});
}
function datoInsignia(k){return EXT_IDS.has(k)&&SBN.insigniaVista?SBN.insigniaVista(k):null;}
/* «Más» vive fuera de #root: repintar el tablero no lo cierra ni le quita el scroll, el foco ni lo escrito (solo se rehace la lista). */
function datosMas(){
  const nbMas=SBN.pendientes(), rep=sitiosVistas(), pins=fijadas(rep), ahora=claveVista();
  const fila=(k,n)=>({id:k,nombre:n,icono:iconoMas(k),clave:k==="ajustes"||k==="bandeja"||ESP.activo?"":k,fija:pins.includes(k),on:ahora===k,insignia:k==="bandeja"?(nbMas?`<span class="mf-cnt" title="Tarjetas pendientes en la Bandeja">${nbMas}</span>`:""):k==="todas"||k==="ajustes"?"":insigniaNav(k,"mf-cnt")});
  const grupos=rep.grupos.map(g=>({titulo:g.titulo,vistas:g.vistas.map(([k,n])=>fila(k,n))}));
  const proy=scopesArr().map(s=>({id:"empresa:"+s.id,empresa:s.id,clave:ESP.activo?"":"empresa:"+s.id,nombre:s.name||s.id,icono:`<span class="dot" style="background:${col(s.color)}"></span>`,insignia:"",fija:pins.includes("empresa:"+s.id),on:ahora==="empresa:"+s.id}));
  if(proy.length) grupos.push({titulo:"Proyectos",vistas:proy});
  grupos.push({titulo:"En la barra",soloBuscar:true,vistas:rep.barra.map(([k,n])=>Object.assign(fila(k,n),{clave:"",insignia:""}))});
  return {esc,q:masQ,grupos,directo:ESP.activo||!got.config||!rep.sencilla?null:!esSencilla()};
}
const hayMic=()=>esSencilla()&&!ESP.activo&&esMovil();
async function ponerBarra(simple){
  try{ D.config.barra=await SBN.api("/api/barra",{metodo:"POST",cuerpo:{simple}}); render(true); pintarMas(); recargarTareas(); }
  catch(e){ toast("No se ha guardado. Prueba otra vez."); }
}
/* Qué botón o enlace de «Más» es, para encontrarlo tras repintar. */
const claveMas=n=>[n.dataset.act,n.dataset.view,n.dataset.id,n.getAttribute("href")].join("|");
function pintarMas(){
  let host=$("#mas-host");
  if(!masAbierta){ if(host) host.innerHTML=""; return; }
  if(!host){host=document.createElement("div");host.id="mas-host";document.body.appendChild(host);}
  const cu=$(".mas-cuerpo",host);
  if(cu){const keep=cu.scrollTop,f=document.activeElement,foco=f&&cu.contains(f)?claveMas(f):"";
    cu.innerHTML=SBNAV.cuerpoHtml(datosMas());cu.scrollTop=keep;
    if(foco){const n=[...cu.querySelectorAll("button,a[href]")].find(x=>claveMas(x)===foco)||$("#mas-q",host);if(n)n.focus({preventScroll:true});}} /* repintar no saca el teclado de la hoja */
  else {host.innerHTML=SBNAV.masHtml(datosMas());const h=esMovil()?$(".mas-hoja",host):$("#mas-q",host);if(h)h.focus({preventScroll:true});} /* en el móvil no: abriría el teclado */
  marcarMas(false);
}
/* La fila elegida con las flechas (solo en el escritorio; en el móvil se toca). */
function marcarMas(aVista){
  const fs=[...document.querySelectorAll("#mas-host .mas-fila")]; masSel=Math.max(0,Math.min(fs.length-1,masSel));
  fs.forEach((f,i)=>f.classList.toggle("sel",i===masSel)); if(aVista&&fs[masSel]&&fs[masSel].scrollIntoView) fs[masSel].scrollIntoView({block:"nearest"});
}
/* El icono de una fila de «Más»: el que trae la vista; si no trae uno, el de nav-movil.js; si tampoco, el genérico. */
function iconoMas(k){const i=EXT_ICON[k]||k==="reunion"?"":SBNAV.icono(k);return i?`<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">${i}</svg>`:navIcon(k);}
/* Se abre y se cierra sin repintar la vista: con un borrador a medias, render() se aplaza y el buscador saldría tarde. */
let masVuelve=null; /* dónde estaba el cursor al abrirlo */
function marcarBotonMas(){const f=(s,c)=>{const b=$(s);if(b){b.setAttribute("aria-expanded",String(masAbierta));b.classList.toggle("on",c);}};
  f(".nav-mas",flota||masAbierta); f(".bbar .bb-mas",masAbierta||view==="empresa"||sitiosVistas().enMas.has(view));}
function abrirMas(){const a=document.activeElement;masVuelve=a&&a!==document.body?a:null;masAbierta=true;masQ="";masSel=0;syncViews();pintarMas();marcarBotonMas();navPush();}
function ocultarMas(){masAbierta=false;pintarMas();marcarBotonMas();
  const v=masVuelve&&masVuelve.isConnected?masVuelve:$(esMovil()?".bb-mas":".nav-mas"); masVuelve=null; if(v) v.focus({preventScroll:true});}
/* Una carta, un visor o una hoja a pantalla completa tapan la página: el buscador saldría debajo. */
const tapado=()=>{const r=$("#root");return !!(r&&r.inert)||!!document.querySelector(".cj-juego,.vis-full,.pq-hoja,dialog[open]");};
function cerrarMas(){navAtras("m",ocultarMas);}
function offlineHtml(){return `<div class="empty"><b>No llegan los datos del PC.</b><br>¿Está encendido? Se vuelve a intentar solo cada 10 segundos.</div>`;}

/* La conversación de la tarea acabó con una pregunta para el usuario; hasta que conteste,
   nadie la relanza ni la cierra. Se deriva de la sesión (bandeja), no de un campo de la tarea. */
const espDias=e=>e&&+e.dias>=3?+e.dias:0; /* desde 3 días, se dice cuánto lleva */
function espTag(t){const e=SBN.esperando(t.id);if(!e) return "";const d=espDias(e);return `<button class="tag esp${d?" larga":""}" type="button" data-act="verconv" data-id="${esc(e.session)}" title="Abrir la conversación">Esperando tu respuesta${d?" · "+d+" días":""}</button>`;}
/* Lo que las extensiones añaden a una tarea (`BandejaExt.tarea`): etiquetas junto a las de la fila y botones en «En directo» y en su ficha. */
const extTags=t=>(SBN.etiquetasTarea?SBN.etiquetasTarea(t):[]).map(x=>`<span class="tag later" title="${esc(x.titulo)}">${esc(x.texto)}</span>`).join("");
const extAcciones=(t,donde)=>SBN.accionesTarea?SBN.accionesTarea(t,donde):[];
function rowHtml(t,opts){
  opts=opts||{};
  const late=lateOf(t);
  const s=scope(t.scope); const isF=isFocus(t.scope);
  const a=areaOf(t);
  const ar=opts.area?SBAreas.nombreArea(SBAreas.areaDe(t)):""; /* «Todas»: «Área · tipo» bajo el título */
  const sub=opts.area?[ar,KIND_ES[t.kind]].filter(Boolean).join(" · "):"";
  const o=!isMine(t)&&!(ar&&ownerName(t.owner,true)===ar)?`<span class="tag role">${esc(ownerName(t.owner,true))}</span>`:"";
  const og=!opts.noGoal&&t.goal?goalOf(t.goal):null;
  const g=og?`<span class="tag goal" title="Objetivo: ${esc(og.title)}">${esc(og.short||og.title)}</span>`:"";
  const sct=opts.noScope?"":`<span class="tag sc"><span class="dot" style="background:${colorOf(t)}"></span>${esc(a?a.n:s.name)}</span>`;
  const lt=t.later?`<span class="tag later">${esc(laterLabel())}</span>`:"";
  const st=stOf(t), ob=st==="pending"?openBlockers(t):[];
  const bl=ob.length?`<span class="tag blk" title="Bloqueada por ${esc(ob.join(", "))}">espera ${esc(ob.join(", "))}</span>`:"";
  const qt=qOpen(t)?`<span class="tag q" style="color:var(--s-q);border-color:var(--s-q)" title="${esc(t.question.text)}">${esc(t.question.id||"q")} · ${esc(t.question.to==="yo"?"para ti":ownerName(t.question.to,true))}</span>`:"";
  return `<div class="row ${st==="done"?"done":st==="cancelled"?"cancelled":""} ${isF?"focus":""}" style="--sc:${col(s.color)}" data-open="${esc(t.id)}" role="button" tabindex="0" aria-label="${esc(t.id+" "+t.title)}">
    <span class="pr">${priIcon(t.priority)}</span>
    ${canEdit(t)&&st!=="cancelled"?`<button class="st" type="button" data-act="tdone" data-id="${esc(t.id)}" title="${ST[st]}: ${esc(STD[st]||"")} · toca para ${st==="done"?"reabrirla":"cerrarla"}" aria-label="Estado: ${ST[st]}. ${st==="done"?"Reabrir":"Marcar como hecha"}">${statusIcon(st)}</button>`:`<span class="st" title="${ST[st]}: ${esc(STD[st]||"")}" aria-label="Estado: ${ST[st]}">${statusIcon(st)}</span>`}
    <span class="id">${esc(t.id)}</span>
    <span class="tt">${esc(t.title)}${sub?`<small class="tt-sub">${esc(sub)}</small>`:""}</span>
    <span class="meta">${espTag(t)}${extTags(t)}${ovdTag(t)}${noDelTag(t)}${gitTag(t)}${qt}${bl}${lt}${opts.area?"":kindTag(t)}${g}${o}${sct}</span>
    <span class="due ${late?"late":""}">${t.due?fmtShort(t.due):""}</span>
  </div>`;
}
function group(title,items,hint,opts){
  if(!items.length) return "";
  return `<div class="grp"${opts&&opts.drop?` data-drop="${esc(opts.drop)}"`:""}>${title}<span class="n">${items.length}</span>${hint?`<span class="hint">· ${hint}</span>`:""}</div>`+items.map(t=>rowHtml(t,opts)).join("");
}
function fold(key,title,items,hint,cls,opts){
  if(!items.length) return "";
  return `<details class="fold ${cls||""}" data-fold="${esc(key)}" ${openFolds.has(key)?"open":""}><summary class="grp"><span class="chev">›</span>${title}<span class="n">${items.length}</span>${hint?`<span class="hint">· ${hint}</span>`:""}</summary>${items.map(t=>rowHtml(t,opts)).join("")}</details>`;
}

/* ---------- Mi silla ---------- */
function focusStrip(){ return focusScopes().map(focusStripOf).join(""); }
function focusStripOf(f){
  const T=today();
  const ts=tasksArr().filter(t=>t.scope===f.id&&!t.later&&rawSt(t)!=="cancelled");
  const dn=ts.filter(t=>isDone(t)).length;
  const kg=goalsOf(f.id).find(g=>g.kpi);
  const left=f.to?diff(T,f.to):null;
  return `<div class="fstrip" style="--sc:${col(f.color)}">
    <div style="min-width:0"><div class="lbl">Empresa en foco</div><h2><button class="linkbtn" data-act="goscope" data-id="${esc(f.id)}" type="button">${esc(f.name)}</button></h2><div class="obj">${esc(f.objective||"")}</div></div>
    <div class="nums">
      ${kg?`<div class="num"><b>${num(kg.kpi.value)}/${num(kg.kpi.target)}</b><span>${esc(kg.kpi.unit||"")}</span></div>`:""}
      <div class="num"><b>${dn}/${ts.length}</b><span>tareas hechas</span></div>
      ${left!=null?`<div class="num"><b>${Math.max(0,left)}</b><span>${left===1?/*tr*/"día":/*tr*/"días"} hasta ${fmtShort(f.to)}</span></div>`:""}
    </div></div>`;
}
function urgentWarn(day,label){
  const lim=num(cfg().urgentLimit)||3; const u=urgentOn(day);
  if(u.length<=lim) return "";
  return `<div class="warnbox" role="alert"><b>${label} tienes ${u.length} tareas urgentes.</b> Más de ${lim} no caben en un día: baja la prioridad de alguna o muévela de fecha (${u.map(t=>esc(t.id)).join(", ")}).</div>`;
}
function viewSilla(){
  if(!got.tasks) return `<div class="loading">Cargando tus tareas…</div>`;
  const T=today(), M=iso(addD(pd(T),1));
  const mine=tasksArr().filter(isMine);
  const open=mine.filter(t=>!isClosed(t)&&!asksMe(t));
  const asks=tasksArr().filter(t=>asksMe(t)&&!taskPaused(t)).sort(byPri);
  const act0=open.filter(t=>!taskPaused(t)), paused=open.filter(taskPaused);
  const waiting=act0.filter(t=>stOf(t)==="pending"&&((t.start&&t.start<=M)||(t.due&&t.due<=M))).sort(byDue);
  const act=act0.filter(t=>stOf(t)!=="pending");
  const late=act.filter(t=>t.due&&t.due<T).sort(byPri);
  const hoy=act.filter(t=>!late.includes(t)&&onDay(t,T)).sort(byPri);
  const man=act.filter(t=>!late.includes(t)&&!hoy.includes(t)&&onDay(t,M)).sort(byPri);
  /* Resto de la semana: hasta el domingo; de viernes a domingo se incluye también la semana siguiente. */
  const toSun=(7-pd(T).getDay())%7, wEnd=iso(addD(pd(T),toSun<3?toSun+7:toSun));
  const semana=act.filter(t=>!late.includes(t)&&!hoy.includes(t)&&!man.includes(t)&&t.due&&t.due>M&&t.due<=wEnd);
  const marcha=act.filter(t=>!late.includes(t)&&!hoy.includes(t)&&!man.includes(t)&&!semana.includes(t)&&t.start&&t.start<=T&&t.due&&t.due>M).sort(byDue);
  let week="";
  for(let d=iso(addD(pd(T),2));d<=wEnd;d=iso(addD(pd(d),1))){
    const its=semana.filter(t=>t.due===d).sort(byPri), wd=pd(d).toLocaleDateString("es-ES",{weekday:"long"});
    const ttl=wd.charAt(0).toUpperCase()+wd.slice(1), hint=fmtShort(d)+(d>iso(addD(pd(T),toSun))?" · semana que viene":"");
    week+=its.length?group(ttl,its,hint,{drop:d}):`<div class="grp" data-drop="${d}" style="color:var(--muted);font-weight:500">${ttl}<span class="hint">· ${hint} · nada</span></div>`;
  }
  const pausedNow=paused.filter(t=>(t.start&&t.start<=M)||(t.due&&t.due<=M)).sort(byPri);
  const doneToday=mine.filter(t=>isDone(t)&&t.doneOn===T).sort(idcmp);
  let html=focusStrip()+urgentWarn(T,"Hoy")+urgentWarn(M,"Mañana");
  let list=group("Te preguntan",asks,"responde y se desbloquean")+group("Atrasadas",late,"ciérralas o cambia la fecha")+group("Hoy",hoy,fmtLong(T),{drop:T})+group("Mañana",man,fmtLong(M),{drop:M})+week;
  if(!list) list=`<div class="empty box">Nada tuyo para esta semana.</div>`;
  html+=list+fold("silla-marcha","En marcha",marcha,"varios días, aún no vencen")+fold("silla-espera","Esperando a otras tareas",waiting,"pending: arrancan solas al cerrarse lo que las bloquea")+fold("silla-pausa",pausedLabel(),pausedNow,"no cuentan hasta entonces","paused")+group("Hecho hoy",doneToday);
  const wk=iso(addD(pd(T),7));
  const chips=rolesArr().filter(r=>!isPaused(D.scopes[r.scope])).map(r=>{const n=tasksArr().filter(t=>t.owner===r.id&&!isClosed(t)&&!t.later&&(!t.start||t.start<=wk)).length;return n?`<button class="chip" data-role="${esc(r.id)}" type="button"><span class="dot" style="background:${col(scope(r.scope).color)}"></span>${esc(ownerName(r.id))} · ${n}</button>`:"";}).join("");
  if(chips) html+=`<div class="deleg">Delegado esta semana:${chips}</div>`;
  return html;
}

/* ---------- En directo ---------- */
function ago(isoStr){
  if(!isoStr) return "";
  const m=Math.max(0,Math.round((Date.now()-new Date(isoStr).getTime())/60000));
  if(!isFinite(m)) return "";
  if(m<1) return /*tr*/"ahora"; if(m<60) return `hace ${m} min`;
  const h=Math.round(m/60); if(h<48) return `hace ${h} h`;
  return `hace ${Math.round(h/24)} d`;
}
/* directo:start */
/* «En directo»: quién trabaja en qué empresa y qué está haciendo. modeloDirecto es pura.
   Cada tarea llega con st (su estado calculado) y paused. */
const DIR_ACTIVO=2*36e5, DIR_SIN=864e5; /* trabajando: señal en las últimas 2 h; sin señal: más de 24 h */
const DIR_FR={activo:0,quieto:1,sin:2};
const dirOwn=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
const beatOf=t=>(t.lane&&t.lane.beatAt)||t.updatedAt||t.startedAt||null;
function frescura(t,now){const b=Date.parse(beatOf(t)||"");if(isNaN(b))return "sin";const d=now-b;return d<DIR_ACTIVO?"activo":d<DIR_SIN?"quieto":"sin";}
/* Con un proceso vivo detrás (BandejaExt.procesos), la frescura es la de su actividad (minutos desde la última), no la del lane. */
function frescuraRun(min){return min==null?"quieto":min*6e4<DIR_ACTIVO?"activo":min*6e4<DIR_SIN?"quieto":"sin";}
/* Quién: el que lleva el lane (una tarea puede ser tuya y trabajarla otro rol); sin lane, el dueño. */
function quienDir(t,roles){
  const ln=t.lane&&typeof t.lane.by==="string"&&t.lane.by?t.lane.by:"";
  const by=ln||(typeof t.owner==="string"&&t.owner?t.owner:"yo");
  if(by==="yo") return {id:"yo",name:"Tú"};
  if(dirOwn(roles,by)&&roles[by]&&roles[by].name) return {id:by,name:SBAreas.nombre(String(roles[by].name))};
  const sc=String(t.scope||""), suf=sc&&by.indexOf(sc+"-")===0?by.slice(sc.length+1):by;
  return {id:by,name:SBAreas.deSufijo(suf)};
}
function siglaDir(name){
  const sg=SBAreas.sigla(name);
  if(sg) return sg;
  if(name.length<=4) return name;
  return name.split(/\s+/).filter(Boolean).map(w=>w[0]).join("").slice(0,3).toUpperCase();
}
function modeloDirecto(o){
  const now=o.now, roles=o.roles||{}, order=o.scopeOrder||[];
  const rank=id=>{const i=order.indexOf(id);return i<0?order.length:i;};
  const by=Object.create(null), att=[];
  const co=id=>by[id]||(by[id]={id:id,seats:[],epics:[],sin:[],ready:0,att:0,seat:Object.create(null)});
  /* tarea → {minutos, ultima} de sus procesos vivos, si una extensión los da (BandejaExt.procesos); null = sin dato: todo `running` cuenta como en marcha */
  const runs=o.runs&&typeof o.runs==="object"?o.runs:null, sinProc=[];
  /* las «sin proceso» que enseña la lista de la extensión (null = no la da: se cuentan las de aquí) */
  const enLista=o.sinLista&&typeof o.sinLista==="object"?o.sinLista:null;
  (o.tasks||[]).forEach(t=>{
    if(!t||typeof t!=="object"||!t.id) return;
    const st=t.st, c=co(String(t.scope||""));
    if(st==="frontier"){ if(!t.paused) c.ready++; return; }
    if(st==="blocked-question"||st==="failed"){ c.att++; att.push(t); return; }
    if(st!=="running") return;
    if(t.kind==="plan-epic"&&!(t.lane&&t.lane.by)){ c.epics.push(t); return; } /* una epic abierta no es trabajo de nadie: lo son sus hijas */
    const run=runs&&dirOwn(runs,t.id)?runs[t.id]:null;
    if(runs&&!run&&frescura(t,now)!=="activo"){ if(!enLista||dirOwn(enLista,t.id)){ c.sin.push(t); sinProc.push(t); } return; } /* reclamada y sin nadie detrás: no es «en marcha» */
    const w=quienDir(t,roles);
    let s=c.seat[w.id];
    if(!s){ s={who:w.id,name:w.name,sigla:siglaDir(w.name),fresh:"sin",beat:null,tasks:[]}; c.seat[w.id]=s; c.seats.push(s); }
    s.tasks.push({t:t,fresh:run?frescuraRun(run.minutos):frescura(t,now),beat:(run&&run.ultima)||beatOf(t)});
  });
  const bt=x=>{const b=Date.parse(x||"");return isNaN(b)?0:b;};
  const all=Object.keys(by).map(k=>by[k]);
  /* con las listas que cuenta el servidor (las que de verdad puede coger), solo esas */
  if(o.listas) all.forEach(c=>{c.ready=dirOwn(o.listas,c.id)?o.listas[c.id]:0;});
  all.forEach(c=>{
    delete c.seat;
    c.seats.forEach(s=>{
      s.tasks.sort((a,b)=>DIR_FR[a.fresh]-DIR_FR[b.fresh]||bt(b.beat)-bt(a.beat));
      s.fresh=s.tasks[0].fresh; s.beat=s.tasks[0].beat;
    });
    c.seats.sort((a,b)=>DIR_FR[a.fresh]-DIR_FR[b.fresh]||bt(b.beat)-bt(a.beat)||a.name.localeCompare(b.name));
  });
  const byRank=(a,b)=>rank(a.id)-rank(b.id)||a.id.localeCompare(b.id);
  const companies=all.filter(c=>c.seats.length).sort(byRank);
  const idle=all.filter(c=>!c.seats.length&&(c.ready||c.att||c.epics.length||c.sin.length)).sort(byRank);
  const qYo=t=>!!(t.question&&t.question.text&&!t.question.answer&&t.question.to==="yo");
  const attRank=t=>qYo(t)?0:t.st==="failed"?1:2;
  att.sort((a,b)=>attRank(a)-attRank(b)||(a.priority||9)-(b.priority||9)||String(a.id).localeCompare(String(b.id),undefined,{numeric:true}));
  const people=new Set(), jobs=companies.reduce((n,c)=>n+c.seats.reduce((m,s)=>{people.add(s.who);return m+s.tasks.length;},0),0);
  let stale=0; companies.forEach(c=>c.seats.forEach(s=>s.tasks.forEach(x=>{if(x.fresh==="sin")stale++;})));
  return {companies:companies,idle:idle,att:att,totals:{
    running:jobs,people:people.size,companies:companies.length,stale:stale,...(runs?{sinProceso:enLista?Object.keys(enLista).length:sinProc.length}:{}),
    ask:att.filter(qYo).length,failed:att.filter(t=>t.st==="failed").length,
    waiting:att.filter(t=>!qYo(t)&&t.st!=="failed").length,ready:all.reduce((n,c)=>n+c.ready,0)}};
}
/* directo:end */
/* GPU ahora: documento gpu/main {device, holder {task, by, since, beatAt, note} | null, queue [{task, by, at, note}], lastAction}. Lo escriben los agentes.*/
const gpuDoc=()=>D.gpu.main&&typeof D.gpu.main==="object"?D.gpu.main:{};
const gpuHolder=()=>{const h=gpuDoc().holder;if(h==null)return null;return h&&typeof h==="object"&&h.task?h:{task:"?",bad:true,note:"Turno mal escrito en gpu/main: "+JSON.stringify(h).slice(0,120)};};
const gpuQueue=()=>(Array.isArray(gpuDoc().queue)?gpuDoc().queue:[]).filter(x=>x&&typeof x==="object"&&x.task);
function gpuWarn(h){
  if(!h) return "";
  if(h.bad) return "Alguien escribió el turno sin el formato {task, by, since}: revisa quién usa la GPU o libérala.";
  const t=D.tasks[h.task], s=t?stOf(t):null;
  if(!h.pid&&t&&s!=="running") return `${h.task} ya no está en marcha (${ST[s]||s}) y sigue con la GPU: si nadie la está usando, libérala.`;
  const b=h.beatAt||h.since;
  if(b&&(Date.now()-new Date(b).getTime())>432e5) return `Sin señales desde ${ago(b)}: puede ser un turno olvidado.`;
  return "";
}
function gpuTag(t){
  const h=gpuHolder(); if(h&&h.task===t.id) return `<span class="tag gpuh" title="Tiene la GPU ahora">GPU</span>`;
  const i=gpuQueue().findIndex(x=>x.task===t.id);
  return i>=0?`<span class="tag gpuq" title="Esperando turno de GPU">GPU · cola ${i+1}</span>`:"";
}
function gpuRow(x,lead){
  const t=D.tasks[x.task], who=x.by?ownerName(x.by,true):"";
  const when=lead==="h"?(x.since?"desde "+ago(x.since):""):(x.at?"en cola "+ago(x.at):"");
  const beat=lead==="h"&&x.beatAt&&x.beatAt!==x.since?"última señal "+ago(x.beatAt):"";
  return `<div class="lrow" ${t?`data-open="${esc(x.task)}" role="button" tabindex="0"`:""} aria-label="${esc(x.task+(t?" "+t.title:""))}">
    <div class="l1">${lead==="h"?`<span class="pulse" aria-hidden="true"></span>`:`<span class="qn">${lead}</span>`}<span class="id">${esc(x.task)}</span><span class="tt">${esc(t?t.title:x.pid?"":"Tarea que no está en el tablero")}</span></div>
    <div class="l2">${who?`<span class="tag">${esc(who)}</span>`:""}${when?`<span>${esc(when)}</span>`:""}${beat?`<span>· ${esc(beat)}</span>`:""}</div>
    ${x.note?`<div class="note">${esc(x.note)}</div>`:""}
  </div>`;
}
function gpuCard(){
  if(!got.gpu||!Object.keys(gpuDoc()).length) return ""; /* sin gráfica nadie escribe el turno: no se ve nada */
  const g=gpuDoc(), h=gpuHolder(), qu=gpuQueue(), w=gpuWarn(h);
  const cls=h?(w?"warn":"busy"):"free";
  const st=h?"Ocupada":"Libre";
  const sub=h?"":qu.length?qu[0].pid?`· siguiente: ${esc(qu[0].task)}`:`· siguiente: ${esc(qu[0].task)} (la toma su agente)`:/*tr*/"· nadie espera turno";
  let html=`<details class="gpu ${cls}" data-dxfold="gpu"${dxOpen("gpu")} aria-label="GPU ahora"><summary class="ghead"><span class="dx-chev" aria-hidden="true"></span><h3>GPU</h3><span class="gst">${st}</span><span class="gdev">${esc(g.device||"")}${sub?" "+sub:""}</span><span class="spacer"></span>${h&&canWrite?`<button class="btn sm" data-act="gpufree" type="button" title="Quita el turno de ${esc(h.task)}. Úsalo si se quedó colgado: el agente que la usa no se entera.">Liberar</button>`:""}</summary>`;
  if(h) html+=gpuRow(h,"h")+(w?`<div class="gwarn">${esc(w)}</div>`:"");
  if(qu.length) html+=`<div class="gq"><div class="gql">En cola (${qu.length})</div>${qu.map((x,i)=>gpuRow(x,String(i+1))).join("")}</div>`;
  return html+`</details>`;
}
const DIR_TXT={activo:/*tr*/"trabajando",quieto:/*tr*/"quieto",sin:/*tr*/"sin señal"};
const dirAv=(s,c)=>`<span class="av f-${s.fresh}${s.sigla.length>2?" larga":""}" style="--sc:${col(c)}" title="${esc(s.name+" · "+DIR_TXT[s.fresh])}">${esc(s.sigla)}</span>`;
function dirJob(x){
  const t=x.t, ln=t.lane||{}, nota=typeof ln.note==="string"?ln.note:"";
  return `<div class="dx-job f-${x.fresh}" data-open="${esc(t.id)}" role="button" tabindex="0" aria-label="${esc(t.id+" "+(t.title||""))}">
    <div class="dx-now">${esc(nota||t.title)}</div>
    <div class="dx-meta"><span class="id">${esc(t.id)}</span>${nota?`<span class="tt">${esc(t.title)}</span>`:""}</div>
    <div class="dx-meta">${espTag(t)}${gpuTag(t)}${ovdTag(t)}<span class="fr">${x.beat?(x.fresh==="sin"?"sin señal ":"señal ")+esc(ago(x.beat)):"sin señal nunca"}</span>${t.startedAt?`<span>· empezó ${esc(ago(t.startedAt))}</span>`:""}${ln.where?`<span class="wh" title="Dónde corre">· ${esc(ln.where)}</span>`:""}${extAcciones(t,"directo").map(a=>`<button class="dx-accion" type="button" data-act="extacc" data-id="${esc(t.id)}" data-i="${a.i}" data-donde="directo" title="${esc(a.titulo)}" aria-label="${esc(a.texto+" "+t.id)}">${esc(a.texto)}</button>`).join("")}</div>
  </div>`;
}
function dirSeat(s,c){
  const n=s.tasks.length, rol=D.roles[s.who];
  return `<article class="dx-seat f-${s.fresh}"><header class="dx-who">${dirAv(s,c)}<div class="dx-wn"><b>${esc(s.name)}</b><small>${DIR_TXT[s.fresh]} · ${n} ${n===1?/*tr*/"tarea":/*tr*/"tareas"}</small></div>${rol?`<button class="btn sm" data-role="${esc(s.who)}" type="button">Contexto</button>`:""}</header>${s.tasks.map(dirJob).join("")}</article>`;
}
/* La fila de tarea de «En directo» (DESIGN.md, «Fila de tarea»): la misma en «Esperan algo» y en las listas de las
   extensiones (`SBT.fila`, abajo). `linea` es HTML ya escapado; `extra` va bajo la fila, dentro de ella. La ✕ y su confirmación las
   pone quien sabe cancelar (`SBN_CANCELAR`); `lista` distingue la misma tarea repetida en dos listas. */
function dxFila({lista,id,titulo,color,nombre,icono,linea,extra="",cancela=false,corre=false,yo=false}){
  const C=window.SBN_CANCELAR, x=!!(id&&cancela&&C&&C.enFila), k=lista+":"+id;
  const cab=`${id?`<span class="id">${esc(id)}</span>`:""}<span class="tt">${esc(titulo)}</span>`;
  return `<div class="dx-fila${yo?" yo":""}${x?" con-x":""}"><div class="dx-att">${statusIcon(icono)}<span class="dot" style="background:${col(color)}" title="${esc(nombre||"")}"></span><div class="dx-an">${id?`<button class="dx-at" type="button" data-open="${esc(id)}">${cab}</button>`:`<div class="dx-at">${cab}</div>`}<div class="dx-aw">${linea}</div></div></div>${x?`<button class="dx-x" type="button" data-cnc="x" data-cnc-k="${esc(k)}" data-id="${esc(id)}"${corre?" data-corre":""} aria-label="${esc("Cancelar "+id)}" aria-expanded="${C.abierta(k)}"><span aria-hidden="true">✕</span><small>${"Cancelar"}</small></button>${C.enFila(k)}`:""}${extra}</div>`;
}
/* La misma fila como nodo, para las extensiones (no escriben HTML): `linea` es texto y `mas` un nodo que la sigue. */
function dxFilaNodo(o){
  const m=document.createElement("template"); m.innerHTML=dxFila({...o,linea:esc(o.linea),extra:""});
  const n=m.content.firstElementChild; if(o.mas){ /* se recorta el texto, nunca el botón */
    const aw=n.querySelector(".dx-aw"), txt=document.createElement("span"); txt.textContent=aw.textContent; aw.classList.add("con-mas"); aw.replaceChildren(txt," · ",o.mas);
  }
  return n;
}
function dirAtt(t){
  const st=stOf(t), q=qOpen(t)?t.question:null, who=quienDirName(t);
  const why=st==="failed"?"falló: necesita que alguien intervenga":q?(q.to==="yo"?/*tr*/"te pregunta: "+q.text:/*tr*/"espera a "+ownerName(q.to,true)+": "+q.text):"espera una respuesta";
  return dxFila({lista:"algo",id:t.id,titulo:t.title,color:scope(t.scope).color,nombre:scope(t.scope).name,icono:st,linea:`<b>${esc(who)}</b> · ${esc(why)}`,cancela:true,corre:st==="running",yo:!!(q&&q.to==="yo")});
}
const quienDirName=t=>quienDir(t,D.roles).name;
/* Lo que las secciones de extensión de «En directo» (BandejaExt.seccion("directo")) saben de la vista: las
   empresas con su color y quién es cada persona (nombre y sigla; «cos»: el Chief of Staff). */
function ctxDirecto(){
  return {abierta:k=>dxAbre.has(k),scopes:()=>scopesArr().map(x=>({id:x.id,name:x.name,color:col(x.color)})),
    quien:(w,sc)=>{const n=quienDir({lane:{by:w},scope:sc},D.roles).name;return {name:n,sigla:w==="yo"?"Tú":siglaDir(n),cos:SBAreas.esCoordinacion(w)};}};
}
/* Quién corre de verdad (BandejaExt.procesos): {mapa(), listo()}. La vista espera a saberlo para no enseñar un instante las `running` como gente trabajando. */
const procesos=()=>SBN.procesos?SBN.procesos():null;
const DX_ARRIBA=25; /* las secciones de extensión con `orden` menor que esto y sin `titulo` (los controles) van encima del resumen de «En directo»; las que llevan `titulo` son una línea plegada en la lista de debajo, con las demás */
function viewDirecto(){
  const P=procesos();
  if(!got.tasks||(P&&typeof P.listo==="function"&&!P.listo())) return `<div class="loading">Cargando…</div>`;
  const m=modeloDirecto({tasks:tasksArr().map(t=>Object.assign({},t,{st:stOf(t),paused:taskPaused(t)})),roles:D.roles,scopeOrder:scopesArr().map(s=>s.id),now:Date.now(),sinLista:P&&typeof P.sinProceso==="function"?P.sinProceso():null,runs:P&&typeof P.mapa==="function"?P.mapa():null,listas:P&&typeof P.listas==="function"?P.listas():null});
  const T=m.totals, pl=(n,a,b)=>n===1?a:b;
  /* Las atascadas salen una sola vez, con su porqué y su botón, en la lista de la extensión que las dé */
  const atasco=P&&typeof P.atascadas==="function"?P.atascadas():null, att=m.att.filter(t=>!(atasco&&dirOwn(atasco,t.id)));
  /* cada cifra lleva a la lista donde esas tareas están */
  const aFallidas=att.some(t=>t.st==="failed")?"dx-attn":"dx-sec-runs", aEspera=att.some(t=>t.st!=="failed")?"dx-attn":"dx-sec-runs";
  /* «empresas» solo si el tablero tiene alguna (scopes de tipo «company»); si no, son proyectos. */
  const emp=scopesArr().some(s=>s.type==="company"), grupos=n=>pl(n,emp?/*tr*/"empresa":/*tr*/"proyecto",emp?/*tr*/"empresas":/*tr*/"proyectos");
  /* Las cifras grandes: las de la extensión (cuenta conversaciones, con o sin tarea, igual que el menú); sin ella, las del tablero. */
  const R=(P&&typeof P.totales==="function"&&P.totales())||{personas:T.people,tareas:T.running,empresas:T.companies};
  /* Sin ninguna tarea ni nada en marcha, ni ceros ni pliegues del paquete: qué es esto y qué hacer. Los huecos siguen, para los controles y las secciones de extensión. */
  if(!tasksArr().length&&!R.tareas) return `<div id="dx-ext-top" class="dx-ext"></div><section class="dx-inicio"><h2>Aquí verás lo que Claude hace en tus proyectos</h2><p>Todavía no hay tareas. Pide a Claude en un chat que apunte en el tablero las de tu proyecto y saldrán aquí: lo que está en marcha y lo que te espera.</p><button class="btn pri" data-act="dxprimera" type="button">Pedírselo en un chat</button></section><div class="dx-lista vacia"><div id="dx-ext" class="dx-ext"></div></div>`;
  const flag=(n,cls,txt,to)=>n?(to?`<button class="dx-flag ${cls}" data-act="dxgo" data-id="${to}" type="button"><b>${n}</b> ${txt}</button>`:`<span class="dx-flag ${cls}"><b>${n}</b> ${txt}</span>`):"";
  /* Lo que se configura, arriba; lo que solo se consulta, en una línea de resumen y una lista plegada (cada bloque recuerda si se abrió). */
  let html=`<div id="dx-ext-top" class="dx-ext"></div><section class="dx-sum" aria-label="Resumen en directo"><div class="dx-big"><span><b>${R.personas}</b> ${pl(R.personas,"persona","personas")}</span><span><b>${R.tareas}</b> ${pl(R.tareas,"tarea en marcha","tareas en marcha")}</span><span><b>${R.empresas}</b> ${grupos(R.empresas)}</span></div>`
    +`<div class="dx-flags">${flag(T.ask,"q",pl(T.ask,"te pregunta","te preguntan"),"dx-attn")}${flag(T.failed,"bad",pl(T.failed,"fallida","fallidas"),aFallidas)}${flag(T.waiting,"wait",pl(T.waiting,"espera a otro","esperan a otro"),aEspera)}${flag(T.sinProceso,"stale","sin proceso","dx-sec-runs")}${flag(T.stale,"stale","sin señal en 24 h")}${flag(T.ready,"ok",pl(T.ready,"lista para arrancar","listas para arrancar"))}</div>`
    +`<div class="dx-all"><button class="btn sm" data-act="dxall" data-id="abrir" type="button">Desplegar todo</button><button class="btn sm" data-act="dxall" data-id="cerrar" type="button"${dxAbre.size?"":" disabled"}>Plegar todo</button></div></section>`;
  html+=`<div class="dx-lista"><div id="dx-ext" class="dx-ext"></div>`;
  m.companies.forEach((c,i)=>{
    const s=scope(c.id), sc=D.scopes[c.id];
    const tag=isFocus(c.id)?`<span class="tag">foco</span>`:""; /* «en pausa» no: aquí importa quién trabaja, no la prioridad */
    const n=c.seats.length;
    const k="co:"+c.id;
    html+=`<details class="dx-co" id="dxco-${i}" data-dxfold="${esc(k)}"${dxOpen(k)} style="--sc:${col(s.color)}" aria-label="${esc(s.name)}"><summary class="dx-coh"><span class="dx-chev" aria-hidden="true"></span><span class="dot" style="background:${col(s.color)}"></span><h3>${esc(s.name)}</h3>${tag}<span class="sub">${n} ${pl(n,"persona","personas")} · ${c.ready} ${pl(c.ready,"lista","listas")} para arrancar${c.att?/*tr*/` · ${c.att} ${pl(c.att,"espera","esperan")} algo`:""}</span><span class="spacer"></span><span class="avs">${c.seats.map((x,j)=>`<span class="dx-mav${n>3&&j>1?" resto":""}">${dirAv(x,s.color)}${x.tasks.length>1?`<i>${x.tasks.length}</i>`:""}</span>`).join("")+(n>3?`<span class="av larga mas" title="${esc(c.seats.slice(2).map(x=>x.name).join(", "))}">+${n-2}</span>`:"")}</span></summary>`
      +(c.epics.length||sc?`<div class="dx-epics">${c.epics.length?`<span>Epics abiertas</span>${c.epics.map(t=>`<button class="chip" data-open="${esc(t.id)}" type="button"><span class="id">${esc(t.id)}</span> ${esc(String(t.title||"").replace(/^Epic\s*·\s*/,""))}</button>`).join("")}`:""}${sc?`<button class="btn sm" data-act="goscope" data-id="${esc(c.id)}" type="button">Abrir el proyecto</button>`:""}</div>`:"")
      +`<div class="dx-seats">${c.seats.map(x=>dirSeat(x,s.color)).join("")}</div></details>`;
  });
  if(att.length) html+=`<details class="dx-attn" id="dx-attn" data-dxfold="attn"${dxOpen("attn")} aria-label="Esperan algo"><summary><span class="dx-chev" aria-hidden="true"></span><h3>Esperan algo</h3><span class="sub">${att.length} ${pl(att.length,"tarea","tareas")}</span></summary>${att.map(dirAtt).join("")}</details>`;
  html+=gpuCard();
  if(m.idle.length) html+=`<details class="dx-f" data-dxfold="idle"${dxOpen("idle")} aria-label="Sin nadie ahora"><summary><span class="dx-chev" aria-hidden="true"></span><h3>Sin nadie ahora</h3><span class="sub">${m.idle.length} ${grupos(m.idle.length)}</span></summary><div class="dx-idle">${m.idle.map(c=>{const s=scope(c.id);return `<button class="chip" ${D.scopes[c.id]?`data-act="goscope" data-id="${esc(c.id)}"`:""} type="button"><span class="dot" style="background:${col(s.color)}"></span>${esc(s.name)}${c.ready?` · ${c.ready} ${pl(c.ready,"lista","listas")}`:""}${c.att?` · ${c.att} ${pl(c.att,"espera","esperan")}`:""}${c.sin.length?` · ${c.sin.length} sin proceso`:""}</button>`;}).join("")}</div></details>`;
  html+=`</div>`;
  if(!m.companies.length&&!R.tareas) html+=T.ready||!(P&&P.listas&&P.listas())?`<div class="empty">Nadie está trabajando ahora mismo. Hay ${T.ready} ${pl(T.ready,"tarea lista","tareas listas")} para arrancar.</div>`:`<div class="empty">Nadie está trabajando ahora mismo.${P.porque()?" "+esc(P.porque()):""}</div>`; /* con 0 del servidor, por qué: arriba va plegado */
  return html;
}

/* ---------- Por empresa ---------- */
function meter(label,v,max,color){v=num(v);max=num(max);const pc=max?Math.round(Math.min(v,max)/max*100):0;return `<div class="meter" style="--sc:${col(color)}"><span>${label}</span><span class="bar"><i style="width:${pc}%"></i></span><span class="v">${v}/${max}</span></div>`;}
function scopeBody(s){
  const ts=tasksArr().filter(t=>t.scope===s.id);
  const gs=goalsOf(s.id).filter(g=>g.type!=="milestone");
  const sortT=(a,b)=>isClosed(a)-isClosed(b)||byDue(a,b);
  let html="";
  const seen=new Set();
  gs.forEach(g=>{
    const its=ts.filter(t=>t.goal===g.id&&!t.later).sort(sortT); const itsN=its.filter(t=>rawSt(t)!=="cancelled").length; its.forEach(t=>seen.add(t.id));
    const dn=its.filter(t=>isDone(t)).length; /* el total no cuenta las canceladas */
    html+=`<div class="gsub"><span>${esc(g.title)}</span><span class="n">${dn}/${itsN}</span>${g.due?`<span class="n">· ${fmtShort(g.due)}</span>`:""}${g.note?`<span class="note">· ${esc(g.note)}</span>`:""}</div>`;
    html+=its.length?its.map(t=>rowHtml(t,{noScope:!s.areas,noGoal:true})).join(""):`<div class="empty">Sin tareas todavía.</div>`;
  });
  const rest=ts.filter(t=>!seen.has(t.id)&&!t.later).sort(sortT);
  if(rest.length){html+=`<div class="gsub"><span>Sin objetivo</span><span class="n">${rest.length}</span></div>`+rest.map(t=>rowHtml(t,{noScope:!s.areas})).join("");}
  const later=ts.filter(t=>t.later&&!isClosed(t)).sort(byDue);
  if(later.length){html+=`<div class="gsub"><span>${esc(laterLabel())}</span><span class="n">${later.length}</span></div>`+later.map(t=>rowHtml(t,{noScope:!s.areas})).join("");}
  if(!ts.length) html+=`<div class="empty">Sin tareas.</div>`;
  return html;
}
function scopeHead(s,inPage){
  const ts=tasksArr().filter(t=>t.scope===s.id&&!t.later&&rawSt(t)!=="cancelled");
  const dn=ts.filter(t=>isDone(t)).length;
  const kg=goalsOf(s.id).find(g=>g.kpi);
  const pill=isFocus(s.id)?`<span class="pill focus">Foco</span>`:isPaused(s)?`<span class="pill paused">${esc(pausedLabel())}</span>`:s.type==="personal"?`<span class="pill personal">Personal</span>`:"";
  const dates=s.from&&s.to?` · ${fmtShort(s.from)} → ${fmtShort(s.to)}`:"";
  return `<div class="shead"><div style="min-width:0;flex:1 1 260px"><h2><span class="dot" style="background:${col(s.color)}"></span>${esc(s.name)} ${inPage?"":pill}</h2><div class="obj">${inPage?"Tareas por objetivo":esc(s.objective||"")+dates}</div>${inPage?"":`<button class="btn sm" style="margin-top:8px" data-act="goscope" data-id="${esc(s.id)}" type="button">Abrir ficha: tareas, cronograma y equipo</button>`}</div>
    <div class="meters">${kg?meter(esc(kg.kpi.unit||"KPI"),kg.kpi.value||0,kg.kpi.target,s.color):""}${meter("Tareas",dn,ts.length,s.color)}</div></div>`;
}
function viewEmpresas(){
  if(!got.scopes) return `<div class="loading">Cargando…</div>`;
  const ss=scopesArr(); if(!ss.length) return `<div class="empty box">Todavía no hay empresas. Pídele a Claude en el chat que cree la primera.</div>`;
  return `<div class="scopes">`+ss.map(s=>{
    const st=`--sc:${col(s.color)}`;
    if(isPaused(s)){const n=tasksArr().filter(t=>t.scope===s.id&&!isClosed(t)).length;const key="sc-"+s.id;
      return `<details class="scard fold" id="sc-${esc(s.id)}" data-fold="${esc(key)}" ${openFolds.has(key)?"open":""} style="${st}"><summary aria-label="${esc(s.name)}: ${n} tareas abiertas">${scopeHead(s).replace('<div class="shead">','<div class="shead"><span class="chev" style="margin-top:2px">›</span>')}</summary>${scopeBody(s)}</details>`;}
    return `<section class="scard ${isFocus(s.id)?"isfocus":""}" id="sc-${esc(s.id)}" style="${st}">${scopeHead(s)}${scopeBody(s)}</section>`;
  }).join("")+`</div>`;
}

/* ---------- Por responsable ---------- */
function inbox(r){
  const T=today(), wk=iso(addD(pd(T),7)), s=scope(r.scope);
  const ts=tasksArr().filter(t=>t.owner===r.id);
  const qs=tasksArr().filter(t=>qOpen(t)&&!isClosed(t)&&t.question.to===r.id).sort(byPri);
  const open=ts.filter(t=>!isClosed(t)&&!t.later);
  const week=open.filter(t=>!t.start||t.start<=wk).sort((a,b)=>SRANK[stOf(a)]-SRANK[stOf(b)]||byDue(a,b));
  const nf=open.filter(t=>stOf(t)==="frontier").length;
  const later=open.filter(t=>t.start&&t.start>wk);
  const done=ts.filter(t=>isDone(t)).length;
  const parked=ts.filter(t=>t.later&&!isClosed(t)).length;
  return `<div class="inbox"><div class="ihead"><span class="dot" style="background:${col(s.color)}"></span><div style="min-width:0;flex:1"><h3>${esc(SBAreas.nombre(r.name))} de ${esc(s.name)}</h3><div class="sub">Listas para arrancar (frontier): ${nf} · esta semana: ${week.length} · más adelante: ${later.length} · hechas: ${done}</div></div><button class="btn sm" data-role="${esc(r.id)}" type="button">Contexto del rol</button></div>
    ${qs.length?`<div class="grp" style="color:var(--s-q)">Preguntas para resolver<span class="n">${qs.length}</span><span class="hint">· si no puedes, súbela al usuario</span></div>`+qs.map(t=>rowHtml(t)).join(""):""}
    ${week.length?week.map(t=>rowHtml(t,{noScope:true})).join(""):`<div class="empty">Sin tareas esta semana. Delega desde el chat: «dile a ${esc(SBAreas.nombre(r.name))} de ${esc(s.name)} que…»</div>`}
    ${later.length||parked?`<div class="foot">${later.length?`<span>Más adelante: ${later.sort(byDue).map(t=>esc(t.id)).join(", ")}</span>`:""}${parked?`<span>${esc(laterLabel())}: ${parked}</span>`:""}</div>`:""}
  </div>`;
}
function viewRoles(){
  if(!got.roles) return `<div class="loading">Cargando…</div>`;
  const rs=rolesArr(); if(!rs.length) return `<div class="empty box">Aún no hay roles. Se crean con bandeja tablero.</div>`;
  const act=rs.filter(r=>!isPaused(D.scopes[r.scope])), pz=rs.filter(r=>isPaused(D.scopes[r.scope]));
  let html=`<div class="inboxes">`+act.map(inbox).join("");
  if(pz.length) html+=`<div class="secth">${esc(pausedLabel())}</div>`+pz.map(inbox).join("");
  return html+`</div>`;
}

/* ---------- Cronograma ---------- */
/* El logo de la barra lateral: el de la extensión (BandejaExt: `logo`) o la «B» genérica. */
function logoHtml(){const u=(SBN.logo&&SBN.logo())||"/static/icon.svg";return `<img src="${esc(u)}" alt="" width="32" height="28">`;}
function viewCrono(only){
  if(!got.tasks) return `<div class="loading">Cargando…</div>`;
  const DW=TL_DW, T=today();
  const list=tasksArr().filter(t=>okD(t.due)&&(!only||t.scope===only)).map(t=>okD(t.start)?t:Object.assign({},t,{start:null}));
  if(!list.length) return `<div class="empty box">Sin tareas con fecha.</div>`;
  let start=pd(list.reduce((m,t)=>(t.start||t.due)<m?(t.start||t.due):m,T));
  const lim=addD(pd(T),-7); if(start<lim) start=lim;
  while(start.getDay()!==1) start=addD(start,-1);
  const ms=Object.values(D.goals).filter(g=>g.type==="milestone"&&okD(g.due)&&(!only||g.scope===only));
  const maxD=list.concat(ms).reduce((m,t)=>t.due>m?t.due:m,iso(addD(pd(T),14)));
  let end=addD(pd(maxD),4); while(end.getDay()!==0) end=addD(end,1);
  const s0=iso(start), nDays=diff(s0,iso(end))+1, W=nDays*DW, x=d=>diff(s0,d)*DW;
  let days="";
  for(let k=0;k<nDays;k++){const d=addD(start,k),di=iso(d),wd=d.getDay();
    days+=`<div class="tl-day ${wd===1?"mon":""} ${wd===0||wd===6?"we":""} ${di===T?"today":""}">${wd===1||k===0?`<b>${d.toLocaleDateString("es-ES",{month:"short"}).replace(".","")}</b>`:"<b>&nbsp;</b>"}${d.getDate()}</div>`;}
  const msH=ms.filter(m=>m.due>=s0).map(m=>{const r=D.tasks[m.ref];const dn=r&&isDone(r);return `<div class="ms ${dn?"done":""}" style="left:${x(m.due)+DW/2}px"><i></i><div>${esc(m.title)}<small>${fmtShort(m.due)}</small></div></div>`;}).join("");
  const msL=ms.filter(m=>m.due>=s0).map(m=>`<div class="tl-ms" style="left:${220+x(m.due)+DW/2}px"></div>`).join("");
  let rows="";
  scopesArr().forEach(s=>{
    if(only&&s.id!==only) return;
    const its=list.filter(t=>t.scope===s.id).sort((a,b)=>(a.start||a.due).localeCompare(b.start||b.due)||idcmp(a,b));
    if(!its.length) return;
    const pz=isPaused(s);
    rows+=`<div class="tl-row proj ${pz?"paused":""}"><div class="tl-lab"><span class="dot" style="background:${col(s.color)}"></span><span>${esc(s.name)}${pz?" · en pausa":isFocus(s.id)?/*tr*/" · foco":""}</span></div><div class="tl-track" style="width:${W}px;height:34px"></div></div>`;
    its.forEach(t=>{
      /* Fuera de fecha: la barra se alarga hasta hoy y el tramo vencido sale rayado en rojo. */
      const late=lateOf(t), end=late?T:t.due;
      let a=t.start||t.due; if(a>end) a=end; if(a<s0) a=s0; if(end<s0) return;
      const left=x(a), width=Math.max(DW-4,(diff(a,end)+1)*DW-4);
      const lateW=late?Math.min(width,diff(t.due,T)*DW):0;
      const lab=(!isMine(t)?ownerName(t.owner,true)+" · ":"")+t.id;
      const out=(width<80?esc(lab):"")+(late?`${width<80?" · ":""}<b class="ovd">fuera de fecha · vencía ${esc(fmtShort(t.due))}</b>`:"");
      const dragAttr=canWrite?` data-drag="${esc(t.id)}" data-a="${esc(a)}" data-s="${esc(t.start||"")}" data-e="${esc(end)}"`:"";
      rows+=`<div class="tl-row ${pz||t.later?"paused":""}"><div class="tl-lab" title="${esc(t.title)}">${statusIcon(stOf(t))}<span>${esc(t.title)}</span></div><div class="tl-track" style="width:${W}px;height:34px"><div class="tl-bar ${esc(stOf(t))} ${late?"late":""}" data-open="${esc(t.id)}"${dragAttr} style="left:${left+2}px;width:${width}px;background:${colorOf(t)}" title="${esc(t.id+" · "+t.title+(late?" · fuera de fecha":"")+(canWrite?" · arrastra para cambiar de día":""))}">${lateW?`<span class="tl-late" style="width:${lateW}px"></span>`:""}${canWrite?`<i class="tl-h l"></i><i class="tl-h r"></i>`:""}${width>=80?`<span style="position:relative">${esc(lab)}</span>`:""}</div>${out?`<span class="tl-out" style="left:${left+width+8}px">${out}</span>`:""}</div></div>`;
    });
  });
  const tl=(T>=s0&&T<=iso(end))?`<div class="tl-today" style="left:${220+x(T)+DW/2-1}px"></div>`:"";
  const leyenda=["running","frontier","pending","blocked-question","failed"].map(k=>`<span>${statusIcon(k)} ${ST[k]}${k==="pending"?/*tr*/" (rayado)":""}</span>`).join("");
  return `<div class="legend">${leyenda}<span><span class="dot" style="background:var(--accent);border-radius:0;transform:rotate(45deg)"></span> Hito</span><span><span style="width:2px;height:12px;background:var(--accent);display:inline-block"></span> Hoy</span><span><span class="dot" style="background:repeating-linear-gradient(135deg,var(--urgent) 0 3px,transparent 3px 6px);box-shadow:inset 0 0 0 1px var(--urgent)"></span> fuera de fecha (se alarga hasta hoy)</span>${canWrite?`<span>Arrastra una barra para cambiarla de día (en el móvil, mantén pulsado) · tira de un borde para cambiar inicio o fin</span>`:""}</div>
  <div class="tl" style="width:${220+W}px"><div class="tl-head"><div class="tl-lab">Tarea</div><div class="tl-days">${days}</div></div>
  <div class="tl-row ms-row"><div class="tl-lab" style="font-weight:600">Hitos</div><div class="tl-track" style="width:${W}px">${msH}</div></div>${rows}${tl}${msL}</div>`;
}

/* ---------- Página de una empresa: tareas, cronograma y equipo ---------- */
function empHeader(){
  const s=D.scopes[curScope]; if(!s) return "";
  const pill=isFocus(s.id)?`<span class="pill focus">Foco</span>`:isPaused(s)?`<span class="pill paused">${esc(pausedLabel())}</span>`:s.type==="personal"?`<span class="pill personal">Personal</span>`:"";
  const tabs=[[/*id*/"tareas","Tareas"],["crono","Cronograma"],["equipo","Equipo"]].map(([k,n])=>`<button class="chip ${empTab===k?"on":""}" data-act="emptab" data-id="${k}" type="button">${n}</button>`).join("");
  return `<div class="ehead" style="--sc:${col(s.color)}">
    <div class="eline">${pill}</div>
    <div class="obj">${esc(s.objective||"")}${s.from&&s.to?" · "+fmtShort(s.from)+" → "+fmtShort(s.to):""}</div>
    <div class="etabs">${tabs}</div>
  </div>`;
}
function viewEmpresa(){
  const s=D.scopes[curScope];
  if(!got.scopes||!got.tasks) return `<div class="loading">Cargando…</div>`;
  if(!s) return `<div class="empty box">Esa empresa ya no existe.</div>`;
  if(empTab==="crono") return viewCrono(s.id);
  if(empTab==="equipo"){
    const rs=rolesArr().filter(r=>r.scope===s.id);
    const tc=teamCost(s.id);
    return rs.length?`<div class="inboxes">${rs.map(inbox).join("")}${tc}</div>`:`<div class="empty box">Sin roles en el tablero. Se crean con bandeja tablero.</div>`+(tc?`<div class="inboxes">${tc}</div>`:"");
  }
  return `<div class="scopes"><section class="scard ${isFocus(s.id)?"isfocus":""}" style="--sc:${col(s.color)}">${scopeHead(s,true)}${scopeBody(s)}</section></div>`;
}

/* ---------- Todas ---------- */
function filtersHtml(){
  const sc=[["all","Todos"]].concat(scopesArr().map(s=>[s.id,s.name])).map(([k,n])=>`<button class="chip ${fScope===k?"on":""}" data-act="fscope" data-id="${esc(k)}" type="button">${k!=="all"?`<span class="dot" style="background:${col(scope(k).color)}"></span>`:""}${esc(n)}</button>`).join("");
  const ow=[["all","Cualquiera"],["yo","Mías"]].concat(rolesArr().map(r=>[r.id,ownerName(r.id)])).map(([k,n])=>`<button class="chip ${fOwner===k?"on":""}" data-act="fowner" data-id="${esc(k)}" type="button">${esc(n)}</button>`).join("");
  return `<div class="filters" aria-label="Filtros"><input id="q" data-borrador type="search" placeholder="Buscar" value="${esc(q)}" aria-label="Buscar tareas"><span class="fl">Responsable</span>${ow}<span class="sep"></span><span class="fl">Empresa</span>${sc}</div>`;
}
/* Cuántas abiertas hay por área (con los demás filtros puestos) y los chips para quedarse con una. */
function areasHtml(list){
  const n=Object.create(null);
  list.forEach(t=>{const a=SBAreas.areaDe(t);if(a&&!isClosed(t))n[a]=(n[a]||0)+1;});
  const hay=SBAreas.LISTA.filter(a=>n[a[0]]||a[0]===fArea).sort((a,b)=>(n[b[0]]||0)-(n[a[0]]||0));
  if(!hay.length) return "";
  const max=Math.max(1,...hay.map(a=>n[a[0]]||0));
  const boton=(id,cls,html)=>`<button class="${cls} ${fArea===id?"on":""}" data-act="farea" data-id="${id}" aria-pressed="${fArea===id}" type="button">${html}</button>`;
  return `<div class="ar-res" role="group" aria-label="Abiertas por área">${hay.map(a=>boton(a[0],"ar-fila",`<span>${a[1]}</span><span class="ar-barra"><i style="width:${Math.round(100*(n[a[0]]||0)/max)}%"></i></span><b>${n[a[0]]||0}</b>`)).join("")}</div>
    <div class="filters ar-chips" role="group" aria-label="Área">${boton("all","chip","Todas")}${hay.map(a=>boton(a[0],"chip",a[1])).join("")}</div>`;
}
function viewTodas(){
  if(!got.tasks) return `<div class="loading">Cargando…</div>`;
  const qq=q.trim().toLowerCase();
  const list=tasksArr().filter(t=>(fScope==="all"||t.scope===fScope)&&(fOwner==="all"||(fOwner==="yo"?isMine(t):t.owner===fOwner))&&(!qq||(t.id+" "+t.title+" "+(t.desc||"")).toLowerCase().includes(qq))).sort(byDue);
  const vis=list.filter(t=>fArea==="all"||SBAreas.areaDe(t)===fArea);
  const out=SORDER.map(s=>group(`<span style="display:inline-grid">${statusIcon(s)}</span> ${ST[s]}`,vis.filter(t=>stOf(t)===s),esc(STD[s]),{area:true})).join("");
  return areasHtml(list)+(out||`<div class="empty box">No hay tareas con estos filtros.</div>`);
}

/* ---------- Detalle de tarea ---------- */
function fullPrompt(t){
  if(t.noctx||!t.prompt) return t.prompt||"";
  const s=scope(t.scope), r=D.roles[t.owner];
  let out="";
  if(s.context) out+=`# Contexto de la empresa: ${s.name}\n${s.context}\n\n`;
  if(r) out+=`# Tu rol: ${r.name} de ${s.name}\n${r.context||""}\n\n`;
  out+=issueBlock(t);
  return out+(out?"---\n\n":"")+t.prompt;
}
function issueBlock(t){
  const k=KIND[t.kind]; let o=`# Issue ${t.id}${k?/*tr*/" · tipo "+k.n:""}\n`;
  if(k) o+=k.rule+"\n";
  const bb=(t.blockedBy||[]).filter(id=>D.tasks[id]);
  if(bb.length) o+=`Bloqueada por: ${bb.map(id=>id+" ("+stOf(D.tasks[id])+")").join(", ")}. No arranques hasta que estén en done.\n`;
  const kids=tasksArr().filter(x=>x.epic===t.id).sort(idcmp);
  if(t.epic&&D.tasks[t.epic]) o+=`Epic: ${t.epic} (${D.tasks[t.epic].title}).\n`;
  if(kids.length) o+=`Issues hijas ya creadas: ${kids.map(x=>x.id).join(", ")}.\n`;
  if(t.oracle) o+=`Oráculo (cómo se verifica que está hecha): ${t.oracle}\n`;
  const cos=cosOf(t.scope);
  o+=`\nEstados del tablero: pending (bloqueada por otras), frontier (lista para arrancar), running (en marcha), blocked-question (esperando una respuesta), done (cerrada y verificada), failed (falló: necesita intervención, no reintento) y cancelled (la canceló el usuario: no la trabajes ni cuenta como hecha; no desbloquea a las que la esperan).
- Al empezar, pasa esta issue a running con startedAt (hora ISO) y lane {by: tu rol, where: worktree, rama o sesión, note: en qué estás, beatAt: hora ISO}. Al avanzar, actualiza lane.note y lane.beatAt: es lo que el usuario ve en «En directo». Cuando esté terminada y verificada contra el oráculo, pásala a done.
- Al cerrarla (o soltarla), escribe el entregable y el coste: deliverable {verdict, done, notDone, check {oracle, result, how, evidence}, followUps} y cost {total: {input, output, cacheRead, cacheWrite}, byModel, wallSeconds} con los tokens y el tiempo que gastaste. Sin evidencia no hay done. Lo que quede pendiente, como mucho 3 tareas nuevas con from: "${t.id}".
- Si vas a usar la GPU (entrenar, inferencia local, benchmarks), pide turno en la colección gpu, documento main, antes de lanzar nada y suéltalo al acabar. Si está ocupada, ponte en la cola y adelanta trabajo sin GPU.
- Si falla, pásala a failed con el motivo en la descripción y para: no reintentes en bucle.
- Si necesitas una respuesta humana, pásala a blocked-question con el campo question {id: "${nextQ()}", text, to}. ${cos?`Va primero al ${cos.name} (to: "${cos.id}"), que la resuelve si puede; solo sube al usuario (to: "yo") si es estrategia, legal o irreversible.`:`Va al usuario (to: "yo").`}
- Para cambiar el estado, usa bandeja tablero (el store local de Scroll Builder), documento tasks/${t.id}, siempre con --if-version.\n\n`;
  return o;
}
function prop(k,v){return v?`<span class="k">${k}</span><div>${v}</div>`:"";}
/* Un valor con su desplegable nativo encima, invisible: se lee como texto y se toca como un botón (`.tk-sel`). */
const CHEV='<svg class="tk-chev" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 4.5l3 3 3-3" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
function selTk(campo,etiqueta,valor,opciones,icono){
  const v=valor==null?"":String(valor), act=opciones.find(o=>String(o[0])===v);
  return `<span class="tk-sel">${icono||""}<span class="tk-v">${esc(act?act[1]:etiqueta)}</span>${CHEV}<select data-sel="${campo}" aria-label="${esc(etiqueta)}">${act?"":`<option value="" selected disabled>${esc(etiqueta)}</option>`}${opciones.map(o=>`<option value="${esc(o[0])}"${String(o[0])===v?" selected":""}>${esc(o[1])}</option>`).join("")}</select></span>`;
}
/* El área se cambia en cualquier tarea (no toca el estado de su agente). Si `area` es una zona, no se ofrece. */
function areaProp(t){
  if(SBAreas.esZona(t)) return "";
  const cur=SBAreas.areaDe(t);
  if(rawSt(t)==="cancelled") return prop("Área",cur?`<span class="tag">${SBAreas.nombreArea(cur)}</span>`:"");
  return prop("Área",selTk("area","Área",cur||null,SBAreas.LISTA));
}
/* Dar una tarea a Claude o quedársela. El núcleo comprueba lo mismo (automaticas.cambiar_de_manos). */
/* Parada por la persona o en marcha sin nadie: lo sabe el núcleo (automaticas.salidas). */
const SALIDA=Object.create(null);
const salidaDe=t=>(conClaude()&&!isMine(t)&&!isClosed(t)&&SALIDA[t.id])||{};
async function mirarSalida(t){
  if(!conClaude()||isMine(t)||isClosed(t)) return;
  try{const d=await SBN.api(`/api/tareas/${encodeURIComponent(t.id)}/quien`);const a=SALIDA[t.id]||{};SALIDA[t.id]=d;if(openTask===t.id&&JSON.stringify(a)!==JSON.stringify(d)) renderSheet();}
  catch(e){ /* sin conexión: la ficha se queda como estaba */ }
}
const botonQuien=(v,texto,cls)=>`<button class="btn${cls||""}" data-act="tquien" data-v="${v}" type="button">${texto}</button>`;
const botonPausa=(v,texto,cls)=>`<button class="btn${cls||""}" data-act="tpausa" data-v="${v}" type="button">${texto}</button>`;
function quienBtn(t){
  const s=D.scopes[t.scope];
  const sal=salidaDe(t);
  if(sal.reanudable) return botonPausa("0","Reanudar"," pri")+botonQuien("yo","La hago yo");
  if(sal.pausable) return botonPausa("1","Pausar");
  if(sal.pausa||sal.suelta) return botonQuien("claude","Que siga Claude"," pri")+botonQuien("yo","La hago yo");
  /* un proyecto de la config puede no tener ficha en `scopes` (id que el tablero no admite, ficha que no se pudo poner) */
  if(!conClaude()||(s?s.type==="personal":!SBN.esProyecto(t.scope))||t.kind==="recordatorio"||isClosed(t)||rawSt(t)==="running"||(t.question&&t.question.text&&!t.question.answer)) return "";
  return botonQuien(isMine(t)?"claude":"yo",isMine(t)?"Que la haga Claude":"La hago yo");
}
async function cambiarQuien(id,claude){
  await (colaEd[id]||Promise.resolve()); /* lo que se estaba guardando, antes */
  try{const d=await SBN.api(`/api/tareas/${encodeURIComponent(id)}/quien`,{metodo:"POST",cuerpo:{if_version:VER[id],claude:claude}});delete SALIDA[id];VER[id]=d.version;SRV[id]=d.data;D.tasks[id]=Object.assign({},d.data,{id:d.id});toast(claude?"Se la has dado a Claude":"La haces tú");}
  catch(e){toast(e&&e.status===0?"Sin conexión: no se ha guardado":"No se ha guardado: "+((e&&e.message)||"error"),4000);try{await cargar(["tasks/"+id]);}catch(x){}}
  scheduleRender();
}
/* El modelo de una tarea de Claude: el de Ajustes o uno fijado para ella */
const NOMBRE_MODELO={haiku:"Haiku",sonnet:"Sonnet",opus:"Opus",fable:"Fable"};
function modeloProp(t){
  const m=salidaDe(t).modelo; if(!m) return "";
  const nota=m.elegido==="opus"||m.elegido==="fable"?"Siempre este para esta tarea. Gasta bastante más de tu suscripción.":m.elegido?"Siempre este para esta tarea.":"Según Ajustes: "+NOMBRE_MODELO[m.serie]+"."+(m.serie==="opus"||m.serie==="fable"?" Gasta bastante más de tu suscripción.":"");
  return prop("Modelo",`${selTk("modelo","Modelo",m.elegido||"",[["","Automático"],...["haiku","sonnet","opus","fable"].map(k=>[k,NOMBRE_MODELO[k]])])}<div class="kdesc">${esc(nota)}</div>`);
}
async function fijarModelo(id,modelo){
  try{SALIDA[id]=await SBN.api(`/api/tareas/${encodeURIComponent(id)}/modelo`,{metodo:"PUT",cuerpo:{modelo:modelo}});}
  catch(e){toast(e&&e.status===0?"Sin conexión: no se ha guardado":"No se ha guardado: "+((e&&e.message)||"error"),4000);}
  if(openTask===id) renderSheet();
}
async function pausarTarea(id,pausar){
  try{const d=await SBN.api(`/api/tareas/${encodeURIComponent(id)}/pausa`,{metodo:"POST",cuerpo:{pausar:pausar}});delete SALIDA[id];VER[id]=d.version;SRV[id]=d.data;D.tasks[id]=Object.assign({},d.data,{id:d.id});toast(pausar?"En pausa":d.reanudada?"Reanudada":"Pausa quitada");}
  catch(e){toast(e&&e.status===0?"Sin conexión: no se ha guardado":"No se ha guardado: "+((e&&e.message)||"error"),4000);try{await cargar(["tasks/"+id]);}catch(x){}}
  scheduleRender();
}
/* ---------- Editar mis tareas ----------*/
let descEdit=null, descDraft="", sheetStale=false;
const SIEMPRE=["area","priority"]; /* en cualquier tarea, también las de la IA: no tocan el estado que lleva su agente */
const colaEd=Object.create(null), genEd=Object.create(null), pendEd=Object.create(null);
/* Se ve al momento y se manda en cola, una tras otra. Si una falla, las que esperaban se descartan
   y la tarea vuelve a lo que tiene el servidor: nunca queda a la vista un cambio que no se guardó. */
function editTask(id,cambios,seguir){
  const t=D.tasks[id]; if(!canEdit(t)&&!(t&&Object.keys(cambios).every(k=>SIEMPRE.includes(k)))) return Promise.resolve(false);
  Object.assign(t,cambios); scheduleRender();
  const g=genEd[id]||0; pendEd[id]=(pendEd[id]||0)+1;
  const run=()=>{ if((genEd[id]||0)!==g) return Promise.reject({descartada:true});
    return SBN.api(`/api/tareas/${encodeURIComponent(id)}`,{metodo:"PATCH",cuerpo:{if_version:VER[id],cambios:cambios},seguir:seguir}); };
  const p=(colaEd[id]||Promise.resolve()).then(run).finally(()=>{pendEd[id]--;}).then(d=>{VER[id]=d.version;SRV[id]=d.data;if(!pendEd[id])D.tasks[id]=Object.assign({},d.data,{id:d.id}); /* con otras en cola, sigue lo optimista */ scheduleRender();return true;},async e=>{
    if(e&&e.descartada) return false;
    genEd[id]=g+1;
    if(SRV[id]) D.tasks[id]=Object.assign({},SRV[id],{id:id});
    if(e&&e.status===409) toast("La tarea cambió mientras la editabas: repasa y vuelve a intentarlo");
    else if(e&&e.status!==0) toast("No se ha guardado: "+(e.message||"error"));
    else toast("Sin conexión: no se ha guardado");
    if(!(e&&e.status===0)){try{await cargar(["tasks/"+id]);}catch(x){}}
    scheduleRender(); return false;
  });
  colaEd[id]=p.catch(()=>false); return p;
}
function moveTask(t,d){ /* Hoy / Mañana / +1 día / +1 semana; conserva lo que dura */
  const dur=t.start&&t.due?diff(t.start,t.due):0, base=t.start||t.due;
  const ini=d.abs!==undefined?iso(addD(new Date(),d.abs)):iso(addD(base?pd(base):new Date(),d.rel));
  const c={}; if(t.start) c.start=ini; if(t.due||!t.start) c.due=iso(addD(pd(ini),dur)); /* no añade fechas que no tenía */
  return c;
}
const MOVES=[["Hoy",{abs:0}],["Mañana",{abs:1}],["+1 día",{rel:1}],["+1 semana",{rel:7}]];
/* En las tuyas, tres estados en castellano; si tiene otro (lo puso un agente), se ve también. */
const STMIO={frontier:"Por hacer",running:"En marcha",done:"Hecha"};
function toastUndo(msg,fn){const t=document.createElement("div");t.className="toast undo";t.setAttribute("role","status");const sp=document.createElement("span");sp.textContent=msg;const b=document.createElement("button");b.type="button";b.textContent="Deshacer";b.addEventListener("click",()=>{t.remove();fn();});t.append(sp,b);document.body.appendChild(t);setTimeout(()=>t.remove(),5000);}
/* Las fechas de una tarea tuya: se abren desde su pastilla. */
function editFechas(t){
  const mv=MOVES.map(([n],i)=>`<button class="btn sm" type="button" data-act="tmove" data-id="${i}">${n}</button>`).join("")+`<button class="btn sm ${t.later?"on":""}" type="button" data-act="tlater" aria-pressed="${!!t.later}" title="${t.later?"Vuelve a la lista":"Sale de la lista hasta que la actives"}">${t.later?"Volver a activar":"Algún día"}</button>`;
  return `<div class="tk-fechas"><div class="dates ed-dates"><label><span class="dl">Inicio</span><input type="date" data-tf="start" value="${esc(okD(t.start)?t.start:"")}" aria-label="Fecha de inicio"></label><span class="da" aria-hidden="true">→</span><label><span class="dl">Fin</span><input type="date" data-tf="due" value="${esc(okD(t.due)?t.due:"")}" aria-label="Fecha límite"></label></div><div class="seg ed-mv">${mv}</div></div>`;
}
/* ---------- La ficha: lo que hay que entender arriba y lo demás, plegado ---------- */
let tkAbre=new Set(), tkDe=null; /* qué está desplegado en la ficha abierta; otra ficha empieza plegada */
/* Estado, prioridad y fecha en una línea. La prioridad la cambia siempre la persona, también en las tareas de la IA. */
function pastillas(t,ed,stE){
  const st=rawSt(t), cerr=isClosed(t), late=lateOf(t);
  const sts=Object.keys(STMIO).concat(own(STMIO,st)?[]:[st]).map(k=>[k,STMIO[k]||ST[k]]);
  const estado=ed?selTk("status","Estado",st,sts,statusIcon(stE)):`<span class="tk-fijo" title="${esc(STD[stE]||"")}">${statusIcon(stE)}<span>${esc(ST[stE]||stE)}</span></span>`;
  const pri=st==="cancelled"?"":selTk("priority","Prioridad",[1,2,3,4].includes(t.priority)?t.priority:null,[1,2,3,4].map(k=>[k,PRI[k]]),priIcon(t.priority));
  const txt=okD(t.due)?(late?/*tr*/"Venció el "+fmtShort(t.due):cerr?fmtShort(t.due):/*tr*/"Vence el "+fmtShort(t.due)):okD(t.start)?/*tr*/"Empieza el "+fmtShort(t.start):"";
  const ab=tkAbre.has(/*id*/"fechas");
  const fecha=ed?`<button class="tk-sel${late?" tarde":""}" type="button" data-act="tkfechas" aria-expanded="${ab}">${esc(txt||"Poner fecha")}${CHEV}</button>`:txt?`<span class="tk-fijo${late?" tarde":""}">${esc(txt)}</span>`:"";
  return `<div class="tk-pas">${estado}${pri}${fecha}</div>${ed&&ab?editFechas(t):""}`;
}
/* Qué pasa con ella ahora mismo, en una frase. */
function ahoraHtml(t,stE,ob,aviso){
  const ln=t.lane&&typeof t.lane==="object"?t.lane:{}, la=t.lastAction&&typeof t.lastAction==="object"?t.lastAction:{};
  let x=esc(aviso);
  if(!x&&stE==="running"&&(ln.note||la.summary)) x=esc(ln.note||la.summary)+(beatOf(t)?` <span class="tk-gris">${esc(ago(beatOf(t)))}</span>`:"");
  if(!x&&stE==="done"&&okD(t.doneOn)) x=/*tr*/"Hecha el "+esc(fmtShort(t.doneOn));
  if(!x&&!ob.length) x=esc(stE==="frontier"&&conClaude()?"Sin bloqueos":STD[stE]||"");
  if(ob.length) x+=(x?" · ":"")+/*tr*/"Espera a "+ob.map(id=>`<button type="button" class="tk-esp" data-open="${esc(id)}" title="${esc(id)}">${esc(D.tasks[id].title)}</button>`).join(", ");
  if(taskPaused(t)&&!isClosed(t)) x+=`<div class="tk-gris">${esc(t.later?laterLabel():pausedLabel())}</div>`;
  return x;
}
/* La persona o la IA, y desde qué área: el proyecto ya está arriba. */
function quienHace(t){
  if(isMine(t)) return /*tr*/"Tú";
  const n=SBAreas.esZona(t)?"":SBAreas.nombreArea(SBAreas.areaDe(t));
  return conClaude()?"Claude"+(n?" · "+n:""):respDe(t);
}
const fila=(k,v,cls)=>v?`<div class="tk-fila${cls?" "+cls:""}"><span class="k">${k}</span><div class="tk-dato">${v}</div></div>`:"";
function resultadoCorto(t){
  const d=t.deliverable&&typeof t.deliverable==="object"?t.deliverable:null; if(!d) return "";
  const im=t.impacto&&typeof t.impacto==="object"?t.impacto.resumen:"", txt=im||(Array.isArray(d.done)?d.done[0]:"");
  return `<span class="vd ${esc(VERD[d.verdict]?d.verdict:"")}">${esc(VERD[d.verdict]||d.verdict||"Sin veredicto")}</span>${txt?` <span class="tk-dos" title="${esc(txt)}">${esc(txt)}</span>`:""}`;
}
function pliegue(k,titulo,pista,html){
  return html?`<details class="tk-f" data-tk="${k}"${tkAbre.has(k)?" open":""}><summary><b>${titulo}</b><span class="tk-pista">${esc(pista||"")}</span>${CHEV}</summary><div class="tk-c">${html}</div></details>`:"";
}
/* Las tareas con las que se relaciona, por su título: un id suelto no dice nada. */
function relacionadas(t){
  const hay=id=>D.tasks[id]&&id!==t.id, ids=tasksArr().sort(idcmp);
  const g=[["Va después de",(t.blockedBy||[]).filter(hay)],["Esperan a esta",ids.filter(x=>(x.blockedBy||[]).includes(t.id)).map(x=>x.id)],
    ["Forma parte de",[t.epic].filter(hay)],["Sale de",[t.from].filter(hay)],["Sus partes",ids.filter(x=>x.epic===t.id).map(x=>x.id)]].filter(x=>x[1].length);
  return {n:new Set(g.flatMap(x=>x[1])).size,html:g.map(([n,l])=>`<div class="tk-rel"><span class="k">${n}</span>${l.map(id=>{const x=D.tasks[id];return `<button type="button" data-open="${esc(id)}" title="${esc(id+" · "+ST[stOf(x)])}">${statusIcon(stOf(x))}<span>${esc(x.title)}</span></button>`;}).join("")}</div>`).join("")};
}
/* «Ver más» solo si el texto no cabe. */
function medirTexto(host){
  const c=host.querySelector&&host.querySelector(".tk-txt"), b=c&&host.querySelector(".tk-mas"); if(!b) return;
  if(!c.classList.contains("corta")) return;
  if(c.scrollHeight<=c.clientHeight+4){c.classList.remove("corta");b.hidden=true;}
}
function deQueVa(t,ed){
  const res=typeof t.resumen==="string"?t.resumen.trim():"", ab=tkAbre.has(/*id*/"texto");
  if(descEdit===t.id) return `<section class="tk-va"><h3>De qué va</h3>${editDesc(t)}</section>`;
  const txt=t.desc?`<div class="md tk-txt${ab||res?"":" corta"}"${res&&!ab?" hidden":""}>${md(t.desc)}</div>`:"";
  if(!res&&!txt&&!ed) return "";
  return `<section class="tk-va"><h3>De qué va</h3>${res?`<p class="tk-res">${esc(res)}</p>`:""}${txt}<div class="tk-pie">${txt?`<button class="tk-mas" data-act="tktexto" type="button" aria-expanded="${ab}">${ab?"Ver menos":"Ver más"}</button>`:""}${ed&&(ab||!t.desc)?`<button class="tk-mas" data-act="tdesc" type="button">${t.desc?"Editar texto":"Añadir texto"}</button>`:""}</div></section>`;
}
function editDesc(t){
  if(descEdit===t.id) return `<div class="ed-desc"><textarea id="ed-desc" aria-label="Descripción" placeholder="Qué hay que hacer, en Markdown">${esc(descDraft)}</textarea><div class="qa"><button class="btn pri sm" data-act="tdescok" type="button">Guardar texto</button><button class="btn sm" data-act="tdescno" type="button">Cancelar</button></div></div>`;
  return "";
}
const fitTtl=el=>{if(el){el.style.height="auto";el.style.height=el.scrollHeight+"px";}}; /* el título crece con el texto */
let fichaPintada=null;
function renderSheet(){
  const host=$("#sheet-host"); if(!host) return;
  const ae=document.activeElement; /* no se repinta debajo de lo que el usuario está escribiendo */
  if(openTask&&ae&&host.contains(ae)&&(ae.tagName==="TEXTAREA"||ae.tagName==="SELECT"||(ae.tagName==="INPUT"&&ae.type!=="date"))){sheetStale=true;return;}
  sheetStale=false;
  if(openRole){renderRoleSheet(host);return;}
  const t=openTask&&D.tasks[openTask];
  if(!t){host.innerHTML="";return;}
  const s=scope(t.scope), stE=stOf(t), ob=openBlockers(t), a=areaOf(t);
  if(tkDe!==t.id){tkDe=t.id;tkAbre=new Set();}
  const qq=t.question||null;
  let qBlock="", qResp="";
  if(qq&&qq.answer) qResp=`<div class="qbox"><b>${esc(qq.id||"q")} · respondida</b><div style="margin-top:4px">${esc(qq.text)}</div><div style="margin-top:6px"><b>Respuesta:</b> ${esc(qq.answer)}</div></div>`;
  else if(qq&&qq.text) qBlock=/*tr*/`<div class="qbox"><b>${esc(qq.id||"q")} · pregunta ${qq.to==="yo"?"para ti":"para "+esc(ownerName(qq.to,true))}</b><div style="margin-top:4px">${esc(qq.text)}</div></div>`;
  const role=D.roles[t.owner];
  let promptBlock="";
  if(t.prompt&&t.noctx) promptBlock=`<div class="prompt"><div class="prompt-h">Prompt para pegar<span class="spacer"></span><button class="btn pri" data-act="copy" type="button">Copiar prompt</button></div><pre>${esc(t.prompt)}</pre></div>`;
  else if(t.prompt) promptBlock=`<div class="prompt"><div class="prompt-h">${role?`<span class="tag role">${esc(SBAreas.nombre(role.name))}</span>`:""}Super prompt${role?" para "+esc(ownerName(role.id)):""}<span class="spacer"></span><button class="btn pri" data-act="copy" type="button">Copiar prompt</button></div><pre>${esc(t.prompt)}</pre><details class="ctx"><summary>Contexto de ${esc(s.name)}${role?" y del rol":""} (se copia delante del prompt)</summary><pre>${esc(fullPrompt(t).slice(0,fullPrompt(t).length-t.prompt.length))}</pre></details></div>`;
  const g=t.goal&&goalOf(t.goal);
  const ed=canEdit(t);
  const sal=salidaDe(t);
  const salTxt=sal.reanudable?(sal.pausadaPor||"En pausa a medias"):sal.pausa?"En pausa: la paraste tú":sal.suelta?"Nadie la está trabajando ahora":"";
  const noArranca=sal.motivo?"No arranca: "+sal.motivo:sal.espera||""; /* solo en «Estado»: el pie sigue diciendo cómo editarla */
  const sinRevisar=sal.sinRevisar?"Sin revisar. "+sal.sinRevisar:"";
  if(descEdit&&descEdit!==t.id) descEdit=null;
  /* El repintado de la misma ficha no la devuelve arriba: se puede estar contestando abajo. */
  const antes=host.querySelector&&host.querySelector(".sh-body"), alto=antes&&fichaPintada===t.id?antes.scrollTop:0;
  fichaPintada=t.id;
  const rel=relacionadas(t), gt=gitOf(t), kn=t.kind&&KIND[t.kind]?KIND[t.kind].n:"";
  const aviso=salTxt||noArranca||sinRevisar, ct=t.cost&&typeof t.cost==="object"?t.cost:null;
  const det=`<div class="props">
        ${prop("Tipo",kn?`${kindTag(t)}<div class="kdesc">${esc(KIND[t.kind].d)}</div>`:"")}
        ${areaProp(t)}
        ${modeloProp(t)}
        ${prop("Ámbito",esc(s.name)+(a?" · "+esc(a.n):""))}
        ${ed?prop("Etiquetas",`<input data-tf="labels" value="${esc((t.labels||[]).join(", "))}" placeholder="Separadas por comas" aria-label="Etiquetas" style="width:100%">`):prop("Etiquetas",t.labels&&t.labels.length?`<div class="seg">${t.labels.map(x=>`<span class="tag">${esc(x)}</span>`).join("")}</div>`:"")}
        ${prop("Fechas",t.start||t.due?esc((t.start?fmtShort(t.start)+" → ":"")+(t.due?fmtShort(t.due):"")):"")}
        ${prop("Última acción",t.lastAction&&t.lastAction.summary?esc(t.lastAction.summary)+(t.lastAction.at?` <span class="kdesc">${esc(ago(t.lastAction.at))}</span>`:""):"")}
      </div>`;
  host.innerHTML=`<div class="ov" id="ov"><div class="sheet" role="dialog" aria-modal="true" aria-labelledby="sh-title">
    <div class="sh-top"><span class="dot" style="background:${colorOf(t)}"></span>${esc(s.name)} › ${esc(t.id)}<span class="spacer"></span><button class="btn" data-act="close" type="button">Cerrar</button></div>
    <div class="sh-body tk">
      ${ed?`<h2 id="sh-title" class="ed-h"><textarea class="ttl-in" data-tf="title" rows="1" maxlength="200" aria-label="Título">${esc(t.title)}</textarea></h2>`:`<h2 id="sh-title">${esc(t.title)}</h2>`}
      ${pastillas(t,ed,stE)}
      ${espBlock(t)}
      ${qBlock}
      <div class="preg-hueco"></div>
      <div class="tk-caja">
        ${fila("La hace",esc(quienHace(t)))}
        ${fila("Objetivo",`<span class="tk-meta">${g?esc(g.title):""}</span>`,g?/*id*/"tk-obj":/*id*/"tk-obj sin")}
        ${fila("Ahora",ahoraHtml(t,stE,ob,aviso))}
        ${fila("Resultado",resultadoCorto(t))}
      </div>
      ${deQueVa(t,ed)}
      <div class="sh-acts"><button class="btn" data-act="hablar" type="button">Hablar de esta tarea</button>${quienBtn(t)+extAcciones(t,"ficha").map(a=>`<button class="btn${a.peligro?" peligro":""}" data-act="extacc" data-id="${esc(t.id)}" data-i="${a.i}" data-donde="ficha" type="button" title="${esc(a.titulo)}">${esc(a.texto)}</button>`).join("")}</div>
      <div class="ext-ficha"></div>
      <div class="tk-lista">
        ${pliegue("resultado","Lo entregado",t.deliverable&&fmtAt(t.deliverable.at)||"",deliverableSection(t))}
        ${pliegue("respuesta","Tu respuesta",qq&&qq.answer,qResp)}
        ${pliegue("oraculo","Cómo se comprueba","",t.oracle?`<div class="md">${md(t.oracle)}</div>`:"")}
        ${pliegue("relacionadas","Tareas relacionadas",rel.n,rel.html)}
        ${pliegue("codigo","Código",gt&&FASE_AHORA[gt.fase]||"",gitSection(t))}
        ${pliegue("prompt","Instrucciones para la IA","",promptBlock)}
        ${pliegue("coste","Coste",ct&&ct.wallSeconds!=null?fmtDur(ct.wallSeconds):"",costHtml(ct))}
        ${pliegue("detalles","Más detalles",[kn&&(KIND_ES[t.kind]||kn),SBAreas.esZona(t)?"":SBAreas.nombreArea(SBAreas.areaDe(t))].filter(Boolean).join(" · "),det)}
      </div>
      <div class="sh-foot">${stE==="cancelled"?`<span>Cancelada: reábrela para editarla.</span>`:ed?`<span>Es tuya: los cambios se guardan al momento.</span>`:!conClaude()?`<span>Es de un agente: se cambia con bandeja tablero.</span>`:salTxt?`<span>${salTxt.replace(/\.$/,"")}.</span>`:quienBtn(t)?`<span>La tiene Claude. Para editarla, pulsa «La hago yo».</span>`:`<span>La tiene Claude.</span>`}<span class="spacer"></span><span>${t.updatedAt?"Actualizada "+esc(fmtShort(t.updatedAt.slice(0,10))):""}</span></div>
    </div></div></div>`;
  if(ed&&host.querySelector) fitTtl(host.querySelector(".ttl-in"));
  medirTexto(host);
  mirarSalida(t);
  montarPanelesExt(host,t);
  montarPregunta(host,t);
  if(alto){const b=host.querySelector(".sh-body");if(b)b.scrollTop=alto;}
}
/* Una pregunta abierta para ti se contesta aquí mismo, esté o no en el Feed. */
function montarPregunta(host,t){
  const caja=host.querySelector&&host.querySelector(".preg-hueco"); if(!caja) return;
  if(asksMe(t)&&rawSt(t)==="blocked-question") caja.replaceChildren(SBN.preguntaFicha(t.id,VER[t.id],t.question)); else caja.remove();
}
/* Los paneles de extensión de la ficha (`BandejaExt.tarea({panel(t)})`): bajo los botones, en `.ext-ficha`. Cada repintado
   de la ficha los pide otra vez; un fallo de la extensión no rompe la ficha. */
function montarPanelesExt(host,t){
  const caja=host.querySelector&&host.querySelector(".ext-ficha"); if(!caja) return;
  const nodos=SBN.panelesTarea?SBN.panelesTarea(t):[];
  /* Un panel con `data-hueco="objetivo"` va en su fila del resumen, no suelto. */
  const obj=host.querySelector(".tk-obj .tk-dato"), enFila=n=>obj&&n.dataset&&n.dataset.hueco===/*id*/"objetivo";
  nodos.filter(enFila).forEach(n=>obj.append(n));
  const resto=nodos.filter(n=>!enFila(n));
  if(resto.length) caja.replaceChildren(...resto); else caja.remove();
}
function espBlock(t){
  const e=SBN.esperando(t.id); if(!e) return "";
  const d=espDias(e);
  return `<div class="espbox"><span class="pill esp">Esperando tu respuesta</span>${d?`<span class="pill larga">esperando desde hace ${d} días</span>`:""}<span class="esp-t">La conversación terminó con una pregunta para ti. Hasta que contestes, el equipo no la relanza ni la cierra.</span><button class="btn pri sm" data-act="verconv" data-id="${esc(e.session)}" type="button">Ver la conversación</button></div>`;
}
function renderRoleSheet(host){
  const r=D.roles[openRole]; if(!r){host.innerHTML="";openRole=null;return;}
  const s=scope(r.scope);
  const ts=tasksArr().filter(t=>t.owner===r.id).sort((a,b)=>SRANK[stOf(a)]-SRANK[stOf(b)]||byDue(a,b));
  host.innerHTML=`<div class="ov" id="ov"><div class="sheet" role="dialog" aria-modal="true" aria-labelledby="rl-title">
    <div class="sh-top"><span class="dot" style="background:${col(s.color)}"></span>${esc(s.name)} › rol<span class="spacer"></span><button class="btn" data-act="close" type="button">Cerrar</button></div>
    <div class="sh-body">
      <h2 id="rl-title">${esc(SBAreas.nombre(r.name))} de ${esc(s.name)}</h2>
      <p class="note" style="margin:-6px 0 14px">Subagente al que delegas. Su contexto se copia en cada super prompt junto al de ${esc(s.name)}.</p>
      <div class="note" style="margin-bottom:6px">Contexto del rol</div>
      <pre class="ctxedit">${esc(r.context||"")}</pre>
      <h4 style="font-size:var(--letra-2);margin:22px 0 8px">Tareas (${ts.length})</h4>
    </div>
    <div style="border-top:1px solid var(--line);max-height:45%;overflow:auto">${ts.length?ts.map(t=>rowHtml(t,{noScope:true})).join(""):`<div class="empty">Sin tareas.</div>`}</div>
  </div></div>`;
}
/* Una ficha abierta desde otra la sustituye también en el historial: «Cerrar» vuelve a la vista, no a la ficha anterior. */
const hayFicha=()=>!!(openTask||openRole);
function openTaskSheet(id){const r=hayFicha();openRole=null;openTask=id;renderSheet();navPush(r);}
function openRoleSheet(id){const r=hayFicha();openTask=null;openRole=id;renderSheet();navPush(r);}
function closeSheet(){const ae=document.activeElement; if(esFecha(ae)) ae.blur(); /* con «atrás», que la fecha escrita no se pierda */ descEdit=null;sheetStale=false;openTask=null;openRole=null;$("#sheet-host").innerHTML="";}
/* Cerrar con el botón, el fondo o Escape: si la ficha dejó su entrada en el historial, es lo mismo que atrás. */
function cerrarFicha(){navAtras("o",closeSheet);}
function copyText(txt){
  const done=()=>toast("Prompt copiado");
  const fallback=()=>{const ta=document.createElement("textarea");ta.value=txt;ta.style.position="fixed";ta.style.opacity="0";document.body.appendChild(ta);ta.select();let ok=false;try{ok=document.execCommand("copy");}catch(e){}ta.remove();ok?done():toast("No se pudo copiar: selecciona el texto y cópialo");};
  try{navigator.clipboard.writeText(txt).then(done,fallback);}catch(e){fallback();}
}

/* ---------- Eventos ---------- */
/* Barra lateral: reducida a iconos todo el rato; se abre, por encima del contenido, mientras
   el cursor está en ella o el teclado recorre sus botones. En táctil, con el botón «S». */
function wantSide(open,ms){
  if(open===sideWant&&(sideT||open===sideOpen)) return;
  sideWant=open; clearTimeout(sideT);
  sideT=setTimeout(()=>{sideT=0;sideOpen=open;const s=$(".side");if(s){s.classList.toggle("abierta",open);const b=s.querySelector(".ws-logo");if(b)b.setAttribute("aria-expanded",String(open));}},open===sideOpen?0:ms);
}
document.addEventListener("pointerover",e=>{
  if(ptrTouch||(e.pointerType!=="mouse"&&e.pointerType!=="pen")) return; /* tras un toque, Chromium simula un ratón quieto */
  ptrSide=!!(e.target.closest&&e.target.closest(".side"));
  wantSide(ptrSide,ptrSide?120:220); /* un respiro: cruzar el borde de paso no la abre */
});
document.addEventListener("pointerout",e=>{ if(!e.relatedTarget&&e.pointerType==="mouse"){ptrSide=false;wantSide(false,220);} }); /* el cursor sale de la ventana */
document.addEventListener("pointermove",e=>{ if(ptrTouch&&e.pointerType==="mouse"&&(e.movementX||e.movementY)) ptrTouch=false; });
document.addEventListener("keydown",e=>{if(e.key==="Tab")ptrTouch=false;},true);
document.addEventListener("pointerdown",e=>{
  ptrTouch=e.pointerType==="touch";
  if(ptrTouch&&sideOpen&&!(e.target.closest&&e.target.closest(".side"))) wantSide(false,0);
});
document.addEventListener("focusin",e=>{ if(e.target.closest&&e.target.closest(".side")&&e.target.matches(":focus-visible")) wantSide(true,0); });
document.addEventListener("focusout",e=>{ if(!ptrSide&&!ptrTouch&&!(e.relatedTarget&&e.relatedTarget.closest&&e.relatedTarget.closest(".side"))) wantSide(false,0); });
/* `o`: {origen, reemplazar (la entrada del historial), flota (en el panel reducido: solo en el escritorio y si no es un destino de la barra)}. */
function setView(v,o){
  const ae=document.activeElement; if(ae&&ae.blur&&(ae.tagName==="TEXTAREA"||ae===SBN.campoEnUso())) ae.blur(); /* cambiar de vista suelta el cuadro: si no, render() esperaría a que lo soltaras */
  if(SBN.soltarPulsacion) SBN.soltarPulsacion();
  if(ptrTouch&&sideOpen){sideOpen=sideWant=false;}
  v=vistaReal(v); masAbierta=false;
  if(v!=="chat"&&SBN.cerrarHoja) SBN.cerrarHoja(); /* el menú del modelo no se queda abierto detrás */
  const panel=!!(o&&o.flota)&&!esMovil()&&!sitiosVistas().barra.some(b=>b[0]===v), vuelve=!panel&&flota&&flotaDe&&flotaDe.v===v?flotaDe.alto:0;
  if(panel&&!flota){const c=$("#content");flotaDe=Object.assign({alto:c?c.scrollTop:0},o.de||{v:view,clave:claveVista(),s:curScope,e:empTab});ponerFondo();}
  if(!panel){quitarFondo();flotaDe=null;}
  flota=panel; view=v; ssSet("sb-vista",v); SBNAV.uso.abre(v,o&&o.origen); closeSheet(); if(SBN.vistaCambia) SBN.vistaCambia();
  render();
  if(v==="directo"&&SBN.refrescarSecciones) SBN.refrescarSecciones("directo");
  const c=$("#content"); if(c&&v!=="chat") c.scrollTop=vuelve;
  if(panel){const m=$(".main"),a=document.activeElement;if(m&&m.focus&&(!a||a===document.body)) m.focus({preventScroll:true});} /* el teclado sigue dentro del panel */
  navPush(!!(o&&o.reemplazar));
}
/* Abre la pregunta de una tarea donde se contesta: su publicación en el Feed o, sin él, su tarjeta en la Bandeja. */
function irAPregunta(id){
  if(window.SBCARTAS&&window.SBCARTAS.despejar) window.SBCARTAS.despejar();
  SBN.enfocarTarjeta(id); setView("bandeja"); if(view!=="cartas") return;
  const abre=n=>{if(!(window.SBCARTAS&&window.SBCARTAS.ver(id))&&n<10&&view==="cartas") setTimeout(()=>abre(n+1),400);}; setTimeout(()=>abre(0),150);
}
document.addEventListener("click",e=>{
  if(e.target.id==="ov"){cerrarFicha();return;}
  const a=e.target.closest("[data-act]");
  if(a){
    const act=a.dataset.act, id=a.dataset.id;
    if(act==="close"){cerrarFicha();return;}
    if(act==="side"){if(ptrTouch||e.detail===0)wantSide(!sideOpen,0);return;} /* con ratón ya la abre el cursor */
    if(act==="espaciosalir"){ESP.salir();setView("cartas",{origen:"interno"});return;}
    if(act==="mas"){if(masAbierta)cerrarMas();else abrirMas();return;}
    if(act==="masno"){cerrarMas();return;}
    if(act==="barradirecto"){ponerBarra(a.getAttribute("aria-checked")==="true");return;}
    if(act==="fijar"){SBNAV.fijas.cambiar(id,a.getAttribute("aria-pressed")!=="true");render();const b=[...document.querySelectorAll('[data-act="fijar"]')].find(x=>x.dataset.id===id&&(!masAbierta||x.closest("#mas-host")));if(b)b.focus({preventScroll:true});return;}
    if(act==="flotano"){cerrarPanel();return;}
    if(act==="flotaentera"){setView(view,{origen:"mas",reemplazar:true});return;}
    if(act==="goscope"){e.preventDefault();const deMas=!!a.closest(".mas-hoja"),de=flota?flotaDe:{v:view,clave:claveVista(),s:curScope,e:empTab};curScope=id;lsSet("sl2-scope",id);closeSheet();setView("empresa",deMas?{origen:"mas",reemplazar:masAbierta,flota:true,de}:undefined);return;}
    if(act==="emptab"){empTab=id;lsSet("sl2-emptab",id);render();const c=$("#content");if(c)c.scrollTop=0;navPush();return;}
    if(act==="fscope"){fScope=id;render();return;}
    if(act==="fowner"){fOwner=id;render();return;}
    if(act==="farea"){fArea=id;render();return;}
    if(act==="dxgo"){const el=document.getElementById(id);if(el){if(el.tagName==="DETAILS"&&!el.open)el.open=true;el.scrollIntoView({behavior:"smooth",block:"start"});}return;}
    if(act==="dxall"){if(id==="cerrar")dxAbre.clear();else document.querySelectorAll("#content details[data-dxfold]").forEach(d=>dxAbre.add(d.dataset.dxfold));dxSave();render();return;} /* plegar todo también pliega lo de empresas que ahora no salen */
    if(act==="extacc"){e.stopPropagation();const t=D.tasks[id];if(t&&SBN.pulsarAccionTarea) SBN.pulsarAccionTarea(+a.dataset.i,t,a.dataset.donde);return;} /* un botón que puso una extensión */
    if(act==="verconv"){e.stopPropagation();SBN.abrirSesion(id);return;}
    if(act==="copy"&&openTask){copyText(fullPrompt(D.tasks[openTask]));return;}
    if(act==="tdone"){const t=D.tasks[id];if(!t)return;const antes=rawSt(t),nuevo=antes==="done"?"frontier":"done";editTask(id,{status:nuevo}).then(ok=>{if(ok)toastUndo(id+(nuevo==="done"?" hecha":" reabierta"),()=>editTask(id,{status:antes}));});return;}
    if((act==="tkfechas"||act==="tktexto")&&openTask){const k=act==="tkfechas"?/*id*/"fechas":/*id*/"texto";tkAbre.has(k)?tkAbre.delete(k):tkAbre.add(k);renderSheet();const x=$(`#sheet-host [data-act="${act}"]`);if(x)x.focus({preventScroll:true});return;}
    if(act==="tmove"&&openTask){const m=MOVES[+id];if(m)editTask(openTask,moveTask(D.tasks[openTask],m[1]));return;}
    if(act==="tlater"&&openTask){editTask(openTask,{later:!D.tasks[openTask].later});return;}
    if(act==="tdesc"&&openTask){descEdit=openTask;descDraft=D.tasks[openTask].desc||"";renderSheet();const x=$("#ed-desc");if(x)x.focus();return;}
    if(act==="tdescno"){descEdit=null;renderSheet();return;}
    if(act==="tdescok"&&openTask){const v=descDraft;descEdit=null;editTask(openTask,{desc:v});return;}
    if(act==="tquien"&&openTask){cambiarQuien(openTask,a.dataset.v==="claude");return;}
    if(act==="dxprimera"){window.BandejaExt.borrador(/*tr*/"Apunta en el tablero las tareas de mi proyecto.");return;}
    if(act==="tpausa"&&openTask){pausarTarea(openTask,a.dataset.v==="1");return;}
    if(act==="hablar"&&openTask){const t=D.tasks[openTask];SBN.hablarDeTarea(t.id,t.scope,t.title);setView("chat");return;}
    return;
  }
  /* Se apunta aquí y no solo en `toggle`, que llega tarde: si la ficha se repinta entre medias, se cerraría sola. */
  const pl=e.target.closest(".tk-f>summary"); if(pl){const d=pl.parentNode; d.open?tkAbre.delete(d.dataset.tk):tkAbre.add(d.dataset.tk); return;}
  const v=e.target.closest("[data-view]"); if(v){
    /* En el móvil, tocar la pestaña Bandeja estando en ella abre las opciones de la Bandeja alternativa de una extensión (si la hay).*/
    if(v.dataset.view===view&&v.closest(".mtabs")&&view==="bandeja"&&SBN.alTocarBandeja&&SBN.alTocarBandeja()) return;
    if(v.dataset.view!==view&&SBN.alAbrirVista) SBN.alAbrirVista(v.dataset.view,"barra"); /* la vista de extensión sabe que se entró por la barra */
    if(v.dataset.view==="chat"&&SBN.alPulsarChat) SBN.alPulsarChat(); /* Chat abre la lista, no la última conversación*/
    const viaMas=masAbierta; /* elegir en «Más» sustituye la entrada del historial de la hoja: atrás vuelve a donde se estaba */
    const deMas=!!v.closest(".mas-hoja"); setView(v.dataset.view,{origen:deMas?"mas":"barra",reemplazar:viaMas,flota:deMas});return;}
  const r=e.target.closest("[data-role]"); if(r){openRoleSheet(r.dataset.role);return;}
  const o=e.target.closest("[data-open]"); if(o){openTaskSheet(o.dataset.open);return;}
});
document.addEventListener("keydown",e=>{
  /* Ctrl K o Ctrl Mayús P (⌘ en Mac): el buscador de vistas. */
  if((e.ctrlKey||e.metaKey)&&!e.altKey&&got.tasks&&SBN.dentro()&&(e.shiftKey?e.key.toLowerCase()==="p":e.key.toLowerCase()==="k")){e.preventDefault();if(masAbierta)cerrarMas();else if(!tapado())abrirMas();return;}
  if(masAbierta&&e.target.id==="mas-q"&&!e.isComposing){
    if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();masSel+=e.key==="ArrowDown"?1:-1;marcarMas(true);return;}
    if(e.key==="Enter"){e.preventDefault();const f=document.querySelectorAll("#mas-host .mas-fila")[masSel];if(f)f.click();return;}
  }
  if(e.key==="Escape"){ if(masAbierta){cerrarMas();return;} const ae=document.activeElement; if(ae&&ae.dataset&&ae.dataset.tf) ae.blur(); /* el blur guarda lo escrito */ if(descEdit){descEdit=null;if(document.activeElement)document.activeElement.blur();renderSheet();return;} if(openTask||openRole) cerrarFicha();
    /* El panel, al final y solo si nadie más usó esta tecla (una hoja o un visor de la propia vista). */
    else if(flota&&!e.defaultPrevented&&!document.querySelector(".vis-full,.pq-hoja,dialog[open]")) setTimeout(()=>{if(flota&&!e.defaultPrevented)cerrarPanel();},0);
    return; }
  if(e.key==="Enter"){const o=e.target.closest&&e.target.closest(".row[data-open],.lrow[data-open],.dx-job[data-open]");if(o&&e.target===o){openTaskSheet(o.dataset.open);return;}}
});
document.addEventListener("change",e=>{
  const sel=e.target.dataset&&e.target.dataset.sel;
  if(sel&&openTask&&D.tasks[openTask]){
    const id=openTask, t=D.tasks[id], v=e.target.value; e.target.blur(); /* con el foco dentro, la ficha no se repinta */
    if(sel==="modelo"){fijarModelo(id,v||null);return;}
    const nuevo=sel==="priority"?+v:v, antes=t[sel]; if(antes===nuevo) return;
    editTask(id,{[sel]:nuevo}).then(ok=>{if(ok&&sel==="priority")toastUndo(/*tr*/"Prioridad: "+PRI[nuevo],()=>editTask(id,{priority:antes||null}));});
    return;
  }
  const f=e.target.dataset&&e.target.dataset.tf, t=openTask&&D.tasks[openTask]; if(!f||!t) return;
  const v=e.target.value;
  if(f==="title"){ const v1=v.replace(/\s+/g," ").trim(); if(!v1){e.target.value=t.title;toast("El título no puede quedar vacío");return;} if(v1!==t.title) editTask(t.id,{title:v1}); return; }
  if(f==="labels"){ const l=v.split(",").map(x=>x.trim()).filter(Boolean); if(l.join(",")!==(t.labels||[]).join(",")) editTask(t.id,{labels:l}); return; }
});
/* Inicio y fin se guardan como «Otra fecha» de la Bandeja (`campoFecha`, app.js). */
function guardarFecha(campo,alIrse){
  const f=campo.dataset.tf, t=openTask&&D.tasks[openTask]; if(!t) return;
  const v=campo.value, o=f==="start"?t.due:t.start, d=v||null;
  if(!v&&campo.validity.badInput) return; /* a medias: no borra la que había */
  /* Sin tocar (o ya enviada) no se guarda: la ficha no se repinta con el cursor dentro y esa fecha pisaría la puesta desde otro sitio. */
  if(v===campo.defaultValue) return;
  if(d&&d<"2000"){toast("Revisa el año de la fecha");return;}
  if(d&&o&&(f==="start"?d>o:d<o)){toast("El inicio no puede ir después del fin");campo.value=campo.defaultValue=t[f]||"";return;} /* lo que se enseña cuenta como sin tocar */
  const antes=campo.defaultValue;
  campo.defaultValue=v;
  if(d!==(t[f]||null)) editTask(t.id,{[f]:d},alIrse).then(ok=>{
    if(ok||campo.value!==v||campo.defaultValue!==v) return; /* guardada, o ya hay otra escrita */
    const hay=(D.tasks[t.id]||{})[f]||"";
    campo.defaultValue=antes; /* sin guardar: salir del campo lo reintenta */
    if(hay!==antes) campo.value=campo.defaultValue=hay; /* la cambiaron desde otro sitio: se enseña esa */
  });
}
const esFecha=n=>!!(n&&n.dataset&&(n.dataset.tf==="start"||n.dataset.tf==="due"));
document.addEventListener("focusin",e=>{ const c=e.target; if(esFecha(c)) SBN.campoFecha(c,alIrse=>guardarFecha(c,alIrse)); });
document.addEventListener("keydown",e=>{ if(e.key==="Enter"&&e.target.dataset&&(e.target.dataset.tf==="title"||e.target.dataset.tf==="labels")){e.preventDefault();e.target.blur();} });
/* El ratón y las flechas marcan la misma fila. */
document.addEventListener("mousemove",e=>{ if(!masAbierta||!e.target.closest) return; const l=e.target.closest("#mas-host .mas-fl"), f=l&&l.querySelector(".mas-fila"); if(f&&!f.classList.contains("sel")){masSel=[...document.querySelectorAll("#mas-host .mas-fila")].indexOf(f);marcarMas(false);} });
/* Tab da la vuelta dentro del buscador. */
document.addEventListener("keydown",e=>{ if(e.key!=="Tab"||!masAbierta) return; const x=[...document.querySelectorAll("#mas-host input,#mas-host button,#mas-host a[href]")].filter(n=>n.offsetParent), i=x.indexOf(document.activeElement), fin=e.shiftKey?i<=0:i===x.length-1||i<0; if(fin&&x.length){e.preventDefault();x[e.shiftKey?x.length-1:0].focus();} });
document.addEventListener("focusout",()=>{ if(sheetStale) scheduleRender(); });
document.addEventListener("input",e=>{ if(e.target.classList&&e.target.classList.contains("ttl-in")){fitTtl(e.target);return;} if(e.target.id==="mas-q"){masQ=e.target.value;masSel=0;const cu=$("#mas-host .mas-cuerpo");if(cu){cu.innerHTML=SBNAV.cuerpoHtml(datosMas());cu.scrollTop=0;marcarMas(false);}return;} if(e.target.id==="ed-desc"){descDraft=e.target.value;return;} if(e.target.id==="q"){q=e.target.value;if(!e.isComposing)filtrar(e.target);} });
/* A media composición (un acento) no se repinta: rehacer el campo dejaría «caf´é». */
document.addEventListener("compositionend",e=>{ if(e.target.id==="q"){q=e.target.value;filtrar(e.target);} });
function filtrar(campo){const pos=campo.selectionStart;render(true);const n=$("#q");if(n){n.focus();try{n.setSelectionRange(pos,pos);}catch(x){}}}
document.addEventListener("toggle",e=>{ const d=e.target; if(d&&d.dataset&&d.dataset.tk){d.open?tkAbre.add(d.dataset.tk):tkAbre.delete(d.dataset.tk);return;} if(d&&d.dataset&&d.dataset.dxfold){ const k=d.dataset.dxfold, was=dxAbre.has(k); d.open?dxAbre.add(k):dxAbre.delete(k); if(was!==dxAbre.has(k)){dxSave();dxSyncAll();} return; } if(d&&d.dataset&&d.dataset.fold){ d.open?openFolds.add(d.dataset.fold):openFolds.delete(d.dataset.fold); lsSet("sl2-folds",[...openFolds].join("|")); } },true);
/* Una vista guardada o un enlace de antes (`BandejaExt.alias`) abre la vista que hoy la recoge. */
function viejaVista(){const nv=SBN.vistaAlias?SBN.vistaAlias(view):view; if(nv!==view){ if(SBN.alAbrirVista) SBN.alAbrirVista(nv,"alias",view); view=nv; ssSet("sb-vista",nv);} }
function fromHash(){const h=(location.hash||"").slice(1).toUpperCase();if(h&&D.tasks[h]){openTask=h;openRole=null;renderSheet();return;}
  const v=SBN.vistaAlias?SBN.vistaAlias(h.toLowerCase()):h.toLowerCase(); if(h&&v!==h.toLowerCase()){ if(SBN.alAbrirVista) SBN.alAbrirVista(v,"alias",h.toLowerCase()); setView(VIEWS.some(x=>x[0]===v)?v:"bandeja"); return; }
  if(INTERNAS.has(v)) setView(v,{origen:"enlace"}); }

/* ---------- Atrás del móvil y del navegador ---------- */
/* La bandeja es una sola página: cada vista, pestaña de empresa, ficha y conversación deja su entrada
   en el historial (pushState), y el botón atrás del móvil o del ratón vuelve a la anterior en vez de
   salir de la página. La URL solo cambia con la ficha de una tarea (#id, enlazable). */
let navAplicando=false;
function navAhora(){
  const o=openTask?"t:"+openTask:openRole?"r:"+openRole:null, emp=view==="empresa";
  return {sb:1,v:view,s:emp?curScope:null,e:emp?empTab:null,o:o,c:view==="chat"?SBN.conversacion():null,m:masAbierta?1:null,f:flota?1:null,h:view==="chat"&&SBN.hojaChat&&SBN.hojaChat()?1:null};
}
const navUrl=st=>st.o&&st.o.startsWith("t:")?"#"+st.o.slice(2).toLowerCase():location.pathname+location.search;
const NAVK=["v","s","e","o","c","m","f","h"]; /* h: la hoja del modelo del chat, en el móvil */
const navIgual=(a,b)=>!!a&&!!b&&NAVK.every(k=>(a[k]||null)===(b[k]||null));
const navFoto=st=>{const f={};NAVK.forEach(k=>{f[k]=st[k]||null;});return f;};
/* d: cuántas entradas propias hay detrás de esta (0 = la primera: atrás ya sale de la página).
   a: la entrada de detrás, para saber si atrás es justo «cerrar esto». */
function navPush(reemplazar){
  if(navAplicando) return;
  const cur=history.state&&history.state.sb?history.state:null, st=navAhora();
  /* La hoja de pregunta (preguntas.js) deja su entrada marcada como huérfana al abrir una ficha desde ella
     (copia del estado de detrás): la ficha la sustituye en vez de apilarse encima, con d y a como si se
     hubiera apilado sobre el estado de detrás, y un solo atrás vuelve a la Bandeja.*/
  const huerfana=!!(cur&&cur.sbHojaHuerfana);
  if(navIgual(st,cur)) return;
  if(cur&&cur.h&&!st.h) reemplazar=true; /* de la hoja se sale a otro sitio: su entrada se aprovecha, no queda debajo */
  try{ if(huerfana){st.d=(cur.d||0)+1;st.a=navFoto(cur);history.replaceState(st,"",navUrl(st));} else if(cur&&!reemplazar){st.d=(cur.d||0)+1;st.a=navFoto(cur);history.pushState(st,"",navUrl(st));} else {st.d=cur?cur.d||0:0;st.a=cur?cur.a||null:null;history.replaceState(st,"",navUrl(st));} }catch(e){}
}
/* Los «‹» y «Cerrar» de la página: si la entrada de detrás es esto mismo cerrado, vuelven atrás de
   verdad (así atrás no lo reabre); si no (se abrió desde otra vista o un enlace), cierran y sustituyen
   la entrada, y atrás lleva a donde se estaba antes. */
function navAtras(campo,cerrar){
  const st=history.state;
  if(st&&st.sb&&st[campo]&&st.d>0&&navIgual(st.a,Object.assign(navFoto(st),{[campo]:null}))){history.back();return;}
  cerrar(); navPush(true);
}
function navAplicar(st){
  navAplicando=true;
  /* Con el cursor en un cuadro de texto no se repinta (y en Android atrás solo cierra el teclado): se suelta. */
  const ae=document.activeElement; if(ae&&ae!==document.body&&ae.blur) ae.blur();
  try{
    if(st.v==="empresa"&&st.s){curScope=st.s;lsSet("sl2-scope",st.s);empTab=st.e||/*id*/"tareas";lsSet("sl2-emptab",empTab);}
    if(st.v==="chat") SBN.irAConversacion(st.c||null);
    syncViews();{const nv=SBN.vistaAlias?SBN.vistaAlias(st.v):st.v; if(nv!==st.v&&SBN.alAbrirVista) SBN.alAbrirVista(nv,"alias",st.v); setView(VIEWS.some(x=>x[0]===nv)||nv==="empresa"?nv:"bandeja",{origen:"atras",flota:!!st.f});}
    if(st.m){masAbierta=true;masQ="";masSel=0;render();}
    const k=st.o?st.o.slice(0,1):"", id=st.o?st.o.slice(2):"";
    if(k==="t"&&D.tasks[id]){openTask=id;renderSheet();}
    else if(k==="r"&&D.roles[id]){openRole=id;renderSheet();}
  }finally{navAplicando=false;}
}
window.addEventListener("popstate",e=>{
  if(!SBN.dentro()) return;
  if(masAbierta&&e.state&&e.state.sb&&navIgual(Object.assign(navAhora(),{m:null}),e.state)){ocultarMas();return;} /* atrás solo cierra el buscador */
  if(e.state&&e.state.sb&&SBN.cerrarHoja&&navIgual(Object.assign(navAhora(),{h:null}),e.state)){SBN.cerrarHoja();return;} /* atrás solo cierra la hoja del chat */
  if(e.state&&e.state.sb) navAplicar(e.state);
  else {fromHash();navPush(true);} /* un #id escrito a mano */
});
window.addEventListener("hashchange",()=>{ if(!(history.state&&history.state.sb)&&SBN.dentro()){fromHash();navPush(true);} });

/* ---------- Datos: /api/datos y sondeo de /api/cambios ---------- */
let renderQueued=false;
/* Con un dedo o el ratón pulsado no se repinta: el blur de un campo dispara su cambio en el
   pointerdown del botón siguiente, y repintar entonces borraría ese botón antes de su click.*/
let ptrHeld=false, renderAfterPtr=false;
let ptrT=0;
document.addEventListener("pointerdown",()=>{ptrHeld=true;clearTimeout(ptrT);ptrT=setTimeout(soltarPtr,5000);},true); /* tope: a veces no llega el pointerup */
const soltarPtr=()=>{clearTimeout(ptrT);ptrHeld=false; if(renderAfterPtr){renderAfterPtr=false;setTimeout(scheduleRender,400);}}; /* 400 ms, como app.js: en táctil el click llega después */
document.addEventListener("pointerup",soltarPtr,true);
document.addEventListener("pointercancel",soltarPtr,true);
window.addEventListener("blur",soltarPtr);
function scheduleRender(){ if(ptrHeld){renderAfterPtr=true;return;} if(renderQueued) return; renderQueued=true; requestAnimationFrame(()=>{renderQueued=false; if(ptrHeld){renderAfterPtr=true;return;} render();}); }
const REFS_MAX=50; /* más cambios que esto: se recarga todo de una vez */
async function cargar(refs){
  const r=await SBN.api("/api/datos"+(refs?"?docs="+encodeURIComponent(refs.join(",")):""));
  const doc=d=>Object.assign({},d.data,{id:d.id});
  (r.tasks||[]).forEach(d=>{VER[d.id]=d.version;SRV[d.id]=d.data;});
  if(!refs){ COLS.forEach(c=>{const m=Object.create(null);(r[c]||[]).forEach(d=>{m[d.id]=doc(d);});D[c]=m;got[c]=true;}); window.dispatchEvent(new Event("sb-datos")); }
  else { COLS.forEach(c=>(r[c]||[]).forEach(d=>{D[c][d.id]=doc(d);})); if((r.tasks||[]).length) window.dispatchEvent(new Event("sb-datos")); /* tareas nuevas: los ids pendientes del chat se resuelven */ (r.borrados||[]).forEach(ref=>{const i=ref.indexOf("/");const c=ref.slice(0,i),id=ref.slice(i+1);if(D[c])delete D[c][id];}); }
  if(!refs||(r.scopes||[]).length||(r.borrados||[]).some(x=>x.startsWith("scopes/"))) SBN.listaPorRepintar(); /* de aquí salen los colores de la Bandeja */
  return r;
}
let sondeando=false;
async function sondear(){
  if(sondeando||document.hidden||!SBN.dentro()) return;
  sondeando=true;
  try{
    const c=await SBN.api("/api/cambios?desde="+seq);
    seq=c.seq;
    const refs=[...new Set(c.cambios.filter(([col])=>COLS.includes(col)).map(([col,id])=>col+"/"+id))];
    const habia=conn!=="ok";
    if(!got.tasks) await cargar(null); else if(refs.length) await cargar(refs.length>REFS_MAX?null:refs);
    conn="ok";
    SBN.cambios(c.cambios);
    if(refs.length||habia) scheduleRender();
  }catch(e){ if(e.status!==401){ conn="off"; if(got.tasks) setSync(); else scheduleRender(); } }
  finally{ sondeando=false; }
}
async function boot(){
  try{ const r=await cargar(null); seq=r.seq; conn="ok"; }catch(e){ conn="off"; }
  syncViews(); viejaVista(); if(!VIEWS.some(v=>v[0]===view)&&view!=="empresa") view="bandeja";
  if(ESP.activo&&!ssGet("sb-vista")&&!location.hash) view=ESP.inicio(); /* un espacio se abre por su primera entrada */
  view=vistaReal(view);
  SBNAV.uso.abre(view,"arranque");
  render();
  if(view==="directo"&&SBN.refrescarSecciones) SBN.refrescarSecciones("directo");
  if(openTask===null&&location.hash) fromHash();
  const ant=history.state;
  if(ant&&ant.sb&&ant.h&&ant.d>0&&!location.hash) history.back(); /* recargada con la hoja abierta: su entrada sobra */
  else navPush(true);
  if(ESP.aviso){toast(ESP.aviso,8000);ESP.aviso="";}
}
SBN.cada("sondeo",10000,sondear); /* un solo reloj (reloj.js): parado con la pestaña oculta y, al volver, sondea al momento */
/* Con un asa en la mano (una sección de «En directo» ocupada) no se repinta; si no, se repinta y las secciones se refrescan. */
SBN.cada("directo",60000,()=>{ if(view==="directo"&&!openTask&&!openRole&&!(SBN.seccionesOcupadas&&SBN.seccionesOcupadas("directo"))){ render(); if(SBN.refrescarSecciones) SBN.refrescarSecciones("directo"); } });
/* Referencias clicables del chat (enlaces.js): lo que el chat necesita saber de los datos.*/
function refsChat(){
  let ps0=null,prs0=null; /* una vez por llamada a refsChat (el chat la pide una vez por tarea síncrona), no por trozo de texto */
  const prefijos=()=>{if(ps0)return ps0;const ps=new Set();Object.values(D.scopes).forEach(s=>{if(/^[A-Z][A-Z0-9]*$/.test(String(s.prefix||"")))ps.add(s.prefix);});Object.keys(D.tasks).forEach(id=>{const m=/^([A-Z][A-Z0-9]*)-\d+$/.exec(id);if(m)ps.add(m[1]);});return (ps0=[...ps]);};
  const prsDe=sc=>{const k=sc||"";if(!prs0)prs0=Object.create(null);if(prs0[k])return prs0[k];const o=[],porN=new Map();tasksArr().forEach(t=>{if(sc&&t.scope!==sc)return;const g=gitOf(t);((g&&Array.isArray(g.prs))?g.prs:[]).forEach(p=>{if(p&&p.url&&safeUrl(p.url)!=="#"){o.push(p);const n=+p.n;if(!porN.has(n))porN.set(n,[]);porN.get(n).push(p);}});});o.porN=porN;return (prs0[k]=o);};
  const pr=(n,sc,explicito)=>{
    const c=prsDe(sc).porN.get(n)||[],urls=[...new Set(c.map(p=>p.url))];
    if(urls.length===1)return {url:urls[0],repo:c[0].repo||"",titulo:c[0].title||""};
    if(urls.length||!explicito||!sc)return null;
    const cuenta={};prsDe(sc).forEach(p=>{if(/^[\w.-]+\/[\w.-]+$/.test(String(p.repo||"")))cuenta[p.repo]=(cuenta[p.repo]||0)+1;});
    const r=Object.keys(cuenta).sort((x,y)=>cuenta[y]-cuenta[x])[0];
    return r?{url:"https://github.com/"+r+"/pull/"+n,repo:r,titulo:""}:null;
  };
  return {listo:()=>got.tasks,prefijos,existe:id=>own(D.tasks,id)&&!!D.tasks[id],info:id=>{const t=D.tasks[id];return t?{estado:stOf(t),titulo:t.title||""}:null;},pr};
}
/* Recarga las tareas del núcleo y repinta: lo que una extensión llama tras cambiar una tarea por su cuenta (`BandejaExt.recargarTareas`). */
/* `alDia`: los datos de verdad llegaron tras pintar con la copia de la última visita; su `seq` sustituye al de la copia (si no, el sondeo pide cambios desde una posición vieja). */
async function recargarTareas(alDia){ try{ const r=await cargar(null); if(alDia===true&&r&&Number.isFinite(r.seq)&&r.seq>seq) seq=r.seq; }catch(e){} scheduleRender(); }
const pendientesDe=s=>tasksArr().filter(t=>t.scope===s&&["pending","frontier","blocked-question","running"].includes(rawSt(t))).sort((a,b)=>(a.priority||5)-(b.priority||5)).map(t=>({id:t.id,title:t.title,priority:t.priority,status:rawSt(t)}));
/* La barra del móvil y la del ordenador no son iguales: al cambiar de ancho se repinta. */
if(typeof matchMedia==="function"){const mq=matchMedia("(max-width:760px)");if(mq.addEventListener) mq.addEventListener("change",()=>scheduleRender());}
window.SBT={barra:barraDe,puedeSencilla:()=>sitiosVistas().sencilla,destinos:()=>SBNAV.distribuir(VIEWS,ocultas(),null,{simple:true,movil:esMovil()}).barra.map(b=>b[1]),ponerBarra,proyectoVisto:()=>{ if(view==="empresa") return curScope; const d=document.querySelector("#content .pr[data-proyecto]"); return d?d.dataset.proyecto:null; }, /* o el abierto en «Proyectos», en cualquiera de sus pantallas */proyectos:()=>scopesArr().filter(s=>s.type!=="personal"&&SBN.esProyecto(s.id)).map(s=>({id:s.id,nombre:s.name||s.id,color:col(s.color)})),pendientesDe,fila:dxFilaNodo,refs:refsChat,setView,irAPregunta,abrirMas,render,recargar:recargarTareas,vista:()=>view,nav:navPush,atras:navAtras,openTaskSheet,openRoleSheet,abrirEmpresa:(id,tab)=>{curScope=id;empTab=tab||/*id*/"tareas";setView("empresa");},tarea:id=>D.tasks[id]||null,objetivo:id=>D.goals[id]||null,scopeName:id=>scope(id).name,scopeColor:id=>col(scope(id).color)};
SBN.arrancar(boot);
})();
