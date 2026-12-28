"use strict";
// Objetivos: el árbol de cada proyecto (destino, mes, semana y día). Arriba, lo que toca ahora y debajo lo que sigue; aceptar o
// descartar lo propuesto; y, para editarlo, todos los objetivos con sus tareas y el selector en la ficha de cada tarea. El orden
// lo calcula el servidor (`GET /api/objetivos`): aquí solo se pinta. Todo lo que viene de datos y va a HTML pasa por esc(); los
// números, por num(); los colores, por col().
// Quien monta la app sobre esta puede cambiar lo suyo en `window.SBOBJ_EXT`: `{soloVista, textos, quien(by, scope),
// pie({esc, abiertos, icono}), alAbrir(), cambios(lista)}` y llamar a `window.SBObjetivos.repintar()` cuando le lleguen datos.
(function () {
const { api, h, poner, punto, avisoBreve } = BandejaExt;
const apiSeguro = BandejaExt.apiSeguro || ((ruta, o) => api(ruta, { metodo: o.metodo || "POST", cuerpo: o.cuerpo })); /* lo que decides va por la cola de reintento del móvil */
const ext = () => window.SBOBJ_EXT || {};
const TEXTOS = {
  origenes: { persona: "Tú" },
  revision: "Revisión",
  suyo: "Tuyo",
  suyoAyuda: "Lo decidiste tú: Claude no lo cambia sin preguntarte",
  vacio: "Sin objetivos activos. Añade uno abajo o acepta los que te proponga Claude.",
  sinFoco: "Ningún proyecto en foco.",
};
const txt = (k) => ({ ...TEXTOS, ...(ext().textos || {}) })[k];
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (v) => { const n = +v; return isFinite(n) ? n : 0; };
const col = (c) => (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(String(c == null ? "" : c)) ? String(c) : "#8f98a6");
const pd = (s) => { const [y, m, d] = String(s).split("-").map(Number); return new Date(y, m - 1, d); };
const okD = (v) => /^\d{4}-\d{2}-\d{2}$/.test(String(v == null ? "" : v)) && !isNaN(pd(v).getTime());
const iso = (d) => d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
const diff = (a, b) => Math.round((pd(b) - pd(a)) / 864e5);
const today = () => iso(new Date());
const lsGet = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* sin almacenamiento */ } };
const toast = (msg) => { if (avisoBreve) avisoBreve(msg); };
const dentro = () => !window.SBN || typeof window.SBN.dentro !== "function" || window.SBN.dentro(); // tras el login
const openFolds = new Set((lsGet("sl2-folds") || "").split("|").filter(Boolean)); // `<details>` abiertos, como en el tablero
const OLDST = { backlog: "pending", todo: "frontier", progress: "running" };
const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
const ST = { pending: 1, frontier: 1, running: 1, "blocked-question": 1, done: 1, failed: 1, cancelled: 1 };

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


/* ---------- El terreno: lo que toca, lo que sigue y lo propuesto ---------- */
let editorPedido=false;
let OBJ=null, objErr=false, objSinSesion=false, objPide=null, objOpen=null, objDesc=null, objDec=null, objEntrar=false;
let objVistos=null; const objNuevos=new Set();
const OBJ_HZ={dia:/*tr*/"día",semana:/*tr*/"semana",mes:/*tr*/"mes",destino:/*tr*/"destino"};
const OBJ_MESES=["Enero","Febrero","Marzo","Abril","Mayo","Junio","Julio","Agosto","Septiembre","Octubre","Noviembre","Diciembre"];
const objArr=v=>Array.isArray(v)?v:[];
const objDia=s=>{const v=String(s||"");if(/^\d{4}-\d{2}-\d{2}$/.test(v))return v.slice(8,10)+"-"+v.slice(5,7);const d=new Date(v);return isNaN(d.getTime())?"":String(d.getDate()).padStart(2,"0")+"-"+String(d.getMonth()+1).padStart(2,"0");};
function objOrigen(o){o=String(o||"");const propio=txt("origenes")[o];if(propio)return propio;if(o.indexOf("resultado:")===0)return "Resultado";if(o.indexOf("noticia:")===0)return "Noticia";if(o.indexOf("puerta:")===0)return "Puerta";if(o.indexOf("revision")===0)return txt("revision");return o.charAt(0).toUpperCase()+o.slice(1,14)||"—";}
function objQuien(by,sc){const q=ext().quien;return q?q(by,sc):String(by||"yo")==="yo"?"Tú":String(by);}
/* Progreso tal cual lo da el servidor: el kpi si lo hay; si no, las tareas; si no, «sin medir». */
function objProg(o){
  const k=o&&o.kpi&&typeof o.kpi==="object"?o.kpi:null;
  if(k&&num(k.target)) return num(k.value)+"/"+num(k.target)+(k.unit?" "+k.unit:"");
  if(o&&num(o.total)) return num(o.hechas)+"/"+num(o.total)+" tareas";
  return "sin medir";
}
const objMedido=o=>objProg(o)!==/*tr*/"sin medir";
const objBarra=o=>objMedido(o)?`<span class="obj-bar" aria-hidden="true"><i style="width:${Math.max(0,Math.min(100,num(o.pct)))}%"></i></span>`:"";
const objYo=o=>o&&o.deLaPersona?`<span class="obj-yo" title="${esc(txt("suyoAyuda"))}" aria-label="${esc(txt("suyoAyuda"))}">${esc(txt("suyo"))}</span>`:"";
function cargarObjetivos(){
  if(objPide) return objPide;
  return objPide=(async()=>{
    try{
      const r=await api("/api/objetivos");
      const emp=objArr(r&&r.empresas);
      const claves=new Set();
      emp.forEach(e=>objArr(e.cambios).forEach(c=>claves.add(String(c.objetivo)+"|"+String(c.at))));
      /* Un cambio que llega con la vista abierta: su estrato vuelve a emerger con su marca. */
      if(objVistos) claves.forEach(k=>{if(!objVistos.has(k))objNuevos.add(k.slice(0,k.lastIndexOf("|")));});
      objVistos=claves;
      if(objDesc&&!emp.some(e=>objArr(e.propuestos).some(p=>p.id===objDesc))) objDesc=null;
      OBJ={empresas:emp,editable:!!(r&&r.editable)}; objErr=false; objSinSesion=false;
    }catch(e){ if(e&&e.status===401){ objSinSesion=true; objPide=null; return; } objErr=true; } /* sin sesión: el login de app.js vuelve a arrancar la vista */
    finally{ objPide=null; }
    const primera=!editorPedido&&OBJ&&OBJ.editable;
    pintarObjetivos();
    if(primera){editorPedido=true;EDITOR.abrir();}
  })();
}
/* Lo último que cambió de un objetivo en 7 días (la lista viene del servidor), para su marca en el margen. */
const objCreado=c=>/^creado\b/.test(String(c&&c.cambio||""));
const objMarca=(e,o)=>objArr(e.cambios).find(c=>c.objetivo===o.id&&!objCreado(c))||null; /* crear un objetivo no es un cambio: no deja marca */
function objMarcaHtml(e,o){
  const c=objMarca(e,o); if(!c) return "";
  return `<span class="obj-marca"><span class="obj-mono">${esc(objDia(c.at))} · ${esc(objOrigen(c.origen))}</span> ${esc(c.motivo||c.cambio||"")}</span>`;
}
const objMarcaCorta=(e,o)=>{const c=objMarca(e,o);return c?`<span class="obj-marca obj-mono" title="${esc(c.motivo||c.cambio||"")}">${esc(objDia(c.at))} · ${esc(objOrigen(c.origen))}</span>`:"";};
/* El rango del servidor («S2», «M1.2») como número; con el horizonte en palabras si no es el de Ahora. */
function objRango(o,hz){const n=String(o&&o.rango||"").replace(/^[A-Za-z]+/,"");return n&&o.horizon&&hz&&o.horizon!==hz?n+" · "+(OBJ_HZ[o.horizon]||o.horizon):n;}
/* 4: el registro sin repeticiones. Las entradas del mismo día, origen y motivo van en una, con sus
   objetivos juntos («Pitch, 3 clientes y Demo»), y quién solo se dice si no es el propio origen. */
const objY=xs=>xs.length<2?xs.join(""):xs.slice(0,-1).join(", ")+" y "+xs[xs.length-1];
function objAgrupar(cs){
  const out=[], idx=new Map();
  cs.forEach(c=>{const k=[objDia(c.at),c.origen,c.motivo||c.cambio||"",c._scope||""].join("|");
    if(idx.has(k)){const g=idx.get(k);const n=String(c.title||c.objetivo||"");if(n&&!g.titles.includes(n))g.titles.push(n);return;}
    const g=Object.assign({},c,{titles:[String(c.title||c.objetivo||"")].filter(Boolean)});idx.set(k,g);out.push(g);});
  return out;
}
function objQuienSi(c,sc){const q=objQuien(c.by,sc);return q.toLowerCase()===objOrigen(c.origen).toLowerCase()?"":` <span class="obj-tenue">· ${esc(q)}</span>`;}
const objEmerge=()=>""; // sin animación de entrada propia: la base de la Bandeja no la lleva (DESIGN.md §6)
/* Lo que se abre en línea al tocar un estrato (nunca un modal). */
function objDetalle(e,o){
  const sirve=objArr(o.sirveA);
  const ts=objArr(o.tareas), ver=ts.slice(0,5);
  const ex=o.experiment&&typeof o.experiment==="object"?o.experiment:null;
  const fila=(k,v)=>v?`<div class="obj-dk">${k}</div><div>${v}</div>`:"";
  const exHtml=ex?`<dl class="obj-ex">${[[/*tr*/"hipótesis",/*id*/"hipotesis"],[/*tr*/"métrica",/*id*/"metrica"],[/*tr*/"umbral",/*id*/"umbral"],[/*tr*/"plazo",/*id*/"plazo"],[/*tr*/"abandono",/*id*/"abandono"]].map(([n,k])=>`<dt>${n}</dt><dd>${esc(ex[k]||"—")}</dd>`).join("")}</dl>`:`<span class="obj-sin">sin experimento</span>`;
  const log=objArr(o.log);
  return `<div class="obj-det" id="obj-det-${esc(o.id)}">
    <div class="obj-dgrid">
      ${fila(/*tr*/"sirve a",sirve.length?sirve.map(s=>`<span class="obj-cadena">${esc(s.title)} <span class="obj-mono">· ${esc(OBJ_HZ[s.horizon]||s.horizon||"")}</span></span>`).join(""):`<span class="obj-sin">es la raíz: no sirve a otro</span>`)}
      ${fila(/*tr*/"espera a",objArr(o.bloqueadoPor).length?objArr(o.bloqueadoPor).map(b=>`<span class="obj-cadena">${esc(b.title)} <span class="obj-mono">· ${objBloqProg(e,b)}</span></span>`).join(""):`<span class="obj-sin">nada</span>`)}
      ${fila(/*tr*/"medida",`<span class="obj-mono">${esc(objProg(o))}</span>${o.due?/*tr*/` <span class="obj-mono obj-tenue">· vence ${esc(objDia(o.due))}</span>`:""}`)}
      ${fila(/*tr*/"tareas",ver.length?`<ul class="obj-tareas">${ver.map(t=>`<li data-open="${esc(t.id)}" tabindex="0">${statusIcon(own(ST,t.status)?t.status:"frontier")}<span class="obj-mono">${esc(t.id)}</span><span class="t">${esc(t.title)}</span></li>`).join("")}</ul>${ts.length>5?`<span class="obj-sin">y ${ts.length-5} más</span>`:""}`:`<span class="obj-sin">ninguna tarea colgada</span>`)}
      ${fila(/*tr*/"experimento",exHtml)}
      ${fila(/*tr*/"historial",log.length?`<ol class="obj-log">${log.map(c=>`<li><span class="obj-mono">${esc(objDia(c.at))} · ${esc(objOrigen(c.origen))}</span> ${esc(c.motivo||"")}${objQuienSi(c,e.scope)}${c.cambio?`<span class="obj-mono obj-cambio">${esc(c.cambio)}</span>`:""}</li>`).join("")}</ol>`:`<span class="obj-sin">sin cambios</span>`)}
    </div></div>`;
}
/* El progreso del objetivo del que se espera: si viene en la misma empresa, su cifra; si no, su % del servidor. */
function objBloqProg(e,b){
  const todos=[e.ahora,e.mes,e.destino].concat(objArr(e.despues),objArr(e.propuestos)).filter(Boolean);
  const o=todos.find(x=>x.id===b.id);
  return esc(o?objProg(o):num(b.pct)+" %");
}
function objFalla(e,o){
  const bs=objArr(o.bloqueadoPor); if(!bs.length) return "";
  return /*tr*/`<span class="obj-falla"><span class="obj-mono">espera a ${bs.map(b=>`${esc(b.title)} · ${objBloqProg(e,b)}`).join(", ")}</span></span>`;
}
/* Un estrato tocable: abre su porqué debajo. */
const objTocable=(o,cls,inner,em)=>`<div class="${cls}${em||""}" role="button" tabindex="0" data-act="objabrir" data-id="${esc(o.id)}" aria-expanded="${objOpen===o.id}" aria-controls="obj-det-${esc(o.id)}">${inner}</div>`;
function objColumna(e,i,porEntrar){
  const T=today(), left=okD(e.to)?diff(T,e.to):null;
  const quedan=left==null?"":left>1?`Foco · quedan ${left} días`:left===1?"Foco · queda 1 día":left===0?"Foco · último día":`Foco acabado el ${objDia(e.to)}`;
  const filo=`<div class="obj-filo" style="--sc:${col(e.color)}"><h3>${esc(e.name)}</h3><span class="obj-filo-l" aria-hidden="true"></span>${quedan?`<span class="obj-mono">${quedan}</span>`:""}</div>`;
  const vacia=!e.ahora&&!objArr(e.despues).length&&!e.todoBloqueado;
  if(!e.hayObjetivos||vacia) return `<section class="obj-col" aria-label="${esc(e.name)}">${filo}<div class="obj-cell obj-c-ahora"><p class="obj-vacio">${esc(txt("vacio"))}</p></div><div class="obj-cell"></div><div class="obj-cell"></div><div class="obj-cell"></div></section>`;
  const det=o=>objOpen===o.id?objDetalle(e,o):"";
  /* Ahora: la superficie. */
  let ahora;
  const em=porEntrar?objEmerge(null,i):"";
  if(e.ahora){
    const o=e.ahora, hz=o.horizon==="semana"||o.horizon==="dia"?OBJ_HZ[o.horizon]:o.horizon==="mes"?"mes (sin objetivo de semana)":String(o.horizon||"");
    ahora=objTocable(o,/*id*/"obj-capa obj-ahora",`<div class="obj-cab"><span class="obj-mono">Ahora · ${esc(hz)} ${objYo(o)}</span>${o.due?/*tr*/`<span class="obj-mono">vence ${esc(objDia(o.due))}</span>`:""}</div>
      <div class="obj-tit">${esc(o.title)}</div>
      <div class="obj-prog">${objBarra(o)}<span class="obj-mono">${esc(objProg(o))}</span></div>${objMarcaHtml(e,o)}`,em||(objNuevos.has(o.id)?objEmerge(o.id):""))+det(o);
  }else{
    const d0=objArr(e.despues)[0];
    ahora=`<div class="obj-capa obj-ahora obj-todo${em}"><div class="obj-cab"><span class="obj-mono">Ahora</span></div><div class="obj-tit">Todo espera a algo</div>${d0?`<div class="obj-prog">${objFalla(e,d0)}</div>`:""}</div>`;
  }
  /* Después: los dos siguientes por rango, bloqueados incluidos. */
  const ds=objArr(e.despues), hzAhora=e.ahora?e.ahora.horizon:ds.length?ds[0].horizon:null;
  const despues=ds.length?`<div class="obj-capa obj-despues"><div class="obj-cab"><span class="obj-mono">Después</span></div>${ds.map(o=>objTocable(o,"obj-fila"+(objArr(o.bloqueadoPor).length?" falla":""),`<span class="obj-mono obj-rango">${esc(objRango(o,hzAhora))}</span><span class="obj-ft">${esc(o.title)} ${objYo(o)}</span><span class="obj-der">${objArr(o.bloqueadoPor).length?objFalla(e,o):`<span class="obj-mono obj-num">${esc(objProg(o))}</span>`}${objMarcaCorta(e,o)}</span>`,objNuevos.has(o.id)?objEmerge(o.id):"")+det(o)).join("")}</div>`:"";
  /* Mes y destino, una línea cada uno: el nombre corto (el entero, en el detalle) y su cifra. */
  const linea=(o,cls,lbl,right)=>objTocable(o,"obj-capa "+cls+(o.status==="propuesto"?" obj-propuesto":""),`<span class="obj-mono obj-lbl">${lbl}</span><span class="obj-ft" title="${esc(o.title)}">${esc(o.short||o.title)}</span>${objYo(o)}<span class="obj-mono obj-num">${right}${o.status==="propuesto"?`<span class="obj-tenue">propuesto</span>`:""}</span>`)+det(o);
  const mesN=e.mes&&okD(e.mes.due)?`<span class="obj-mesn"> · ${OBJ_MESES[+e.mes.due.slice(5,7)-1]}</span>`:"";
  const k=e.mes&&e.mes.kpi&&typeof e.mes.kpi==="object"&&num(e.mes.kpi.target)?e.mes.kpi:null;
  const mesProg=k?`${num(k.value)}/${num(k.target)}${k.unit?`<span class="obj-unit"> ${esc(k.unit)}</span>`:""}`:esc(e.mes?objProg(e.mes):"");
  const mes=e.mes?linea(e.mes,"obj-mes","Mes"+mesN,mesProg):"";
  const destino=e.destino?linea(e.destino,"obj-destino","Destino",okD(e.destino.due)?esc(e.destino.due.slice(0,4)):""):"";
  return `<section class="obj-col" aria-label="${esc(e.name)}">${filo}<div class="obj-cell obj-c-ahora">${ahora}</div><div class="obj-cell">${despues}</div><div class="obj-cell">${mes}</div><div class="obj-cell obj-c-suelo">${destino}</div></section>`;
}
/* Debajo de todas las empresas: tareas sin objetivo y lo que cambió en 7 días, con su empresa. */
function objRegistro(emps,fk){
  fk=fk||"obj-cambios";
  const sin=emps.filter(e=>num(e.sinObjetivo)).map(e=>{const n=num(e.sinObjetivo);return `<button class="obj-sinobj" type="button" data-act="objsin" data-id="${esc(e.scope)}"><span class="obj-mono obj-emp">${esc(e.name)}</span> ${n} ${n===1?/*tr*/"tarea":/*tr*/"tareas"} sin objetivo →</button>`;}).join("");
  const grupos=emps.map(e=>objAgrupar(objArr(e.cambios).map(c=>Object.assign({},c,{_scope:e.scope}))).map(g=>[e,g]));
  const primeros=[].concat(...grupos.map(gs=>gs.slice(0,3))), resto=[].concat(...grupos.map(gs=>gs.slice(3)));
  const orden=(x,y)=>String(y[1].at).localeCompare(String(x[1].at));
  primeros.sort(orden); resto.sort(orden);
  const linea=([e,c])=>`<li><span class="obj-mono">${esc(objDia(c.at))}</span><span class="obj-ct"><span class="obj-mono obj-emp">${esc(e.name)}</span> <span class="obj-mono obj-orig">${esc(objOrigen(c.origen))}</span><b>${esc(objY(c.titles))}</b> · ${esc(c.motivo||c.cambio||"")}${objQuienSi(c,e.scope)}</span></li>`;
  if(!sin&&!primeros.length) return "";
  return `<section class="obj-registro" aria-label="Cambios">${sin?`<div class="obj-sinobjs">${sin}</div>`:""}
    ${primeros.length?`<div class="obj-cambios"><h2>Cambió en 7 días</h2><ol>${primeros.map(linea).join("")}</ol>${resto.length?`<details data-fold="${fk}"${openFolds.has(fk)?" open":""}><summary class="obj-mono">+ ${resto.length} ${resto.length===1?/*tr*/"cambio":/*tr*/"cambios"} más</summary><ol>${resto.map(linea).join("")}</ol></details>`:""}</div>`:""}</section>`;
}
function objPropuesto(e,p){
  const ex=p.experiment&&typeof p.experiment==="object"?p.experiment:null;
  const ficha=ex?[[/*tr*/"hipótesis",/*id*/"hipotesis"],[/*tr*/"umbral",/*id*/"umbral"],[/*tr*/"plazo",/*id*/"plazo"]].filter(([,k])=>ex[k]).map(([n,k])=>`${n} ${esc(ex[k])}`).join(" · "):"sin experimento";
  const sirve=objArr(p.sirveA)[0];
  const ocupado=objDec===p.id?" disabled":"";
  const acc=objDesc===p.id
    ?`<div class="obj-desc"><label class="obj-mono" for="obj-motivo">Motivo (opcional)</label><input id="obj-motivo" type="text" maxlength="300" autocomplete="off"><button class="btn" type="button" data-act="objdescok" data-id="${esc(p.id)}"${ocupado}>Descartar</button><button class="btn" type="button" data-act="objdescno">Cancelar</button></div>`
    :`<div class="obj-acc"><button class="btn pri" type="button" data-act="objaceptar" data-id="${esc(p.id)}"${ocupado}>Aceptar</button><button class="btn" type="button" data-act="objdescartar" data-id="${esc(p.id)}"${ocupado}>Descartar</button></div>`;
  return `<li class="obj-prop"><div class="obj-pt"><span class="obj-mono">${esc(e.name)} · ${esc(OBJ_HZ[p.horizon]||p.horizon||"")}</span> ${esc(p.title)}</div>
    <div class="obj-mono obj-pex">${ficha}</div>${sirve?/*tr*/`<div class="obj-mono obj-tenue">sirve a ${esc(sirve.title)}</div>`:""}${acc}</li>`;
}
function viewObjetivos(){
  let html=`<div class="obj">`;
  if(!OBJ){
    if(!objPide&&!objErr&&!objSinSesion) cargarObjetivos();
    html+=objErr?`<p class="obj-error">No se han podido cargar los objetivos. <button class="btn sm" type="button" data-act="objreintentar">Reintentar</button></p>`:`<div class="loading local">Cargando…</div>`;
  }else{
    const emp=OBJ.editable?OBJ.empresas.filter(e=>e.hayObjetivos||objArr(e.propuestos).length):OBJ.empresas, foco=emp.filter(e=>e.enFoco), fuera=emp.filter(e=>!e.enFoco);
    const props=[];emp.forEach(e=>objArr(e.propuestos).forEach(p=>props.push([e,p])));
    const entrar=objEntrar; objEntrar=false;
    let k=0;
    if(objErr) html+=`<p class="obj-error">No se ha podido actualizar. <button class="btn sm" type="button" data-act="objreintentar">Reintentar</button></p>`;
    /* Lo que espera a algo, también en la superficie: una línea por falla (2 como mucho) que baja a su estrato. */
    const fallas=[], vistas=new Set();
    foco.forEach(e=>[e.ahora].concat(objArr(e.despues),[e.mes,e.destino]).forEach(o=>{if(o&&objArr(o.bloqueadoPor).length&&!vistas.has(o.id)){vistas.add(o.id);fallas.push([e,o]);}}));
    const fLinea=([e,o])=>/*tr*/`<button class="obj-aviso obj-falla-av obj-mono" type="button" data-act="objfalla" data-id="${esc(o.id)}">${esc(e.name)} · ${esc(o.short||o.title)} espera a ${esc(objY(objArr(o.bloqueadoPor).map(b=>String(b.title||b.id))))} ↓</button>`;
    const avisos=fallas.slice(0,2).map(fLinea).join("")+(fallas.length>2?`<button class="obj-aviso obj-mono" type="button" data-act="objfalla" data-id="${esc(fallas[2][1].id)}">+ ${fallas.length-2} más</button>`:"")
      +(props.length?`<button class="obj-aviso obj-mono" type="button" data-act="objprop">${props.length} ${props.length===1?/*tr*/"propuesto espera":/*tr*/"propuestos esperan"} tu decisión ↓</button>`:"");
    if(avisos) html+=`<div class="obj-avisos${entrar?objEmerge(null,k++):""}">${avisos}</div>`;
    html+=foco.length?`<div class="obj-terreno n${Math.min(foco.length,2)}">${foco.map(e=>{const i=k++;return objColumna(e,i,entrar&&i<3);}).join("")}</div>`:OBJ.editable?"":`<p class="obj-vacio">${esc(txt("sinFoco"))}</p>`;
    html+=objRegistro(foco);
    if(props.length) html+=`<section class="obj-props" id="obj-prop" aria-label="Propuestos"><h2>Propuestos</h2><ul>${props.map(([e,p])=>objPropuesto(e,p)).join("")}</ul></section>`;
    if(fuera.length) html+=`<details class="obj-fuera" data-fold="obj-fuera"${openFolds.has("obj-fuera")?" open":""}><summary><span>Fuera de foco: ${fuera.map(e=>esc(e.name)).join(", ")}</span><span class="obj-mono">ver ↓</span></summary><div class="obj-terreno n${Math.min(fuera.length,2)}">${fuera.map(e=>objColumna(e,0,false)).join("")}</div>${objRegistro(fuera,"obj-cambios-fuera")}</details>`;
    objNuevos.clear();
  }
  const pie=ext().pie;
  if(pie) html+=pie({esc,abiertos:openFolds,icono:statusIcon})||"";
  return html+`</div>`;
}
function objTocar(a,e){
  const id=a.dataset.id; objOpen=objOpen===id?null:id; pintarObjetivos();
  const n=[...document.querySelectorAll('[data-act="objabrir"]')].find(x=>x.dataset.id===id); if(n&&e&&!e.detail) n.focus({preventScroll:true});
}
async function objDecidir(id,accion,motivo){
  let p=null; (OBJ?OBJ.empresas:[]).forEach(e=>objArr(e.propuestos).forEach(x=>{if(x.id===id)p=x;}));
  if(!p||objDec) return;
  objDec=id; pintarObjetivos();
  try{
    const r=await apiSeguro(`/api/objetivos/${encodeURIComponent(id)}/decidir`,{cuerpo:{if_version:p.version,accion:accion,motivo:motivo||""},etiqueta:accion==="aceptar"?"Objetivo aceptado":"Objetivo descartado"});
    objDesc=null; toast(r===null?"Guardado: se enviará al volver la conexión":accion==="aceptar"?"Aceptado: ya es un objetivo activo":"Descartado");
  }catch(e){
    if(e&&e.status===409) toast("Cambió mientras decidías: se ha recargado, repásalo");
    else if(e&&e.status!==0) toast("No se ha guardado: "+(e.message||"error"));
    else toast("Sin conexión con el PC: no se ha guardado");
  }finally{ objDec=null; }
  await cargarObjetivos();
}


const EDITOR = (function () {
  const S = { datos: null, error: "", aviso: "", fallos: new Map(), ocupado: false, huella: "", ultimo: 0, borradores: {}, alta: null, renombrando: null, abierto: null, horizonte: {}, pidiendo: null };
  const nodo = h("div", { class: "obj-editar" });
  const ESTADOS = { done: "Hecha", running: "En marcha", "blocked-question": "Te pregunta", frontier: "Lista", pending: "Pendiente", failed: "Falló" };
  const HZ = { destino: "Destino", mes: "Mes", semana: "Semana", dia: "Día" };
  const DEBAJO = { destino: /*id*/"mes", mes: /*id*/"semana", semana: /*id*/"dia" };
  const PIDE = { destino: "Destino del proyecto", mes: "Objetivo del mes", semana: "Objetivo de la semana", dia: "Objetivo del día" };

  // Devuelve "" si se guardó; si no, lo que hay que decirle a la persona (donde esté mirando).
  async function pedir(metodo, ruta, cuerpo) {
    if (S.ocupado) return "Aún se está guardando lo anterior. Vuelve a intentarlo.";
    S.ocupado = true; S.aviso = "";
    let fallo = "";
    try { S.datos = await api(ruta, { metodo, cuerpo }); S.ultimo = Date.now(); await BandejaExt.recargarTareas(); cargarObjetivos(); }
    catch (e) { fallo = e.status === 0 ? "Sin conexión con tu ordenador. No se ha guardado." : e.status === 409 ? "Cambió mientras tanto. Vuelve a intentarlo." : `No se ha guardado. ${(e.body && e.body.detalle) || ""}`.trim(); }
    S.ocupado = false;
    S.aviso = fallo;
    if (fallo) await cargar();
    pintar();
    return fallo;
  }

  function cargar() {
    if (!S.pidiendo) {
      S.ultimo = Date.now();
      S.pidiendo = api("/api/arbol").then((d) => { S.datos = d; S.error = ""; })
        .catch((e) => { S.error = e.status === 0 ? "Sin conexión con tu ordenador." : "No se pudieron cargar los objetivos."; })
        .finally(() => {
          S.pidiendo = null;
          const huella = JSON.stringify([S.datos, S.error]);
          if (nodo.isConnected && huella !== S.huella && !escribiendo()) { S.huella = huella; pintar(); }
        });
    }
    return S.pidiendo;
  }
  const escribiendo = () => S.renombrando || nodo.contains(document.activeElement) && /INPUT|SELECT/.test(document.activeElement.tagName);

  // Si no se guarda, el desplegable vuelve a lo que de verdad hay: no puede enseñar algo que no está.
  function selector(p, t, alAcabar) {
    const activos = p.objetivos.filter((o) => o.status === "activo");
    const actual = p.objetivos.find((o) => o.id === t.goal);
    const opciones = actual && !activos.includes(actual) ? [...activos, actual] : activos;
    return h("select", { class: "obj-sel", "aria-label": `Objetivo de ${t.title}`, onchange: async (ev) => {
      const lista = ev.target;
      const fallo = await pedir("PUT", `/api/arbol-tarea/${encodeURIComponent(t.id)}`, { goal: lista.value || null });
      if (fallo) lista.value = actual ? actual.id : "";
      if (alAcabar) alAcabar(fallo);
    } },
      h("option", { value: "" }, "Sin objetivo"),
      opciones.map((o) => h("option", { value: o.id, selected: o.id === t.goal }, `${HZ[o.horizon]}: ${o.title}`)));
  }

  function tarea(p, t) {
    return h("div", { class: `obj-tarea${t.status === "done" ? " hecha" : ""}` },
      h("button", { class: "obj-abrir", type: "button", onclick: () => BandejaExt.abrirTarea(t.id) }, h("span", {}, t.title), h("small", {}, ESTADOS[t.status] || t.status)),
      selector(p, t));
  }

  function alta(p, horizonte, padre, texto) {
    const clave = `${p.id}|${horizonte}|${padre || ""}`;
    const campo = h("input", { class: "obj-in", type: "text", maxlength: "120", placeholder: texto, "aria-label": `${texto} en ${p.nombre}`, value: S.borradores[clave] || "", oninput: (ev) => { S.borradores[clave] = ev.target.value; } });
    return h("form", { class: "obj-alta", onsubmit: async (ev) => {
      ev.preventDefault();
      const title = campo.value.trim();
      if (!title) return;
      document.activeElement.blur();
      delete S.borradores[clave];
      if (await pedir("POST", "/api/arbol", { scope: p.id, title, horizon: horizonte, parent: padre })) { S.borradores[clave] = title; pintar(); }
      else { S.alta = null; pintar(); }
    } }, campo, h("button", { class: "btn", type: "submit" }, "Añadir"));
  }

  function renombrar(o) {
    const campo = h("input", { class: "obj-in", type: "text", maxlength: "120", "aria-label": `Nuevo título: ${o.title}`, value: o.title });
    return h("form", { class: "obj-alta", onsubmit: async (ev) => {
      ev.preventDefault();
      const title = campo.value.trim();
      if (!title) return;
      S.renombrando = null;
      await pedir("PATCH", `/api/arbol/${encodeURIComponent(o.id)}`, { if_version: o.version, title });
    } }, campo, h("button", { class: "btn", type: "submit" }, "Guardar"),
      h("button", { class: "btn", type: "button", onclick: () => { S.renombrando = null; pintar(); } }, "Cancelar"));
  }

  function objetivo(p, o) {
    const logrado = o.status === "logrado";
    const b = (texto, status) => h("button", { class: "btn sm", type: "button", "aria-label": `${texto}: ${o.title}`, onclick: () => pedir("PATCH", `/api/arbol/${o.id}`, { if_version: o.version, status }) }, texto);
    const debajo = DEBAJO[o.horizon];
    const mas = debajo === "mes" ? "+ Mes" : debajo === "semana" ? "+ Semana" : "+ Día";
    return h("div", { class: `obj-o ${o.horizon}${logrado ? " logrado" : ""}` },
      S.renombrando === o.id ? renombrar(o) : h("div", { class: "obj-cab" },
        h("span", { class: "tag" }, HZ[o.horizon]),
        h("b", {}, o.title),
        h("span", { class: "obj-n" }, logrado ? "Logrado" : `${o.hechas}/${o.total}`)),
      o.total ? h("div", { class: "obj-barra" }, h("i", { style: `width:${Math.round((o.hechas / o.total) * 100)}%` })) : null,
      o.tareas.map((t) => tarea(p, t)),
      h("div", { class: "obj-botones" },
        logrado ? b("Reabrir", "activo") : [b("Logrado", "logrado"), b("Quitar", "abandonado")],
        logrado ? null : h("button", { class: "btn sm", type: "button", "aria-label": `Cambiar: ${o.title}`, onclick: () => { S.renombrando = o.id; pintar(); } }, "Cambiar"),
        !logrado && debajo && S.alta !== o.id ? h("button", { class: "btn sm", type: "button", onclick: () => { S.alta = o.id; pintar(); } }, mas) : null),
      p.objetivos.filter((x) => x.parent === o.id).map((x) => objetivo(p, x)),
      S.alta === o.id && debajo ? alta(p, debajo, o.id, PIDE[debajo]) : null);
  }

  function proyecto(p) {
    const raices = p.objetivos.filter((o) => !o.parent);
    const hz = S.horizonte[p.id] || /*id*/"mes";
    const cual = h("select", { class: "obj-sel obj-hz", "aria-label": `De qué plazo es el objetivo nuevo en ${p.nombre}`, onchange: (ev) => { S.horizonte[p.id] = ev.target.value; ev.target.blur(); pintar(); } },
      Object.entries(HZ).map(([k, v]) => h("option", { value: k, selected: k === hz }, v)));
    return h("section", { class: "obj-p" },
      h("h3", {}, punto(p.color), p.nombre),
      raices.map((o) => objetivo(p, o)),
      h("div", { class: "obj-nuevo" }, cual, alta(p, hz, null, PIDE[hz])),
      p.sinObjetivo.length ? h("details", { class: "obj-sueltas", open: S.abierto === p.id, ontoggle: (ev) => { if (ev.target.open) S.abierto = p.id; else if (S.abierto === p.id) S.abierto = null; } },
        h("summary", {}, `Sin objetivo (${p.sinObjetivo.length})`), p.sinObjetivo.map((t) => tarea(p, t))) : null);
  }

  function pintar() {
    if (!S.datos) { poner(nodo, h("div", { class: S.error ? "empty" : "loading" }, S.error || "Cargando…")); return; }
    poner(nodo,
      h("h2", {}, "Todos los objetivos"),
      S.aviso ? h("p", { class: "obj-alerta", role: "alert" }, S.aviso) : null,
      S.datos.proyectos.length ? S.datos.proyectos.map(proyecto) : h("p", { class: "empty" }, "Añade un proyecto y aquí podrás ponerle objetivos."));
  }

  // La ficha ya trae una fila «Objetivo» de solo lectura: con el desplegable delante, sobra.
  function sinRepetir(caja) {
    requestAnimationFrame(() => {
      const ficha = caja.closest(".sheet");
      for (const k of ficha ? ficha.querySelectorAll(".props > .k") : []) {
        if (k.textContent === /*tr*/"Objetivo") { k.hidden = true; k.nextElementSibling.hidden = true; }
      }
    });
  }

  // En la ficha de una tarea: de qué objetivo cuelga. Se rellena al llegar los datos; sin objetivos, no sale.
  BandejaExt.tarea({ panel(t) {
    if (ext().soloVista) return null;
    const caja = h("div", { class: "obj-ficha" });
    const rellenar = () => {
      const p = S.datos && S.datos.proyectos.find((x) => x.id === t.scope);
      if (!p || !p.objetivos.length) return;
      const viva = p.objetivos.flatMap((o) => o.tareas).concat(p.sinObjetivo).find((x) => x.id === t.id);
      const fallo = S.fallos.get(t.id);
      // El fallo se recuerda: la ficha se repinta sola y el aviso no puede irse con ella.
      const alAcabar = (f) => { if (f) S.fallos.set(t.id, f); else S.fallos.delete(t.id); rellenar(); };
      poner(caja, h("label", {}, h("span", {}, "Cuelga del objetivo"), selector(p, { id: t.id, title: t.title, goal: viva ? viva.goal : t.goal }, alAcabar)),
        fallo ? h("p", { class: "obj-alerta", role: "alert" }, fallo) : null);
      sinRepetir(caja);
    };
    if (S.datos && Date.now() - S.ultimo < 10000) rellenar(); else cargar().then(rellenar);
    return caja;
  } });

  setInterval(() => { if (nodo.isConnected && !document.hidden && !S.ocupado && Date.now() - S.ultimo >= 15000) cargar(); }, 1000);
  return { nodo, abrir() { S.huella = ""; pintar(); cargar(); }, cargar };
})();

/* ---------- La vista ---------- */
const nodoO = document.createElement("div");
nodoO.className = "ext-objetivos";
function pintarObjetivos() {
  if (!nodoO.isConnected) return;
  const ant = document.activeElement && nodoO.contains(document.activeElement) ? document.activeElement : null;
  const dato = ant && ant.dataset ? { act: ant.dataset.act, id: ant.dataset.id } : null;
  const motivo = $("#obj-motivo", nodoO), texto = motivo ? motivo.value : null; // lo que se escribía al descartar sobrevive al repintado
  const enEditor = ant && EDITOR.nodo.contains(ant);
  nodoO.innerHTML = viewObjetivos();
  if (OBJ && OBJ.editable) { $(".obj", nodoO).append(EDITOR.nodo); if (enEditor) ant.focus({ preventScroll: true }); }
  const m2 = $("#obj-motivo", nodoO); if (m2 && texto) m2.value = texto;
  if (dato && dato.act) { const n = [...nodoO.querySelectorAll("[data-act]")].find((x) => x.dataset.act === dato.act && x.dataset.id === dato.id); if (n) n.focus({ preventScroll: true }); }
}
function irATareasDe(id) { if (window.SBT && SBT.abrirEmpresa) SBT.abrirEmpresa(id, /*id*/"tareas"); }
nodoO.addEventListener("click", (e) => {
  const a = e.target.closest("[data-act]"); if (!a) return;
  const act = a.dataset.act, id = a.dataset.id;
  if (act === "objabrir") { objTocar(a, e); return; }
  if (act === "objreintentar") { objErr = false; cargarObjetivos(); pintarObjetivos(); return; }
  if (act === "objfalla") { const n = [...nodoO.querySelectorAll('[data-act="objabrir"]')].find((x) => x.dataset.id === id); if (n) { n.scrollIntoView({ behavior: "smooth", block: "center" }); n.focus({ preventScroll: true }); } return; }
  if (act === "objprop") { const s = $("#obj-prop", nodoO); if (s) s.scrollIntoView({ behavior: "smooth", block: "start" }); return; }
  if (act === "objsin") { irATareasDe(id); return; }
  if (act === "objaceptar") { objDecidir(id, "aceptar"); return; }
  if (act === "objdescartar") { objDesc = id; pintarObjetivos(); const x = $("#obj-motivo", nodoO); if (x) x.focus(); return; }
  if (act === "objdescno") { objDesc = null; pintarObjetivos(); return; }
  if (act === "objdescok") { const x = $("#obj-motivo", nodoO); objDecidir(id, "descartar", x ? x.value.trim() : ""); }
});
nodoO.addEventListener("keydown", (e) => {
  if ((e.key === "Enter" || e.key === " ") && e.target.dataset && e.target.dataset.act === "objabrir") { e.preventDefault(); objTocar(e.target, null); }
});
// Los `<details>` plegables recuerdan si estaban abiertos (la misma clave que el tablero).
nodoO.addEventListener("toggle", (e) => {
  const d = e.target;
  if (d && d.dataset && d.dataset.fold) { d.open ? openFolds.add(d.dataset.fold) : openFolds.delete(d.dataset.fold); lsSet("sl2-folds", [...openFolds].join("|")); }
}, true);

// Lo que cambia en el tablero (una tarea hecha, un objetivo nuevo) vuelve a pedir el árbol.
const AFECTAN = ["goals", "tasks", "scopes", "config"];
window.SBObjetivos = { repintar: pintarObjetivos };
BandejaExt.vista("objetivos", {
  montar(donde) {
    if (!donde) return;
    donde.replaceWith(nodoO);
    if (ext().alAbrir) ext().alAbrir();
    pintarObjetivos();
    if (OBJ && OBJ.editable) EDITOR.abrir();
    if (!OBJ && !objPide && !objErr && !objSinSesion && dentro()) cargarObjetivos();
  },
  alAbrir() { objEntrar = true; objOpen = null; },
  cambios(lista) { if (Array.isArray(lista) && ext().cambios) ext().cambios(lista);
    if (nodoO.isConnected && Array.isArray(lista) && lista.some(([c]) => AFECTAN.includes(c))) { cargarObjetivos(); if (OBJ && OBJ.editable) EDITOR.cargar(); } },
  refrescar() { if (nodoO.isConnected && dentro()) cargarObjetivos(); },
});
})();
