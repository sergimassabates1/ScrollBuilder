(function(){
"use strict";
/* Navegación: los tres destinos fijos (Mazo, Chat, En directo), «Más» (un buscador con todas las demás vistas: hoja
   desde abajo en el móvil, paleta centrada en el escritorio), las vistas que cada persona fija en la barra lateral, la medición de cuántas veces se abre cada vista y el aviso de teclado
   abierto. Sin datos propios: tablero.js le pasa lo que sabe (vistas, insignias, vista actual) y pinta lo que
   devuelve. Las funciones de pintar son puras (reciben `esc`) para poder probarlas sin navegador. */
const SBN=window.SBN||null;

/* ---------- Qué vistas van en la barra y cómo se agrupa «Más» ---------- */
/* Los destinos fijos, en este orden. Si la bandeja no trae el Mazo (una extensión que no lo registra), el primero
   es Scroll Builder: la barra nunca se queda con un hueco ni con un destino que no abre nada. */
const DESTINOS=[["cartas","Feed"],["chat","Chat"],["directo","En directo"]];
const DESTINO_SIN_MAZO=["bandeja","Bandeja"];
/* En el móvil la barra es siempre Feed, Chat, micrófono, En directo y Más, también con la sencilla guardada. La sencilla
   (`modo.simple`) es del ordenador: Feed, Proyectos, Chat y Reuniones. «Proyectos» es la vista `proyectos` y, mientras no la haya, Objetivos. Sin la vista `reunion`, su sitio es de
   Demos, y sin ninguna de las dos, de Chat. Sin el Feed o sin Objetivos no hay barra sencilla: ni se ofrece ni se aplica. */
const PROYECTOS=[/*id*/"proyectos",/*id*/"objetivos"];
const proyectos=ids=>PROYECTOS.find(id=>ids.has(id));
const haySencilla=ids=>ids.has("cartas")&&!!proyectos(ids);
/* «Más»: arriba lo de cada día (y lo que no esté en la barra); debajo, «Avanzado», con todo lo demás en este orden. Lo que la
   lista no nombra (una vista de extensión o un plugin) va al final de «Avanzado»: ninguna se pierde. */
const PRINCIPAL="Más", AVANZADO="Avanzado", PLUGINS="Plugins";
/* En el móvil, arriba de «Más» y en grande. */
const PRIORIDAD=new Set([/*id*/"proyectos",/*id*/"objetivos",/*id*/"reunion"]);
const ORDEN_AVANZADO=["directo","todas","ajustes:modelos","ajustes:permisos","consumo","autonomia","reportes","terminal","integraciones","aprendizajes","personas","entregables","finanzas"];
/* Trozos de Ajustes con su propia entrada en «Avanzado»: no son vistas, abren Ajustes por ese sitio. */
const ATAJOS=[["ajustes:modelos","Modelos"],["ajustes:permisos","Permisos"]];
/* La nota fija bajo una entrada: el servidor impone que la terminal solo se abra por Tailscale; aquí solo se dice. */
const NOTAS={terminal:"La terminal solo se abre por Tailscale"};

/* `vistas`: [[id,nombre],…] de la bandeja. Devuelve los destinos de la barra ya resueltos y las vistas que van a «Más». */
/* `espacio` (espacios.js): su barra sustituye a los destinos fijos; lo demás, también ellos, queda en «Más».
   `modo`: {simple, movil}; sin él, la barra de siempre. */
function distribuir(vistas,ocultas,espacio,modo){
  const m=modo||{}, ids=new Set(vistas.map(v=>v[0])), ocultasSet=ocultas||new Set();
  const nombre=id=>(vistas.find(v=>v[0]===id)||[id,id])[1];
  const sinMazo=ids.has("cartas")?null:DESTINO_SIN_MAZO, proy=proyectos(ids), puede=haySencilla(ids);
  const suya=espacio?espacio.barra.filter(b=>ids.has(b[0])):[];
  const chat=ids.has("chat")?["chat",nombre("chat")]:null;
  const cuarto=ids.has("reunion")?["reunion","Reuniones"]:ids.has("demo")?["demo",nombre("demo")]:chat;
  const sencilla=puede?[["cartas",nombre("cartas")],[proy,"Proyectos"],cuarto===chat?null:chat,cuarto].filter(Boolean):null;
  const siempre=[...(sinMazo?[sinMazo]:[]),...DESTINOS.filter(d=>ids.has(d[0])).map(([id])=>[id,nombre(id)])];
  const barra=suya.length?suya:m.simple&&puede&&!m.movil?sencilla:siempre;
  const enBarra=new Set(barra.map(b=>b[0]));
  /* Con «Proyectos», «Objetivos» es lo mismo: no sale dos veces. */
  const repetida=id=>id===/*id*/"objetivos"&&ids.has(/*id*/"proyectos");
  const resto=vistas.filter(v=>!enBarra.has(v[0])&&!ocultasSet.has(v[0])&&!repetida(v[0]));
  const etiqueta=v=>v[0]===proy?[v[0],"Proyectos"]:v[0]==="reunion"?[v[0],"Reuniones"]:v;
  const principal=["cartas",proy,"chat","reunion","demo","ajustes"].map(id=>resto.find(v=>v[0]===id)).filter(Boolean);
  const sitio=v=>{const i=ORDEN_AVANZADO.indexOf(v[0]);return i<0?ORDEN_AVANZADO.length:i;};
  const avanzado=resto.filter(v=>!principal.includes(v)).concat(ids.has("ajustes")?ATAJOS:[]).sort((a,b)=>sitio(a)-sitio(b));
  const grupos=[];
  if(principal.length) grupos.push({titulo:PRINCIPAL,vistas:principal.map(etiqueta)});
  /* El gestor y cada plugin instalado, juntos, al final. */
  const gestor=avanzado.filter(v=>v[0]==="plugins"), suyos=avanzado.filter(v=>v[0].startsWith("p-"));
  const plugins=[...gestor,...suyos], tecnico=avanzado.filter(v=>!plugins.includes(v));
  if(tecnico.length) grupos.push({titulo:AVANZADO,vistas:tecnico});
  if(plugins.length) grupos.push({titulo:PLUGINS,vistas:plugins});
  return {barra,grupos,enMas:new Set(resto.map(v=>v[0])),sencilla:puede};
}

/* ---------- El buscador de «Más» ---------- */
const llano=s=>String(s==null?"":s).normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase().trim();
/* Con texto, una sola lista: primero lo que empieza así, luego una palabra que empieza así, luego lo que lo contiene
   (nombre o grupo). Los grupos `soloBuscar` (los destinos de la barra) no salen sin texto. */
function filtrar(grupos,q){
  const t=llano(q);
  if(!t) return grupos.filter(g=>!g.soloBuscar);
  const filas=[];
  grupos.forEach(g=>g.vistas.forEach(v=>{
    const n=llano(v.nombre), r=n.startsWith(t)?0:n.split(/\s+/).some(p=>p.startsWith(t))?1:n.includes(t)?2:llano(g.titulo).includes(t)||llano(v.id).includes(t)?3:-1;
    if(r>=0) filas.push({r,i:filas.length,v});
  }));
  filas.sort((a,b)=>a.r-b.r||a.i-b.i);
  return filas.length?[{titulo:"Resultados",vistas:filas.map(f=>f.v)}]:[];
}

/* ---------- Vistas fijadas en la barra lateral ---------- */
/* Cada dispositivo guarda las suyas: `orden` (las que fijó la persona) y `quitadas` (las que una extensión trae fijadas
   de serie, `Vista(fijada=True)`, y la persona quitó). Una clave es el id de una vista o `empresa:<id>`. */
const FIJAS_K="sb-fijadas";
const fijas={
  leer(){let d=null;try{d=JSON.parse(lsGet(FIJAS_K)||"null");}catch(e){}
    const l=x=>Array.isArray(x)?x.filter(k=>typeof k==="string"&&k):[];return {orden:l(d&&d.orden),quitadas:l(d&&d.quitadas)};},
  /* `deSerie`: ids que las extensiones traen fijados. `existe(clave)`: una vista que ya no está no deja hueco. */
  lista(deSerie,existe){const d=this.leer();return [...new Set([...deSerie.filter(k=>!d.quitadas.includes(k)&&!d.orden.includes(k)),...d.orden])].filter(existe);},
  cambiar(clave,fijar){const d=this.leer();
    d.orden=d.orden.filter(k=>k!==clave);d.quitadas=d.quitadas.filter(k=>k!==clave);
    if(fijar) d.orden.push(clave); else d.quitadas.push(clave);
    lsSet(FIJAS_K,JSON.stringify(d));}
};

/* Iconos de trazo (interior del SVG de 14 por 14) de las vistas de extensión que no traen uno propio: en la hoja «Más» una fila
   se reconoce por su icono, y el genérico (cuadrado con un punto) se repetiría diez veces. */
const T='fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"';
const ICONOS={
  "ajustes:modelos":`<rect x="3.6" y="3.6" width="6.8" height="6.8" rx="1.4" ${T}/><path d="M5.6 1.6v2M8.4 1.6v2M5.6 10.4v2M8.4 10.4v2M1.6 5.6h2M1.6 8.4h2M10.4 5.6h2M10.4 8.4h2" ${T}/>`,
  "ajustes:permisos":`<path d="M7 1.8l4.4 1.6v3.4c0 2.6-1.8 4.5-4.4 5.4-2.6-.9-4.4-2.8-4.4-5.4V3.4z" ${T}/>`,
  plugins:`<path d="M5.2 3.2a1.4 1.4 0 0 1 2.8 0h2.6v2.7a1.4 1.4 0 0 1 0 2.8v3.1H8a1.4 1.4 0 0 0-2.8 0H2.4V8.7a1.4 1.4 0 0 0 0-2.8V3.2z" ${T}/>`,
  autonomia:`<circle cx="7" cy="7.5" r="5" ${T}/><path d="M7 7.5l2.4-2.6" ${T}/>`,
  personas:`<circle cx="5.2" cy="5" r="2" ${T}/><path d="M1.8 11.5c.5-2 1.7-3 3.4-3s2.9 1 3.4 3M9.4 3.2a2 2 0 0 1 0 3.6M10.4 8.7c1 .4 1.6 1.4 1.9 2.8" ${T}/>`,
  aprendizajes:`<path d="M5 10.8h4M5.6 12.4h2.8M7 1.8a3.6 3.6 0 0 0-2 6.6v1.1h4V8.4A3.6 3.6 0 0 0 7 1.8z" ${T}/>`,
  finanzas:`<path d="M2.5 11.5V8.2M6 11.5V4.5M9.5 11.5V6.5M1.8 12.4h10.4" ${T}/>`,
  reunion:`<path d="M2 6v2M4.5 4v6M7 2.5v9M9.5 4.5v5M12 6v2" ${T}/>`,
  integraciones:`<path d="M5.6 8.4l2.8-2.8M4.3 7.2L3.2 8.3a2.1 2.1 0 0 0 3 3l1.1-1.1M9.7 6.8l1.1-1.1a2.1 2.1 0 0 0-3-3L6.7 3.8" ${T}/>`,
  demo:`<circle cx="7" cy="7" r="5.2" ${T}/><path d="M5.9 4.9l3 2.1-3 2.1z" ${T}/>`,
  terminal:`<rect x="1.8" y="2.8" width="10.4" height="8.4" rx="1.6" ${T}/><path d="M4.4 6l1.8 1.4L4.4 8.8M7.6 9h2.2" ${T}/>`
};
const icono=id=>ICONOS[id]||"";

/* ---------- Pintar ---------- */
const MAS_ICONO='<circle cx="3" cy="7" r="1.25" fill="currentColor"/><circle cx="7" cy="7" r="1.25" fill="currentColor"/><circle cx="11" cy="7" r="1.25" fill="currentColor"/>';
/* Salir de un espacio: siempre el mismo dibujo y siempre en el mismo sitio. */
const VOLVER=`<path d="M8.5 2.5h3v9h-3M2.5 7h6M5 4.5L2.5 7 5 9.5" ${T}/>`;
const svg=(interior)=>`<svg viewBox="0 0 14 14" aria-hidden="true" focusable="false">${interior}</svg>`;

/* `c`: {esc, destinos:[{id,nombre,icono,insignia,on}], masOn, masAbierta}. `icono` e `insignia` ya vienen como HTML
   seguro (los pinta tablero.js con sus filtros de siempre). */
function barraHtml(c){
  const esc=c.esc;
  const btn=d=>`<button class="bb-i${d.on?" on":""}" data-view="${esc(d.id)}" type="button"${d.on?' aria-current="page"':""}><span class="bb-ic">${d.icono}${d.insignia||""}</span><span class="bb-t">${esc(d.nombre)}</span></button>`;
  const mas=`<button class="bb-i bb-mas${c.masOn||c.masAbierta?" on":""}" data-act="mas" type="button" aria-haspopup="dialog" aria-expanded="${!!c.masAbierta}"><span class="bb-ic">${svg(MAS_ICONO)}${c.masInsignia||""}</span><span class="bb-t">Más</span></button>`;
  const volver=c.volver?`<button class="bb-i bb-volver" data-act="espaciosalir" type="button" aria-label="Volver a Scroll Builder"><span class="bb-ic">${svg(VOLVER)}</span><span class="bb-t">Volver</span></button>`:"";
  const items=c.destinos.map(btn).concat(mas);
  /* El micrófono no es un destino: va en el centro, con su hueco, y lo maneja barra.js. */
  if(c.mic) items.splice(Math.ceil(items.length/2),0,MIC);
  return `<nav class="bbar" aria-label="Navegación principal">${items.join("")}${volver}</nav>`;
}
const MIC_ICONO='<svg class="bb-mic-voz" viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/></svg>';
const MIC_BOTON=`<button class="bb-mic" data-micro type="button" aria-label="Pedir algo a Claude" aria-haspopup="dialog" aria-expanded="false">${MIC_ICONO}</button>`;
const MIC=`<span class="bb-hueco">${MIC_BOTON}</span>`;
/* En el ordenador sin la columna de proyectos: el mismo botón, suelto en la esquina del Feed. */
const MIC_SUELTO=`<div class="mic-suelto">${MIC_BOTON}</div>`;
const CHEVRON='<svg class="mf-ch" viewBox="0 0 14 14" aria-hidden="true" focusable="false"><path d="M5 3l4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const PIN='<svg viewBox="0 0 14 14" aria-hidden="true" focusable="false"><path d="M5 2h4M5.6 2v3.6L3.8 8h6.4L8.4 5.6V2M7 8v4" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
/* El pie de «Más» (sin búsqueda): la marca Beta, contar un fallo y la estrella. Enlaces sin más: la app no llama a GitHub. */
const REPO="https://github.com/sergimassabates1/scrollbuilder";
const PIE=`<p class="sb-pie"><span>Scroll Builder <span class="beta">Beta</span></span><a href="${REPO}/issues" target="_blank" rel="noopener noreferrer">Contar un fallo</a><a href="${REPO}" target="_blank" rel="noopener noreferrer">Dar una estrella en GitHub</a></p>`;
/* `c`: {esc, q, grupos:[{titulo, vistas:[{id,nombre,icono,insignia,on,empresa?,clave?,fija?}]}]}. Con `empresa`, la fila abre ese
   proyecto; con `clave`, lleva el botón de fijarla en la barra lateral (en el móvil no se ve: no hay barra lateral). */
function cuerpoHtml(c){
  const esc=c.esc;
  const fila=v=>{const nota=NOTAS[v.id];
    const abre=v.seccion?`data-act="ajsec" data-id="${esc(v.seccion)}"`:v.empresa?`data-act="goscope" data-id="${esc(v.empresa)}"`:`data-view="${esc(v.id)}"`;
    const pin=v.clave?`<button class="mas-pin${v.fija?" on":""}" data-act="fijar" data-id="${esc(v.clave)}" type="button" aria-pressed="${!!v.fija}" title="${v.fija?"Quitar de la barra":"Fijar en la barra"}" aria-label="${esc((v.fija?"Quitar de la barra: ":"Fijar en la barra: ")+v.nombre)}">${PIN}</button>`:"";
    return `<div class="mas-fl${!c.q&&PRIORIDAD.has(v.id)?" prio":""}"><button class="mas-fila${v.on?" on":""}" ${abre} type="button"${v.on?' aria-current="page"':""}><span class="mf-ic">${v.icono}</span><span class="mf-t">${esc(v.nombre)}${nota?`<small class="mf-nota">${esc(nota)}</small>`:""}</span>${v.insignia||""}${CHEVRON}</button>${pin}</div>`;};
  const grupos=filtrar(c.grupos,c.q);
  if(!grupos.length) return `<p class="mas-nada">Ninguna vista se llama así.</p>`;
  /* `directo`: el interruptor de la barra (true: Chat y En directo están en ella). null: aquí no se ofrece. */
  const interruptor=c.q||c.directo==null?"":`<button class="mas-sw" data-act="barradirecto" type="button" role="switch" aria-checked="${!!c.directo}"><span class="mf-t">Chat y En directo en la barra<small class="mf-nota">Lo demás pasa a «Más»</small></span><span class="mas-sw-p" aria-hidden="true"></span></button>`;
  const secciones=grupos.map(g=>`<section class="mas-grupo${g.titulo===AVANZADO?" mas-avanzado":""}" aria-label="${esc(g.titulo)}"><h3 class="mas-h${g.titulo===PRINCIPAL?" mas-h-oculto":""}">${esc(g.titulo)}</h3><div class="mas-filas">${g.vistas.map(fila).join("")}</div></section>`);
  /* El interruptor, justo debajo de lo de cada día (Chat, Demos, Ajustes). */
  secciones.splice(grupos.length&&grupos[0].titulo===PRINCIPAL?1:0,0,interruptor);
  return secciones.join("")+(c.q?"":PIE);
}
function masHtml(c){
  const esc=c.esc;
  return `<div class="mas-vela" data-act="masno"></div><div class="mas-hoja" role="dialog" aria-modal="true" aria-label="Buscar una vista" tabindex="-1"><div class="mas-cab"><input id="mas-q" class="mas-q" type="search" placeholder="Buscar una vista…" aria-label="Buscar una vista" autocomplete="off" spellcheck="false" value="${esc(c.q||"")}"><button class="mas-x" data-act="masno" type="button" aria-label="Cerrar"><svg viewBox="0 0 14 14" aria-hidden="true"><path d="M3.5 3.5l7 7M10.5 3.5l-7 7" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" fill="none"/></svg></button></div><div class="mas-cuerpo">${cuerpoHtml(c)}</div><div class="mas-pie" aria-hidden="true">↑↓ elegir · Intro abrir · la chincheta la deja en la barra · Ctrl K</div></div>`;
}

/* ---------- Teclado abierto ---------- */
/* Con el teclado, la barra propia se esconde (ocupa sitio que el cuadro del chat necesita y nadie navega escribiendo) y,
   en la app instalada a pantalla completa de Android, donde el teclado a veces no encoge la página, la app se acorta lo que él tapa (`--kb`). */
const CAMPO='input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]):not([type=range]):not([type=file]):not([type=color]),textarea,select,[contenteditable=""],[contenteditable="true"]';
function iniciarTeclado(){
  const raiz=document.documentElement; let t=0;
  const aplica=()=>{
    const f=document.activeElement, escribe=!!(f&&f.matches&&f.matches(CAMPO));
    raiz.classList.toggle("teclado",escribe);
    const vv=window.visualViewport;
    const kb=escribe&&vv?Math.max(0,Math.round(window.innerHeight-vv.height)):0;
    raiz.style.setProperty("--kb",kb>80?kb+"px":"0px"); /* por debajo de 80 px es una barra del navegador, no un teclado */
  };
  const luego=()=>{clearTimeout(t);t=setTimeout(aplica,60);};
  document.addEventListener("focusin",luego); document.addEventListener("focusout",luego);
  if(window.visualViewport) window.visualViewport.addEventListener("resize",luego);
}

/* ---------- Uso por vista ---------- */
/* Cada visita a una vista (id, desde dónde, cuánto rato visible) se apunta al salir de ella o al ocultarse la app y se manda a
   `POST /api/vistas/uso`. Va en una cola que sobrevive a cerrar la app y a quedarse sin red. Solo
   ids de vista: nada de lo que hay dentro. Un fallo al medir nunca estropea la navegación. */
const COLA_K="sb-vistas-uso", COLA_MAX=200, LOTE=50, ESPERA_MS=15000;
const lsGet=k=>{try{return localStorage.getItem(k);}catch(e){return null;}};
const lsSet=(k,v)=>{try{localStorage.setItem(k,v);}catch(e){}};
const uso={
  vista:null, origen:null, desde:0, acumulado:0, inicioIso:"", cola:[], timer:0, enviando:false, sinRuta:false,
  /* Reloj aparte para poder probar sin esperar. */
  ahora:()=>Date.now(),
  leer(){try{const l=JSON.parse(lsGet(COLA_K)||"[]");this.cola=Array.isArray(l)?l.filter(e=>e&&typeof e.vista==="string").slice(-COLA_MAX):[];}catch(e){this.cola=[];}},
  guardar(){lsSet(COLA_K,JSON.stringify(this.cola.slice(-COLA_MAX)));},
  visible:()=>document.visibilityState!=="hidden",
  /* Empieza una visita (si la app está a la vista); cierra la anterior. Tocar la vista en la que ya se está no abre otra. */
  abre(id,origen){
    if(typeof id!=="string"||!id) return;
    id=id.slice(0,40); /* el núcleo admite ids de hasta 40: un plugin de nombre largo no tira el lote */
    if(this.vista===id) return;
    this.cierra();
    this.vista=id; this.origen=origen||"interno"; this.acumulado=0; this.inicioIso=new Date(this.ahora()).toISOString();
    this.desde=this.visible()?this.ahora():0;
  },
  /* Termina la visita en curso y la deja en la cola (sin vista ni tiempo visible no hay nada que apuntar). */
  cierra(){
    if(!this.vista) return;
    if(this.desde) this.acumulado+=this.ahora()-this.desde;
    this.cola.push({vista:this.vista,origen:this.origen,dur_s:Math.round(this.acumulado/1000),at:this.inicioIso});
    this.vista=null; this.desde=0; this.acumulado=0;
    this.guardar(); this.programa();
  },
  programa(){ if(this.timer||this.sinRuta) return; this.timer=setTimeout(()=>{this.timer=0;this.envia();},ESPERA_MS); },
  async envia(){
    if(this.enviando||this.sinRuta||!this.cola.length||!SBN||!SBN.dentro||!SBN.dentro()) return;
    this.enviando=true;
    const lote=this.cola.slice(0,LOTE);
    try{
      await SBN.api("/api/vistas/uso",{metodo:"POST",cuerpo:{eventos:lote},seguir:true});
      this.cola.splice(0,lote.length); this.guardar();
    }catch(e){
      if(e&&(e.status===404||e.status===405)){ this.sinRuta=true; this.cola=[]; this.guardar(); } /* un núcleo sin esta ruta: no se insiste */
      else if(e&&e.status===400){ this.cola.splice(0,lote.length); this.guardar(); } /* lo que el servidor rechaza no mejorará */
    }finally{ this.enviando=false; }
    if(this.cola.length) this.programa();
  },
  /* La app se oculta: la visita en curso se cierra y se manda ya; al volver, la misma vista empieza otra visita («retorno»). */
  oculta(){
    const v=this.vista; this.cierra(); if(v) this.pendiente=v; this.envia();
  },
  vuelve(){
    if(this.pendiente&&!this.vista){const v=this.pendiente;this.pendiente=null;this.abre(v,"retorno");}
  },
  iniciar(){
    this.leer();
    document.addEventListener("visibilitychange",()=>{ if(document.visibilityState==="hidden") this.oculta(); else this.vuelve(); });
    window.addEventListener("pagehide",()=>this.oculta());
    if(this.cola.length) this.programa();
  }
};

window.SBNAV={DESTINOS,NOTAS,PIN,MAS_ICONO,VOLVER,MIC_ICONO,MIC_SUELTO,icono,distribuir,filtrar,fijas,barraHtml,masHtml,cuerpoHtml,iniciarTeclado,uso};
iniciarTeclado();
uso.iniciar();
})();
