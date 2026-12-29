(function(){
"use strict";
/* Lo de la barra sencilla que vive fuera del repintado: la publicación que la ofrece a quien ya usaba la de siempre
   (SB-650) y el micrófono del móvil (SB-617). El botón lo pinta nav-movil.js; aquí, lo que hace. */
const SBN=window.SBN;
if(!SBN||!window.SBT) return;
const h=SBN.h, raiz=document.documentElement;
const EN_CURSO=new Set(["running","queued"]);

/* ---------- La publicación: una sola, hasta que la persona elige ---------- */
let oferta=null;
const estrecho=matchMedia("(max-width:760px)");
function crearOferta(){
  const movil=estrecho.matches;
  const boton=(texto,simple,clase)=>h("button",{type:"button",class:clase,onclick:()=>window.SBT.ponerBarra(simple)},texto);
  const destinos=window.SBT.destinos(), conChat=destinos.includes(/*id*/"Chat");
  const sitios=destinos.map(n=>h("span",{},n)).concat(h("span",{},"Más"));
  const dibujo=h("i",{}); dibujo.innerHTML=window.SBNAV.MIC_ICONO; /* el mismo icono que el botón */
  if(movil) sitios.splice(Math.ceil(sitios.length/2),0,dibujo);
  const el=h("article",{class:"sb-oferta"},h("h2",{},"Hay una barra más sencilla"),
    h("p",{},movil?(conChat?"Lo de cada día a mano y un micrófono para pedir. Lo técnico pasa a «Más»: no se pierde nada.":"Lo de cada día a mano y un micrófono para pedir. Chat y lo técnico pasan a «Más»: no se pierde nada."):"Lo de cada día a mano y con su nombre. Chat se queda y lo técnico pasa a «Más»: no se pierde nada."),
    h("div",{class:"sb-oferta-barra","aria-hidden":"true"},...sitios),
    h("div",{class:"sb-oferta-b"},/* «Probar» ya se traduce como «Test» (conexiones, voz): aquí no se prueba si algo va, se prueba la barra. */
      boton(raiz.lang==="en"?"Try it":"Probar",true,"btn pri"),boton("Seguir como ahora",false,"btn")));
  el.dataset.de=firma();
  return el;
}
const firma=()=>`${estrecho.matches}|${window.SBT.destinos().join()}`;
function mirarOferta(){
  const toca=window.SBT.barra().ofrecer===true&&window.SBT.puedeSencilla();
  if(oferta&&(!toca||oferta.dataset.de!==firma())){oferta.remove();oferta=null;}
  if(!toca) return;
  const feed=[...document.querySelectorAll(".cj-feed")].find(f=>f.getClientRects().length);
  if(feed&&!(oferta&&oferta.parentElement===feed)) feed.prepend(oferta||(oferta=crearOferta()));
}
new MutationObserver(mirarOferta).observe(document.body,{subtree:true,childList:true});

/* ---------- El micrófono ---------- */
let hoja=null, linea=null, campo, voz, quien, chips, fallo, dice, abrirConv;
let proyecto=null, enviando=false, reloj=0, seguida=null, turno=0, abiertaEn=0, tecleado=false, apertura=0, sinVoz;
const K="sb-micro";
const leer=()=>{try{return JSON.parse(localStorage.getItem(K))||{};}catch(e){return {};}};
const guardar=x=>{try{localStorage.setItem(K,JSON.stringify({...leer(),...x}));}catch(e){}};
const sesionDe=p=>(leer().sesiones||{})[p]||null;
const nombreDe=p=>(window.SBT.proyectos().find(s=>s.id===p)||{nombre:"Sin proyecto"}).nombre;

/* ¿Se puede dictar ya? Lo último que dijo el PC (`lista`), recordado para que el toque grabe sin esperar. */
let vozLista=leer().voz;
async function mirarVoz(){
  try{ const d=await SBN.api("/api/voz/config"); if(typeof d.lista==="boolean"){vozLista=d.lista;guardar({voz:d.lista});} }catch(e){}
  return vozLista;
}
function ponerVoz(hay){ hoja.classList.toggle("sin-voz",!hay); sinVoz.hidden=hay; }
function activarVoz(){ ocultar(); if(window.SBAJ) window.SBAJ.ir("voz"); window.SBT.setView("ajustes"); }

/* El proyecto de lo que se está viendo: el de la pantalla de un proyecto, el de la publicación de arriba del Feed o el
   último al que se pidió. */
function loQueSeVe(){
  const vale=p=>p&&window.SBT.proyectos().some(s=>s.id===p)?p:null;
  const post=[...document.querySelectorAll(".cj-post")].find(p=>{const r=p.getBoundingClientRect();return r.height&&r.bottom>120;});
  const marca=post&&post.querySelector(".cj-post-av [data-scope]");
  return vale(window.SBT.proyectoVisto())||vale(marca&&marca.dataset.scope)||vale(leer().ultimo)||(window.SBT.proyectos()[0]||{id:""}).id;
}
function pintarProyectos(){
  quien.textContent=`Pides a: ${nombreDe(proyecto)}`;
  const todos=[...window.SBT.proyectos(),{id:"",nombre:"Sin proyecto"}];
  chips.replaceChildren(...todos.map(s=>h("button",{type:"button",class:"chip",role:"radio","aria-checked":String(s.id===proyecto),onclick:()=>{proyecto=s.id;pintarProyectos();}},s.nombre)));
  const on=chips.querySelector('[aria-checked="true"]'); if(on) chips.scrollLeft=on.offsetLeft-chips.offsetLeft-8;
}
function crear(){
  campo=h("textarea",{rows:"3",placeholder:"Dicta o escribe lo que quieres pedir","aria-label":"Mensaje para Claude"});
  voz=SBN.dictado(campo,()=>sesionDe(proyecto),{suelto:true,sinPregunta:true});
  const descartar=voz.caja.querySelector(".voz-x"); if(descartar) descartar.textContent="Descartar"; /* una sola ×: la de la hoja */
  sinVoz=h("p",{class:"mic-sinvoz",hidden:true},h("span",{},"Para dictar, activa la voz"),h("button",{type:"button",class:"btn sm",onclick:activarVoz},"Activar"));
  quien=h("div",{class:"mic-a",role:"status",tabindex:"-1"});
  chips=h("div",{class:"mic-proys",role:"radiogroup","aria-label":"A qué proyecto se pide"});
  fallo=h("p",{class:"mic-fallo",role:"alert",hidden:true});
  hoja=h("div",{class:"mic-hoja",role:"dialog","aria-label":"Pedir algo a Claude"},
    h("div",{class:"mic-cab"},quien,h("button",{type:"button",class:"mic-x","aria-label":"Cerrar",onclick:cerrar},"×")),
    chips,voz.caja,sinVoz,fallo,h("button",{type:"button",class:"btn pri mic-enviar",onclick:enviar},"Enviar"));
  dice=h("div",{class:"mic-dice",role:"status"});
  abrirConv=h("button",{type:"button",class:"btn sm",onclick:()=>window.BandejaExt.abrirSesion(seguida)},"Conversación ›");
  linea=h("div",{class:"mic-linea"},dice,abrirConv,h("button",{type:"button",class:"mic-x","aria-label":"Quitar el aviso",onclick:()=>decir(null)},"×"));
  document.body.append(hoja,linea);
  campo.addEventListener("input",e=>{ if(e.isTrusted) tecleado=true; });
  /* El contenido deja hueco a la línea con su alto de verdad. Escondida (hoja abierta, teclado) mide 0: no cuenta. */
  if(typeof ResizeObserver==="function") new ResizeObserver(()=>{ const alto=linea.offsetHeight; if(alto) raiz.style.setProperty("--mic-l",alto+"px"); }).observe(linea);
}
const abierta=()=>raiz.classList.contains("mic-abierto");
const boton=()=>document.querySelector(".bb-mic");
/* El botón dice lo que hace ahora y si la hoja está abierta. La barra se repinta: se vuelve a poner cada vez. */
function rotular(){
  const b=boton(); if(!b) return;
  const on=abierta(), nombre=on?"Enviar a Claude":"Pedir algo a Claude";
  if(b.getAttribute("aria-label")!==nombre) b.setAttribute("aria-label",nombre);
  if(b.getAttribute("aria-expanded")!==String(on)) b.setAttribute("aria-expanded",String(on));
}
/* Nunca hay una pista de audio viva sin que se vea: quien esconde la hoja suelta el micro, y mientras hay uno vivo se
   mira que nada la haya tapado (otra hoja, un diálogo, un giro). */
let vigia=0;
function vigilar(){
  if(!voz.vivo()) return;
  const tapada=!hoja.getClientRects().length||[".mic-a","textarea",".mic-proys"].every(q=>{
    const r=hoja.querySelector(q).getBoundingClientRect(), x=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
    return !x||!hoja.contains(x);
  });
  if(tapada) ocultar();
}
function ocultar(){
  if(!hoja) return;
  const tenia=hoja.contains(document.activeElement)||document.activeElement===boton();
  /* Cerrar la hoja acaba el dictado por cualquier vía: ni graba, ni deja la app esperándolo. */
  if(hoja.contains(document.activeElement)) document.activeElement.blur();
  raiz.classList.remove("mic-abierto"); clearInterval(vigia); voz.cortar(); voz.soltar(); rotular();
  return tenia;
}
function abrir(){
  if(!hoja) crear();
  /* Con algo ya dictado no se cambia de proyecto solo, salvo que ese proyecto ya no esté (lo quitaron). */
  const quitado=proyecto&&!window.SBT.proyectos().some(s=>s.id===proyecto);
  if(!campo.value.trim()||proyecto===null||quitado) proyecto=loQueSeVe();
  pintarProyectos(); fallo.hidden=true;
  raiz.classList.add("mic-abierto"); rotular();
  abiertaEn=Date.now(); tecleado=false;
  /* Sin voz activada la hoja es para escribir: no graba ni pregunta nada. */
  const yo=++apertura, ya=vozLista===true;
  ponerVoz(vozLista!==false);
  (vozLista===false?campo:quien).focus({preventScroll:true});
  if(ya) voz.empezar();
  mirarVoz().then(lista=>{
    if(yo!==apertura||!abierta()) return;
    ponerVoz(lista!==false);
    if(lista===false){ voz.cortar(); voz.soltar(); if(document.activeElement===quien) campo.focus({preventScroll:true}); }
    else if(lista===true&&!ya&&!tecleado) voz.empezar();
  });
  clearInterval(vigia); vigia=setInterval(vigilar,200);
}
function cerrar(){ const tenia=ocultar(), b=boton(); if(tenia&&b) b.focus({preventScroll:true}); }
function decir(texto,e){
  turno++;
  clearTimeout(texto===null?reloj:0);
  raiz.classList.toggle("mic-con-linea",!!texto);
  if(!texto){seguida=null;return;}
  dice.textContent=texto; linea.dataset.e=e||""; abrirConv.hidden=!seguida;
}
async function mirar(sesion){
  clearTimeout(reloj);
  if(seguida!==sesion) return;
  let sigue=true;
  try{
    const r=await SBN.api(`/api/sesiones/${encodeURIComponent(sesion)}/mensajes?limite=1`);
    if(seguida!==sesion) return;
    const t=((r&&r.mensajes)||[]).slice(-1)[0];
    if(t){
      const pasos=(t.steps||[]).filter(s=>s&&s.type==="text"&&s.text), texto=pasos.length?pasos[pasos.length-1].text.replace(/[*`#]+/g,"").slice(0,300):"";
      sigue=EN_CURSO.has(t.status);
      if(sigue) decir(texto||"Claude está en ello…","va");
      else if(t.status==="failed"||t.status==="stopped") decir("No ha podido terminar. Abre la conversación.","mal");
      else decir(texto||"Hecho.","ok");
    }
  }catch(e){}
  if(sigue&&seguida===sesion) reloj=setTimeout(()=>mirar(sesion),3000);
}
function enviado(a,sesion){
  seguida=sesion;
  decir(`Enviado a ${nombreDe(a)}. Claude está en ello…`,"va");
  reloj=setTimeout(()=>mirar(sesion),1500);
}
/* Lo que se quedó guardado: cuando sale (o se rechaza, o se descarta), la línea deja de decir que espera. Si mientras
   tanto ya dice otra cosa o la persona la quitó, no se toca. */
async function alSalir(cid,a,anterior){
  const mio=turno;
  const res=await window.BandejaExt.esperarEnvios([cid]);
  const sesion=anterior||(res.resp&&res.resp.session&&res.resp.session.id)||null;
  if(res.ok&&sesion){const m=leer(); guardar({ultimo:a,sesiones:{...m.sesiones,[a]:sesion}});}
  if(turno!==mio) return;
  if(res.ok&&sesion) enviado(a,sesion);
  else if(res.error) decir("No se ha enviado. Está en «Pendiente de enviar».","mal");
  else decir(null);
}
async function enviar(){
  if(enviando) return;
  if(!campo.value.trim()&&!voz.activo()){cerrar();return;} /* segundo toque sin nada: también anula el micro pedido */
  enviando=true; fallo.hidden=true;
  const a=proyecto; /* a quién va se decide al pulsar */
  const falla=texto=>{ if(abierta()){fallo.textContent=texto;fallo.hidden=false;} else {seguida=null;decir(texto,"mal");} };
  try{
    if(voz.activo()){ if(!await voz.acabar()){falla("Tu dictado está guardado y se escribirá solo en cuanto se pueda. Envía entonces.");return;} }
    else voz.cortar();
    const texto=campo.value.trim();
    if(!texto){cerrar();return;}
    /* Por la cola del móvil (`cid`): si la respuesta se pierde, se reintenta sin mandarlo dos veces. `null`: queda guardado. */
    let cid=null;
    const mandar=(ruta,cuerpo)=>SBN.apiSeguro(ruta,{cuerpo,etiqueta:"Mensaje",texto,alGuardar:id=>{cid=id;}});
    let sesion=sesionDe(a), r=null;
    if(sesion){
      try{r=await mandar(`/api/sesiones/${encodeURIComponent(sesion)}/mensajes`,{texto});}
      catch(e){if(!e||e.status!==404) throw e; sesion=null;} /* la conversación ya no está: se empieza otra */
    }
    if(!sesion){ r=await mandar("/api/sesiones",{texto,scope:a}); sesion=r&&r.session?r.session.id:null; }
    const m=leer(); guardar({ultimo:a,sesiones:{...m.sesiones,...(sesion?{[a]:sesion}:null)}});
    /* Lo escrito mientras se enviaba se queda, con la hoja abierta. */
    const ahora=campo.value.trim();
    campo.value=ahora===texto?"":ahora.startsWith(texto)?ahora.slice(texto.length).trim():campo.value;
    if(!campo.value&&!voz.vivo()) cerrar();
    seguida=r?sesion:null;
    if(!r){decir("Guardado. Se enviará al volver la conexión.","va");if(cid) alSalir(cid,a,sesion);return;}
    enviado(a,sesion);
  }catch(e){falla("No se ha enviado. Tu mensaje sigue aquí.");}
  finally{enviando=false;}
}
document.addEventListener("click",e=>{
  const en=q=>e.target.closest&&e.target.closest(q);
  /* El segundo toque de un doble toque no envía: deja el borrador como estaba (si se ha tecleado entre medias, sí). */
  if(en("[data-micro]")){ if(!abierta()) abrir(); else if(Date.now()-abiertaEn<600&&!tecleado) cerrar(); else enviar(); return; }
  if(abierta()&&en("[data-view],[data-act]")&&!hoja.contains(e.target)) ocultar(); /* otra vista u otra hoja */
},true);
document.addEventListener("keydown",e=>{ if(e.key==="Escape"&&abierta()){ e.preventDefault(); e.stopPropagation(); cerrar(); } },true);
window.addEventListener("popstate",()=>{ if(abierta()) ocultar(); });
window.addEventListener("pagehide",()=>{ if(hoja) voz.cortar(); });
document.addEventListener("visibilitychange",()=>{ if(hoja&&document.visibilityState==="hidden") voz.cortar(); });
estrecho.addEventListener("change",()=>{ if(!estrecho.matches&&abierta()) ocultar(); mirarOferta(); });
/* El hueco del botón sube el contenido sin cambiar el tamaño de nada: se apunta en <html>, que es lo que mira la tira de
   «Pendiente de enviar» para recolocarse sobre el cuadro. */
new MutationObserver(()=>{const hay=!!document.querySelector(".app.con-mic"); if(hay&&!raiz.classList.contains("hay-mic")) mirarVoz(); raiz.classList.toggle("hay-mic",hay);rotular();})
  .observe(document.getElementById("root"),{subtree:true,childList:true,attributes:true,attributeFilter:["class"]});
})();
