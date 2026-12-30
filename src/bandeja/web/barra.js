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
let hoja=null, linea=null, fila, enHoja, enLinea, campo, voz, caja, quien, chips, nota, fallo, dice, abrirConv;
let envios=Promise.resolve(), reloj=0, seguida=null, turno=0, abiertaEn=0, tecleado=false, apertura=0, sinVoz;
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
function ponerVoz(hay){ hoja.classList.toggle("sin-voz",!hay); sinVoz.hidden=hay; campo.placeholder=hay?"Dicta o escribe lo que quieres pedir":"Escribe lo que quieres pedir"; }
function activarVoz(){ ocultar(); if(window.SBAJ) window.SBAJ.ir("voz"); window.SBT.setView("ajustes"); }

/* El proyecto de lo que se está viendo: el de la pantalla de un proyecto, el de la publicación de arriba del Feed o el
   último al que se pidió. */
function loQueSeVe(){
  const vale=p=>p&&window.SBT.proyectos().some(s=>s.id===p)?p:null;
  const post=[...document.querySelectorAll(".cj-post")].find(p=>{const r=p.getBoundingClientRect();return r.height&&r.bottom>120;});
  const marca=post&&post.querySelector(".cj-post-av [data-scope]");
  return vale(window.SBT.proyectoVisto())||vale(marca&&marca.dataset.scope)||vale(leer().ultimo)||(window.SBT.proyectos()[0]||{id:""}).id;
}
/* La regla de la hoja: cada cuadro nace con su proyecto y cada dictado con su cuadro, y ninguno cambia de dueño por sí
   solo. Un cuadro con un dictado vivo o un envío en marcha no está vacío: al salir se aparta entero y se estrena otro.
   Nunca se pasa texto de un cuadro a otro; solo la persona cambia el proyecto de un cuadro, tocando un chip. */
function pintarProyectos(){
  /* Si quitan el proyecto de un cuadro, se queda sin elegir y se dice: no pasa a otro por su cuenta. */
  if(caja.proyecto&&!caja.enviando&&!existe(caja.proyecto)) caja.proyecto=null;
  const huerfano=caja.proyecto===null;
  quien.textContent=huerfano?"¿A quién se lo pides?":`Pides a: ${nombreDe(caja.proyecto)}`;
  const aviso=huerfano?`«${caja.nombre}» ya no está. Elige otro antes de enviar.`:
    caja.lento?"Sigue transcribiendo: se enviará solo. Puedes cerrar; el audio está guardado.":"";
  if(nota.textContent!==aviso) nota.textContent=aviso;
  nota.hidden=!aviso;
  const todos=[...window.SBT.proyectos(),{id:"",nombre:"Sin proyecto"}];
  chips.replaceChildren(...todos.map(s=>h("button",{type:"button",class:"chip",role:"radio","aria-checked":String(s.id===caja.proyecto),disabled:caja.enviando?"":null,onclick:()=>{caja.proyecto=s.id;caja.nombre=s.nombre;pintarProyectos();}},s.nombre)));
  const on=chips.querySelector('[aria-checked="true"]'); if(on) chips.scrollLeft=on.offsetLeft-chips.offsetLeft-8;
}
const cuadros=new Set(); /* el de la hoja y los apartados que aún esperan algo */
function nuevoCuadro(proyecto){
  const c={proyecto,nombre:nombreDe(proyecto),ids:[],enviando:false,lento:false,fuera:false,fase:"",fallo:false,descartado:false,aviso:-1,pedido:false};
  c.campo=h("textarea",{rows:"3",placeholder:"Dicta o escribe lo que quieres pedir","aria-label":"Mensaje para Claude"});
  c.voz=SBN.dictado(c.campo,()=>sesionDe(c.proyecto),{suelto:true,sinPregunta:true,soloVisible:true,alAcabar:r=>alAcabar(c,r)});
  const descartar=c.voz.caja.querySelector(".voz-x"); if(descartar) descartar.textContent="Descartar"; /* una sola ×: la de la hoja */
  c.campo.addEventListener("input",e=>{ respaldar(); if(c!==caja) return; if(e.isTrusted) tecleado=true; atender(); pintarAparte(); });
  cuadros.add(c);
  return c;
}
function usar(c){ caja=c; campo=c.campo; voz=c.voz; }
/* Pone `c` en la hoja en el sitio del que estaba. */
function mostrar(c){
  const antes=caja.voz.caja;
  usar(c);
  hoja.replaceChild(c.voz.caja,antes);
  ponerVoz(vozLista!==false);
  pintarProyectos();
}
/* Estrena cuadro. El de antes, si aún tiene algo en marcha, sigue por detrás con lo suyo; si no, se olvida. */
function estrenar(proyecto,seguir){
  if(seguir) caja.fuera=true; else cuadros.delete(caja);
  mostrar(nuevoCuadro(proyecto));
}
/* Un texto que no ha salido y no puede quedarse a la vista se guarda con su proyecto hasta que la persona lo recupere
   o lo descarte. */
function guardarAparte(c,borrador){
  const texto=c.campo.value.trim(), viejos=c.ids;
  c.ids=[]; c.campo.value="";
  SBN.apartados.poner({texto,a:c.proyecto,nombre:c.nombre,borrador}).then(()=>viejos.forEach(id=>SBN.apartados.quitar(id)));
}
const libre=()=>!campo.value.trim()&&!voz.vivo()&&!caja.enviando;
const existe=p=>p===""||window.SBT.proyectos().some(s=>s.id===p);
/* Lo escrito en un cuadro que aún espera su dictado solo vive en la pantalla: se apunta en el móvil, y si la app se
   recarga vuelve como borrador sin enviar. */
const KB="sb-micro-escrito";
let sesionCerrada=false;
function respaldar(){
  if(sesionCerrada) return;
  const escrito=[...cuadros].filter(c=>c.voz.vivo()&&!c.ids.length&&c.fase!=="enviando"&&c.campo.value.trim())
    .map(c=>({texto:c.campo.value.trim(),a:c.proyecto,nombre:c.nombre}));
  try{ if(escrito.length) localStorage.setItem(KB,JSON.stringify(escrito)); else localStorage.removeItem(KB); }catch(e){}
}
function rescatar(){
  let escrito=[];
  try{ escrito=JSON.parse(localStorage.getItem(KB))||[]; localStorage.removeItem(KB); }catch(e){}
  for(const x of escrito) SBN.apartados.poner({...x,borrador:true});
}
/* Un cuadro apartado que ya no espera nada: vuelve entero a la hoja si está cerrada, el suyo está libre y su proyecto
   sigue ahí (`true`); si no, su texto queda aparte (`false`). `null`: no tenía texto. */
function recoger(c,borrador){
  const hay=!!c.campo.value.trim();
  if(hay&&existe(c.proyecto)&&!abierta()&&libre()){
    cuadros.delete(caja); c.fuera=false; c.campo.readOnly=false; mostrar(c);
    return true;
  }
  cuadros.delete(c);
  if(hay) guardarAparte(c,borrador);
  return hay?false:null;
}
const pedidos=new Set(); /* lo que se ha pedido recuperar y espera a que el cuadro quede libre */
/* Recuperar es cosa de la persona: estrena un cuadro con el proyecto de lo guardado. Lo guardado no se borra hasta que se
   envía o se descarta. */
function atender(){
  if(!pedidos.size||!libre()) return;
  const it=SBN.apartados.lista().find(i=>pedidos.has(i.id));
  if(!it){pedidos.clear();return;}
  pedidos.delete(it.id);
  estrenar(existe(it.a)?it.a:caja.proyecto,false);
  if(!existe(it.a)){caja.proyecto=null;caja.nombre=it.nombre;pintarProyectos();}
  caja.ids=[it.id];
  campo.value=it.texto;
  campo.dispatchEvent(new Event("input",{bubbles:true}));
  if(!abierta()){clearTimeout(reloj);seguida=null;decir("Recuperado: está en el borrador.");}
}
/* Lo guardado que ya está en un cuadro no se ofrece otra vez. */
const enUso=id=>[...cuadros].some(c=>c.ids.includes(id)&&(c.enviando||c.campo.value.trim()));
function filaAparte(it){
  const espera=pedidos.has(it.id), corto=it.texto.length>50?`${it.texto.slice(0,49)}…`:it.texto;
  return h("div",{class:"mic-ap"},
    h("span",{class:"mic-ap-t"},h("span",{},it.borrador?`Sin enviar, para ${it.nombre}: «${corto}»`:`No se ha enviado a ${it.nombre}: «${corto}»`),espera?h("small",{},"Se recuperará cuando el cuadro quede libre."):null),
    h("button",{type:"button",class:"btn sm",disabled:espera?"":null,onclick:()=>{pedidos.add(it.id);atender();pintarAparte();}},"Recuperar"),
    h("button",{type:"button",class:"mic-x","aria-label":"Descartar",onclick:()=>descartarAparte(it)},"✕"));
}
/* Descartar tiene vuelta atrás unos segundos. */
const quitados=new Set();
function descartarAparte(it){
  const q={it};
  pedidos.delete(it.id); quitados.add(q);
  SBN.apartados.quitar(it.id);
  q.reloj=setTimeout(()=>{quitados.delete(q);pintarAparte();},8000);
}
function filaQuitada(q){
  const {texto,a,nombre,borrador}=q.it;
  return h("div",{class:"mic-quitado",role:"status"},h("span",{class:"mic-ap-t"},`Descartado el texto para ${nombre}.`),
    h("button",{type:"button",class:"btn sm",onclick:()=>{clearTimeout(q.reloj);quitados.delete(q);SBN.apartados.poner({texto,a,nombre,borrador});}},"Deshacer"));
}
function pintarAparte(){
  const lista=raiz.classList.contains("hay-mic")?SBN.apartados.lista().filter(i=>!enUso(i.id)):[];
  respaldar();
  if(!hoja){ if(!lista.length) return; crear(); }
  for(const sitio of [enHoja,enLinea]) sitio.replaceChildren(...lista.map(filaAparte),...[...quitados].map(filaQuitada));
  rayar();
}
/* La línea existe si hay algo que contar o algo apartado. */
function rayar(){
  raiz.classList.toggle("mic-con-linea",!!(dice.textContent||enLinea.childElementCount));
  fila.hidden=!dice.textContent;
}
/* La línea de estado para lo que está a medias: se recuerda para actualizarla solo si nadie ha dicho otra cosa. */
function contar(c,texto,e){ clearTimeout(reloj); seguida=null; decir(texto,e); c.aviso=turno; }
function falloVoz(){ fallo.textContent="No se pudo transcribir. Tu audio está guardado en «Pendiente de enviar».";fallo.hidden=false; }
function alAcabar(c,r){
  if(r.fallo){ c.fallo=true; mirarVoz().then(lista=>{ if(c===caja) ponerVoz(lista!==false); }); }
  if(r.descartado) c.descartado=true;
  if(c.enviando) return; /* quien envía dice cómo acabó */
  /* Se pidió enviar y se descartó el audio que faltaba: se dice, o parecería que salió. */
  if(r.descartado&&c.pedido){ c.pedido=false; noEnviado(c); if(c.fuera){recoger(c,true);pintarAparte();} else queueMicrotask(atender); return; }
  if(c.fuera){
    if(c.voz.vivo()) return;
    const vuelto=recoger(c,true);
    if(c.aviso===turno) contar(c,vuelto?"Tu dictado está en el borrador, sin enviar.":null);
    pintarAparte();
    return;
  }
  queueMicrotask(atender);
  if(r.fallo){
    if(abierta()) falloVoz();
    else if(c.aviso===turno) decir(null); /* lo cuenta la tira, con sus botones */
    return;
  }
  const hay=!!c.campo.value.trim();
  if(c.pedido&&abierta()&&hay&&!r.descartado){ fallo.textContent="Tu dictado ya está escrito: revísalo y envía.";fallo.hidden=false; }
  c.pedido=false;
  if(c.aviso===turno) contar(c,hay&&!abierta()?"Tu dictado está en el borrador, sin enviar.":null);
}
function noEnviado(c){
  const texto=`Has descartado el audio: no se ha enviado nada a ${c.nombre}.`;
  if(c===caja&&abierta()){fallo.textContent=texto;fallo.hidden=false;} else contar(c,texto,"mal");
}
function crear(){
  usar(nuevoCuadro(window.SBT.proyectos().length?loQueSeVe():""));
  sinVoz=h("p",{class:"mic-sinvoz",hidden:true},h("span",{},"Para dictar, activa la voz"),h("button",{type:"button",class:"btn sm",onclick:activarVoz},"Activar"));
  quien=h("div",{class:"mic-a",role:"status",tabindex:"-1"});
  chips=h("div",{class:"mic-proys",role:"radiogroup","aria-label":"A qué proyecto se pide"});
  nota=h("p",{class:"mic-nota",role:"status",hidden:true});
  fallo=h("p",{class:"mic-fallo",role:"alert",hidden:true});
  hoja=h("div",{class:"mic-hoja",role:"dialog","aria-label":"Pedir algo a Claude"},
    h("div",{class:"mic-cab"},quien,h("button",{type:"button",class:"mic-x","aria-label":"Cerrar",onclick:cerrar},"×")),
    nota,chips,voz.caja,sinVoz,fallo,enHoja=h("div",{class:"mic-aparte"}),h("button",{type:"button",class:"btn pri mic-enviar",onclick:enviar},"Enviar"));
  dice=h("div",{class:"mic-dice",role:"status"});
  abrirConv=h("button",{type:"button",class:"btn sm",onclick:()=>window.BandejaExt.abrirSesion(seguida)},"Conversación ›");
  fila=h("div",{class:"mic-fila",hidden:true},dice,abrirConv,h("button",{type:"button",class:"mic-x","aria-label":"Quitar el aviso",onclick:()=>decir(null)},"×"));
  linea=h("div",{class:"mic-linea"},fila,enLinea=h("div",{class:"mic-aparte"}));
  document.body.append(hoja,linea);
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
  const estaba=abierta();
  raiz.classList.remove("mic-abierto"); clearInterval(vigia); voz.cortar(); rotular();
  const c=caja, pendiente=c.voz.vivo();
  c.voz.soltar();
  if(estaba&&(c.enviando||pendiente)){ /* lo suyo sigue por detrás, en su cuadro */
    estrenar(c.proyecto,true);
    if(!c.enviando) contar(c,"Tu dictado se escribirá en el borrador, sin enviar.","va");
    else contar(c,c.fase==="transcribiendo"?`Se enviará a ${c.nombre} en cuanto esté transcrito; no cierres la app.`:`Enviando a ${c.nombre}…`,"va");
  }
  atender(); pintarAparte();
  return tenia;
}
function abrir(){
  if(!hoja) crear();
  /* Un cuadro con algo conserva su proyecto. Vacío, o si su proyecto ya no está (lo quitaron), se estrena otro. */
  if(!abierta()){
    const p=loQueSeVe();
    /* Con texto y sin proyecto (lo quitaron), el cuadro se queda como está: `pintarProyectos` pide elegir. */
    if(libre()&&caja.proyecto!==p) estrenar(p,false);
  }
  pintarProyectos(); fallo.hidden=true;
  if(caja.aviso===turno&&!voz.vivo()) decir(null); /* ya se ve en el cuadro */
  raiz.classList.add("mic-abierto"); rotular();
  abiertaEn=Date.now(); tecleado=false;
  /* Sin voz activada la hoja es para escribir: no graba ni pregunta nada. */
  const yo=++apertura, ya=vozLista===true;
  ponerVoz(vozLista!==false);
  (vozLista===false?campo:quien).focus({preventScroll:true});
  const suyo=caja;
  if(ya) voz.empezar();
  mirarVoz().then(lista=>{
    if(yo!==apertura||!abierta()||caja!==suyo) return;
    ponerVoz(lista!==false);
    if(lista===false){ voz.cortar(); voz.soltar(); if(document.activeElement===quien) campo.focus({preventScroll:true}); }
    else if(lista===true&&!ya&&!tecleado) voz.empezar();
  });
  clearInterval(vigia); vigia=setInterval(vigilar,200);
  atender(); pintarAparte();
}
function cerrar(){ const tenia=ocultar(), b=boton(); if(tenia&&b) b.focus({preventScroll:true}); }
function decir(texto,e){
  turno++;
  clearTimeout(texto===null?reloj:0);
  if(!texto){seguida=null;if(dice){dice.textContent="";rayar();}return;}
  dice.textContent=texto; linea.dataset.e=e||""; abrirConv.hidden=!seguida;
  rayar();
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
  if(!sesion){decir(`Enviado a ${nombreDe(a)}.`,"ok");return;}
  decir(`Enviado a ${nombreDe(a)}. Claude está en ello…`,"va");
  reloj=setTimeout(()=>mirar(sesion),1500);
}
/* La cola abrió una conversación para un proyecto, quizá tras recargar: lo siguiente que se le pida va a ella. */
window.addEventListener("sb-fila",e=>{
  const {fila,sesion}=e.detail, a=fila.slice("barra:".length), m=leer();
  if(fila.startsWith("barra:")) guardar({ultimo:a,sesiones:{...m.sesiones,[a]:sesion}});
});
/* Lo que se quedó guardado: cuando sale (o se rechaza, o se descarta), la línea deja de decir que espera. Si mientras
   tanto ya dice otra cosa o la persona la quitó, no se toca. */
async function alSalir(cid,a,anterior){
  const mio=turno;
  const res=await window.BandejaExt.esperarEnvios([cid]);
  const sesion=anterior||(res.resp&&res.resp.session&&res.resp.session.id)||sesionDe(a);
  if(res.ok&&sesion){const m=leer(); guardar({ultimo:a,sesiones:{...m.sesiones,[a]:sesion}});}
  if(turno!==mio) return;
  if(res.ok&&sesion) enviado(a,sesion);
  else if(res.error) decir("No se ha enviado. Está en «Pendiente de enviar».","mal");
  else decir(null);
}
async function enviar(){
  const c=caja;
  if(c.enviando) return;
  if(!c.voz.activo()) c.voz.cortar(); /* un micro pedido que aún no ha abierto se anula */
  if(!c.campo.value.trim()&&!c.voz.vivo()){cerrar();return;} /* segundo toque sin nada */
  if(!existe(c.proyecto)){pintarProyectos();return;}
  c.enviando=true; c.fallo=false; c.descartado=false; c.pedido=false; c.fase="transcribiendo"; fallo.hidden=true;
  /* Qué se envía y a quién se decide al pulsar: después solo se añade la transcripción de su propio dictado. */
  const a=c.proyecto; c.campo.readOnly=true; pintarProyectos();
  /* Si no sale, se dice donde se esté mirando. El cuadro apartado devuelve su texto sin mezclarlo con otro. */
  const falla=texto=>{
    if(c.aviso===turno) decir(null);
    c.enviando=false;
    if(c.fuera){
      const vuelto=recoger(c,false); pintarAparte();
      if(vuelto===false) return; /* lo cuenta su propia fila */
      if(vuelto) texto=`No se ha enviado a ${c.nombre}. Tu texto está en el cuadro.`;
    }
    if(abierta()){fallo.textContent=texto;fallo.hidden=false;} else contar(c,texto,"mal");
  };
  const tarda=setTimeout(()=>{ if(c.enviando&&c.fase==="transcribiendo"){c.lento=true;if(c===caja) pintarProyectos();} },4000);
  try{
    const listo=await c.voz.acabar();
    if(!c.fuera){
      if(!listo){c.pedido=true;falla("Tu dictado está guardado y se escribirá solo en cuanto se pueda. Envía entonces.");return;}
      await c.voz.terminado(false);
    }
    if(c.fuera) await c.voz.terminado(true);
    if(c.descartado){
      c.enviando=false;
      if(c.aviso===turno) decir(null);
      noEnviado(c);
      if(c.fuera) recoger(c,true);
      return;
    }
    if(c.fallo){
      if(abierta()&&!c.fuera) falloVoz(); else falla("No se ha enviado. Tu audio está en «Pendiente de enviar».");
      return;
    }
    const texto=c.campo.value.trim();
    if(!texto){
      c.enviando=false;
      if(!c.fuera) cerrar(); else { recoger(c,true); if(c.aviso===turno) contar(c,"No se ha oído nada: no se ha enviado.","mal"); }
      return;
    }
    c.fase="enviando"; c.campo.readOnly=false; c.lento=false; if(c===caja) pintarProyectos();
    if(c.fuera&&c.aviso===turno) contar(c,`Enviando a ${nombreDe(a)}…`,"va");
    /* De uno en uno: el segundo mensaje a un proyecto entra en la conversación que abrió el primero. */
    const turnoMio=envios.then(()=>mandarA(a,texto,c.ids));
    envios=turnoMio.catch(()=>{});
    const {r,sesion,cid}=await turnoMio;
    /* Lo escrito mientras se enviaba se queda, con la hoja abierta. */
    const ahora=c.campo.value.trim();
    const queda=ahora===texto?"":ahora.startsWith(texto)?ahora.slice(texto.length).trim():c.campo.value;
    if(queda!==c.campo.value){
      c.campo.value=queda;
      c.campo.dispatchEvent(new Event("input",{bubbles:true})); /* un dictado en vivo corre su trozo: si no, lo repite */
    }
    c.ids.forEach(id=>SBN.apartados.quitar(id)); c.ids=[]; /* enviado: ya no hace falta guardarlo */
    c.enviando=false;
    if(c.fuera) recoger(c,true); else if(!c.campo.value&&!c.voz.vivo()) cerrar();
    clearTimeout(reloj);
    seguida=r?sesion:null;
    if(!r){decir("Guardado. Se enviará al volver la conexión.","va");if(cid) alSalir(cid,a,sesion);return;}
    enviado(a,sesion);
  }catch(e){falla("No se ha enviado. Tu mensaje sigue aquí.");}
  finally{clearTimeout(tarda);c.lento=false;c.fase="";c.enviando=false;c.campo.readOnly=false;if(c===caja) pintarProyectos();atender();pintarAparte();}
}
/* Por la cola del móvil (`cid`): si la respuesta se pierde, se reintenta sin mandarlo dos veces. `r` null: queda guardado. */
async function mandarA(a,texto,recupera){
  let cid=null;
  /* En fila por proyecto: sin conexión salen en orden, y el que abre la conversación arrastra a los siguientes. */
  const mandar=(ruta,cuerpo)=>SBN.apiSeguro(ruta,{cuerpo,etiqueta:"Mensaje",texto,fila:`barra:${a}`,recupera,alGuardar:id=>{cid=id;}});
  let sesion=sesionDe(a), r=null;
  if(sesion){
    try{r=await mandar(`/api/sesiones/${encodeURIComponent(sesion)}/mensajes`,{texto});}
    catch(e){if(!e||e.status!==404) throw e; sesion=null;} /* la conversación ya no está: se empieza otra */
  }
  if(!sesion){ r=await mandar("/api/sesiones",{texto,scope:a}); sesion=r&&r.session?r.session.id:null; }
  /* El que esperaba detrás del primero entra en su conversación: la respuesta no la nombra, ya está apuntada. */
  if(r&&!sesion) sesion=sesionDe(a);
  const m=leer(); guardar({ultimo:a,sesiones:{...m.sesiones,...(sesion?{[a]:sesion}:null)}});
  return {r,sesion,cid};
}
document.addEventListener("click",e=>{
  const en=q=>e.target.closest&&e.target.closest(q);
  /* El segundo toque de un doble toque no envía: deja el borrador como estaba (si se ha tecleado entre medias, sí). */
  if(en("[data-micro]")){ if(!abierta()) abrir(); else if(Date.now()-abiertaEn<600&&!tecleado) cerrar(); else enviar(); return; }
  if(abierta()&&en("[data-view],[data-act]")&&!hoja.contains(e.target)) ocultar(); /* otra vista u otra hoja */
},true);
document.addEventListener("keydown",e=>{ if(e.key==="Escape"&&abierta()){ e.preventDefault(); e.stopPropagation(); cerrar(); } },true);
window.addEventListener("popstate",()=>{ if(abierta()) ocultar(); });
window.addEventListener("pagehide",()=>{ if(hoja){ respaldar(); voz.cortar(); } });
/* Lo que estaba por abrir el micro se anula: al volver a la app no se pone a grabar sola. */
document.addEventListener("visibilitychange",()=>{ if(hoja&&document.visibilityState==="hidden"){apertura++;voz.cortar();} });
window.addEventListener("sb-cola",pintarAparte);
/* Cerrada la sesión, lo escrito no se queda en un dispositivo que se deja. */
window.addEventListener("sb-olvidar",()=>{ sesionCerrada=true; try{localStorage.removeItem(KB);}catch(e){} });
estrecho.addEventListener("change",()=>{ if(!estrecho.matches&&abierta()) ocultar(); mirarOferta(); });
/* El hueco del botón sube el contenido sin cambiar el tamaño de nada: se apunta en <html>, que es lo que mira la tira de
   «Pendiente de enviar» para recolocarse sobre el cuadro. */
let rescatado=false;
new MutationObserver(()=>{const hay=!!document.querySelector(".app.con-mic"), habia=raiz.classList.contains("hay-mic"); if(hay&&!habia) mirarVoz(); if(hay&&!rescatado){rescatado=true;rescatar();} raiz.classList.toggle("hay-mic",hay);rotular(); if(hay!==habia){SBN.pintarPend();pintarAparte();}})
  .observe(document.getElementById("root"),{subtree:true,childList:true,attributes:true,attributeFilter:["class"]});
})();
