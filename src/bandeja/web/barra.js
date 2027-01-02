(function(){
"use strict";
/* Lo de la barra que vive fuera del repintado: la publicación que ofrece la sencilla a quien ya usaba la de siempre
   (SB-650, solo en el ordenador: en el móvil la barra es la misma para todos) y el micrófono (SB-617). En el móvil su
   botón va en la barra (nav-movil.js); en el ordenador, encima de «Tus proyectos» (proyectos.js) o, sin esa columna, en la
   esquina del Feed. Aquí, lo que hace: su panel y el estado de lo que se ha pedido. */
const SBN=window.SBN;
if(!SBN||!window.SBT) return;
const h=SBN.h, raiz=document.documentElement;
const EN_CURSO=new Set(["running","queued"]);

/* ---------- La publicación: una sola, hasta que la persona elige ---------- */
let oferta=null;
const estrecho=matchMedia("(max-width:760px), (max-width:1000px) and (max-height:500px) and (pointer:coarse)");
function crearOferta(){
  const boton=(texto,simple,clase)=>h("button",{type:"button",class:clase,onclick:()=>window.SBT.ponerBarra(simple)},texto);
  const sitios=window.SBT.destinos().map(n=>h("span",{},n)).concat(h("span",{},"Más"));
  const el=h("article",{class:"sb-oferta"},h("h2",{},"Hay una barra más sencilla"),
    h("p",{},"Lo de cada día a mano y con su nombre. Chat se queda y lo técnico pasa a «Más»: no se pierde nada."),
    h("div",{class:"sb-oferta-barra","aria-hidden":"true"},...sitios),
    h("div",{class:"sb-oferta-b"},/* «Probar» ya se traduce como «Test» (conexiones, voz): aquí no se prueba si algo va, se prueba la barra. */
      boton(raiz.lang==="en"?"Try it":"Probar",true,"btn pri"),boton("Seguir como ahora",false,"btn")));
  el.dataset.de=firma();
  return el;
}
const firma=()=>window.SBT.destinos().join();
function mirarOferta(){
  const toca=!estrecho.matches&&window.SBT.barra().ofrecer===true&&window.SBT.puedeSencilla();
  if(oferta&&(!toca||oferta.dataset.de!==firma())){oferta.remove();oferta=null;}
  if(!toca) return;
  const feed=[...document.querySelectorAll(".cj-feed")].find(f=>f.getClientRects().length);
  if(feed&&!(oferta&&oferta.parentElement===feed)) feed.prepend(oferta||(oferta=crearOferta()));
}
new MutationObserver(mirarOferta).observe(document.body,{subtree:true,childList:true});

/* ---------- El micrófono ---------- */
let hoja=null, linea=null, fila, enHoja, enLinea, campo, voz, caja, quien, chips, nota, fallo, dice, abrirConv, medio, onda, lienzo, tiempo, pausa, mandarB;
let reloj=0, seguida=null, turno=0, tecleado=false, apertura=0, sinVoz;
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
/* Sobre un color cualquiera, blanco o negro: el que más contrasta nunca baja de 4,5:1. */
const tintaSobre=color=>{
  const x=color.slice(1), l=(x.length===3?[...x].map(c=>c+c):x.match(/../g)).map(c=>parseInt(c,16)/255)
    .map(v=>v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4).reduce((t,v,i)=>t+v*[0.2126,0.7152,0.0722][i],0);
  return (l+0.05)/0.05>1.05/(l+0.05)?"#000":"#fff";
};
/* La hoja se puede abrir antes de que lleguen los proyectos (recién entrado, PC cargado): mientras no se conocen, ningún
   cuadro se da por huérfano. Al llegar, el que nació sin ellos toma el de la pantalla solo si sigue vacío y sin micro: lo ya
   dictado o escrito se queda en «Sin proyecto» hasta que la persona toque un chip. */
let conocidos=false, pintados="";
const firmaProyectos=()=>JSON.stringify(window.SBT.proyectos());
function alLlegar(){ if(hoja&&abierta()&&firmaProyectos()!==pintados) pintarProyectos(); }
function pintarProyectos(){
  if(window.SBT.proyectos().length){
    conocidos=true;
    if(caja.porElegir&&libre()){ caja.proyecto=loQueSeVe(); caja.nombre=nombreDe(caja.proyecto); }
    caja.porElegir=false;
  }
  pintados=firmaProyectos();
  /* Si quitan el proyecto de un cuadro, se queda sin elegir y se dice: no pasa a otro por su cuenta. */
  if(caja.proyecto&&!caja.enviando&&!existe(caja.proyecto)) caja.proyecto=null;
  const huerfano=caja.proyecto===null;
  quien.textContent=huerfano?"¿A quién se lo pides?":`Pides a: ${nombreDe(caja.proyecto)}`; /* no se ve (lo dice la píldora rellena): es para el lector de pantalla */
  const aviso=huerfano?`«${caja.nombre}» ya no está. Elige otro antes de enviar.`:
    caja.lento?"Sigue transcribiendo: se enviará solo. La ✕ lo cancela.":"";
  if(nota.textContent!==aviso) nota.textContent=aviso;
  nota.hidden=!aviso;
  const todos=[...window.SBT.proyectos(),{id:"",nombre:"Sin proyecto"}];
  chips.replaceChildren(...todos.map(s=>{
    const color=s.color||"#8f98a6";
    const b=h("button",{type:"button",class:"chip",role:"radio","aria-checked":String(s.id===caja.proyecto),disabled:caja.enviando?"":null,onclick:()=>{caja.porElegir=false;caja.proyecto=s.id;caja.nombre=s.nombre;pintarProyectos();}},h("span",{class:"mic-pil"},s.nombre));
    b.style.setProperty("--p",color); b.style.setProperty("--p-tinta",tintaSobre(color));
    return b;
  }));
  const on=chips.querySelector('[aria-checked="true"]'); if(on) chips.scrollLeft=on.offsetLeft-chips.offsetLeft-8;
}
/* Con teclado de verdad, Intro envía (también grabando, con el foco en el panel) y Mayús+Intro salta de línea. */
function conIntro(e){ if(estrecho.matches||e.key!=="Enter"||e.shiftKey||e.isComposing||e.target!==e.currentTarget) return; e.preventDefault(); enviar(); }
const cuadros=new Set(); /* el de la hoja y los apartados que aún esperan algo */
function nuevoCuadro(proyecto){
  const c={proyecto,porElegir:!window.SBT.proyectos().length,nombre:nombreDe(proyecto),ids:[],enviando:false,lento:false,fuera:false,fase:"",fallo:false,descartado:false,aviso:-1,pedido:false,envio:0};
  c.campo=h("textarea",{rows:"1",placeholder:"Dicta o escribe lo que quieres pedir","aria-label":"Mensaje para Claude"});
  c.voz=SBN.dictado(c.campo,()=>sesionDe(c.proyecto),{suelto:true,sinPregunta:true,soloVisible:true,alAcabar:r=>alAcabar(c,r)});
  c.campo.addEventListener("input",e=>{ respaldar(); if(c!==caja) return; if(e.isTrusted) tecleado=true; crecer(); atender(); pintarAparte(); });
  c.campo.addEventListener("keydown",conIntro);
  /* El micro dice en qué está (grabando, en pausa, su reloj): la fila de mandos lo sigue. */
  new MutationObserver(()=>{ if(c===caja&&hoja) pintarMandos(); }).observe(c.voz.caja,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:["data-voz","data-pausa"]});
  cuadros.add(c);
  return c;
}
function usar(c){ caja=c; campo=c.campo; voz=c.voz; }
/* Pone `c` en la hoja en el sitio del que estaba. */
function mostrar(c){
  const antes=caja.voz.caja;
  usar(c);
  medio.replaceChild(c.voz.caja,antes);
  ponerVoz(vozLista!==false);
  pintarProyectos(); pintarMandos();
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
const existe=p=>p===""||(!conocidos&&!window.SBT.proyectos().length)||window.SBT.proyectos().some(s=>s.id===p);
/* Lo escrito en un cuadro que aún espera su dictado solo vive en la pantalla: se apunta en el móvil, cada pestaña en lo
   suyo, y vuelve como borrador sin enviar cuando esa pestaña se cierra o se recarga. Mientras vive guarda un candado con
   el nombre de su apunte, así que las demás no se lo llevan. */
const KB="sb-micro-escrito";
const MIO=`${KB}:${Date.now().toString(36)}-${Math.random().toString(36).slice(2,8)}`;
const candados=navigator.locks; /* solo en contexto seguro, como el micrófono */
if(candados) candados.request(MIO,()=>new Promise(()=>{}));
const esApunte=k=>!!k&&(k===KB||k.startsWith(KB+":")); /* `KB` a secas: lo que dejó una versión anterior */
const apuntes=()=>{try{return Object.keys(localStorage).filter(esApunte);}catch(e){return [];}};
let sesionCerrada=false, rescatado=false;
let caducada=false; /* sin sesión hasta volver a entrar: recargar o «Entrar con mi cuenta» tira lo que solo esté en la pantalla */
function respaldar(){
  if(sesionCerrada||!rescatado) return; /* sin haberlo recuperado aún, no hay cuadros y se borraría */
  const escrito=[...cuadros].filter(c=>(caducada||c.voz.vivo())&&!c.ids.length&&c.fase!=="enviando"&&c.campo.value.trim())
    .map(c=>({texto:c.campo.value.trim(),a:c.proyecto,nombre:c.nombre}));
  try{ if(escrito.length) localStorage.setItem(MIO,JSON.stringify(escrito)); else localStorage.removeItem(MIO); }catch(e){}
}
const vigilados=new Set();
/* Espera a que la pestaña dueña suelte su candado; si ya no vive, es al momento. */
function heredar(clave){
  if(!rescatado||clave===MIO||!esApunte(clave)||vigilados.has(clave)) return;
  vigilados.add(clave);
  const coger=()=>{
    vigilados.delete(clave);
    let escrito=[];
    try{ escrito=JSON.parse(localStorage.getItem(clave))||[]; localStorage.removeItem(clave); }catch(e){}
    for(const x of escrito) SBN.apartados.poner({...x,borrador:true});
  };
  if(candados) candados.request(clave,coger); else coger();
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
  caja.porElegir=false; caja.ids=[it.id];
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
  /* Con la lista de lo pedido delante (Feed), la línea no repite cómo va: solo los fallos y lo que la lista no tiene. */
  const repite=!!seguida&&linea.dataset.e!=="mal"&&!!(lista&&lista.getClientRects().length);
  fila.hidden=!dice.textContent||repite;
  raiz.classList.toggle("mic-con-linea",!fila.hidden||!!enLinea.childElementCount);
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
  quien=h("div",{class:"mic-a",role:"status"});
  chips=h("div",{class:"mic-proys",role:"radiogroup","aria-label":"A qué proyecto se pide"});
  nota=h("p",{class:"mic-nota",role:"status",hidden:true});
  fallo=h("p",{class:"mic-fallo",role:"alert",hidden:true});
  lienzo=h("canvas",{class:"mic-lienzo","aria-hidden":"true"});
  tiempo=h("span",{class:"mic-t","aria-hidden":"true"});
  const teclas=h("span",{class:"mic-teclas"}); teclas.innerHTML=ICONOS.teclado;
  /* Tocar la onda para de grabar y deja el texto a la vista, para corregirlo o seguir a mano. */
  onda=h("button",{type:"button",class:"mic-onda","aria-label":"Parar y escribir",onclick:()=>{aMano=true;voz.cortar();pintarMandos();campo.focus({preventScroll:true});}},lienzo,tiempo,teclas);
  medio=h("div",{class:"mic-medio"},onda,voz.caja);
  pausa=h("button",{type:"button",class:"mic-b mic-pausa",onclick:alPausa});
  mandarB=h("button",{type:"button",class:"mic-b mic-enviar","aria-label":"Enviar a Claude",onclick:enviar}); mandarB.innerHTML=ICONOS.enviar;
  const quitar=h("button",{type:"button",class:"mic-b mic-x mic-cancelar","aria-label":"Cancelar",onclick:cancelar}); quitar.innerHTML=ICONOS.cerrar;
  hoja=h("div",{class:"mic-hoja",role:"dialog","aria-label":"Pedir algo a Claude",tabindex:"-1"},
    quien,nota,chips,h("div",{class:"mic-mandos"},quitar,medio,pausa,mandarB),sinVoz,fallo,enHoja=h("div",{class:"mic-aparte"}));
  dice=h("div",{class:"mic-dice",role:"status"});
  abrirConv=h("button",{type:"button",class:"btn sm",onclick:()=>window.BandejaExt.abrirSesion(seguida)},"Conversación ›");
  fila=h("div",{class:"mic-fila",hidden:true},dice,abrirConv,h("button",{type:"button",class:"mic-x","aria-label":"Quitar el aviso",onclick:()=>decir(null)},"×"));
  linea=h("div",{class:"mic-linea"},fila,enLinea=h("div",{class:"mic-aparte"}));
  hoja.addEventListener("keydown",conIntro);
  document.body.append(hoja,linea);
  /* El contenido deja hueco a la línea con su alto de verdad. Escondida (hoja abierta, teclado) mide 0: no cuenta. */
  if(typeof ResizeObserver==="function") new ResizeObserver(()=>{ const alto=linea.offsetHeight; if(alto) raiz.style.setProperty("--mic-l",alto+"px"); }).observe(linea);
  if(typeof ResizeObserver==="function") new ResizeObserver(()=>{ const alto=hoja.offsetHeight; if(alto) raiz.style.setProperty("--mic-h",alto+"px"); }).observe(hoja);
  pintarMandos();
}
const abierta=()=>raiz.classList.contains("mic-abierto");
/* Grabando, cambiar de vista o de pestaña no corta el dictado: la hoja sigue a la vista y el navegador marca el micro. */
const grabando=()=>!!voz&&voz.caja.dataset.voz==="grabando";
const boton=()=>[...document.querySelectorAll("[data-micro]")].find(b=>b.getClientRects().length)||null;
/* En el ordenador, el panel se abre en el sitio del bloque «Hablar con Claude», que le guarda el hueco (`--mic-h`): «Tus
   proyectos» baja y nada queda tapado. Sin la columna (ventana estrecha, sin proyectos), en la esquina. */
function colocar(){
  const b=estrecho.matches?null:document.querySelector(".pr-mic"), r=b&&b.getClientRects()[0];
  raiz.classList.toggle("mic-col",!!r);
  if(r) for(const [k,v] of [["--mic-x",r.left],["--mic-y",r.top],["--mic-w",r.width]]) raiz.style.setProperty(k,`${v}px`);
  /* En una conversación el panel va encima de su cuadro: Adjuntar, Dictar y Enviar quedan a la vista. */
  const c=abierta()&&document.querySelector(".c-componer"), alto=c&&c.getClientRects().length?Math.max(0,Math.round(innerHeight-c.getBoundingClientRect().top)):0;
  raiz.style.setProperty("--mic-c",`${alto}px`);
}
/* El botón dice lo que hace ahora y si la hoja está abierta. La barra se repinta: se vuelve a poner cada vez. */
function rotular(){
  colocar();
  const b=boton(); if(!b) return;
  const on=abierta();
  if(b.getAttribute("aria-expanded")!==String(on)) b.setAttribute("aria-expanded",String(on));
}
/* Nunca hay una pista de audio viva sin que se vea: quien esconde la hoja suelta el micro, y mientras hay uno vivo se
   mira que nada la haya tapado (otra hoja, un diálogo, un giro). */
let vigia=0;
function vigilar(){
  colocar(); /* el cuadro del chat crece al escribir */
  if(!voz.vivo()) return;
  const tapada=!hoja.getClientRects().length||[".mic-mandos",".mic-proys"].every(q=>{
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
  rotular(); raiz.classList.add("mic-abierto"); rotular();
  tecleado=false;
  /* Sin voz activada la hoja es para escribir: no graba ni pregunta nada. */
  const yo=++apertura, ya=vozLista===true;
  ponerVoz(vozLista!==false);
  pintarMandos();
  (vozLista===false?campo:hoja).focus({preventScroll:true});
  const suyo=caja;
  /* Con un borrador a la vista no se graba solo: la nota nueva saldría pegada a él y a su proyecto, sin verlo. */
  const solo=()=>{ if(!campo.value.trim()) voz.empezar(); };
  if(ya) solo();
  mirarVoz().then(lista=>{
    if(yo!==apertura||!abierta()||caja!==suyo) return;
    ponerVoz(lista!==false);
    if(lista===false){ voz.cortar(); voz.soltar(); pintarMandos(); if(document.activeElement===hoja) campo.focus({preventScroll:true}); }
    else if(lista===true&&!ya&&!tecleado) solo();
  });
  clearInterval(vigia); vigia=setInterval(vigilar,200);
  atender(); pintarAparte();
}
function cerrar(){ const tenia=ocultar(), b=boton(); if(tenia&&b) b.focus({preventScroll:true}); }
/* ---------- La fila de mandos: cancelar · onda y tiempo (o el texto) · pausar · enviar ---------- */
const T='fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"';
const svg=d=>`<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false" ${T}>${d}</svg>`;
const ICONOS={
  cerrar:svg('<path d="M6 6l12 12M18 6L6 18"/>'),
  enviar:svg('<path d="M12 19V5M6 11l6-6 6 6"/>'),
  pausa:svg('<path d="M9 5.5v13M15 5.5v13"/>'),
  seguir:svg('<path d="M8 5.5l10 6.5-10 6.5z"/>'),
  mic:svg('<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/>'),
  teclado:svg('<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h.01M11 10h.01M15 10h.01M8 14h8"/>'),
};
const enVoz=()=>voz.caja.dataset.voz||"reposo";
let aMano=false; /* se ha tocado la onda: el cuadro sale ya, sin esperar a que el micro acabe de cerrarse (así abre el teclado) */
function crecer(){
  if(!campo||voz.caja.hidden) return;
  campo.style.height="auto";
  if(campo.scrollHeight) campo.style.height=Math.min(campo.scrollHeight,96)+"px";
}
function pintarMandos(){
  const v=enVoz();
  if(v!=="grabando") aMano=false;
  const graba=(v==="grabando"||v==="pidiendo")&&!aMano, parado=voz.caja.dataset.pausa==="1";
  onda.hidden=!graba; voz.caja.hidden=graba;
  hoja.dataset.voz=v; hoja.classList.toggle("en-pausa",parado);
  const r=voz.caja.querySelector(".voz-reloj"); tiempo.textContent=graba?(r&&!r.hidden?r.textContent:"0:00"):"";
  const [icono,nombre]=v==="grabando"?(parado?["seguir","Reanudar"]:["pausa","Pausar"]):["mic","Dictar"];
  if(pausa.dataset.i!==icono){pausa.dataset.i=icono;pausa.innerHTML=ICONOS[icono];}
  if(pausa.getAttribute("aria-label")!==nombre) pausa.setAttribute("aria-label",nombre);
  pausa.disabled=v==="pidiendo"||v==="transcribiendo";
  mandarB.disabled=!!caja.enviando;
  crecer();
  if(graba&&abierta()) animar();
}
function alPausa(){
  if(enVoz()==="reposo") voz.empezar();
  else if(voz.caja.dataset.pausa==="1") voz.reanudar();
  else voz.pausar();
  pintarMandos();
}
/* La onda: barras con la intensidad que oye el micro (`AnalyserNode`), que avanzan hacia la izquierda. Con «menos
   movimiento» no avanzan: la altura de todas dice el nivel de ahora, dos veces por segundo.
   Para que se note cuándo hay voz, el ruido de fondo se resta (`suelo` sigue al nivel más bajo) y sus barras salen
   tenues y casi planas; la voz normal llega a casi todo el alto. */
const quieta=matchMedia("(prefers-reduced-motion:reduce)");
let cuadro=0, niveles=[], ultimo=0, muestra=null, suelo=0;
function nivel(){
  const an=voz.analizador(); if(!an) return 0;
  if(!muestra||muestra.length!==an.fftSize) muestra=new Uint8Array(an.fftSize);
  an.getByteTimeDomainData(muestra);
  let s=0; for(const x of muestra) s+=((x-128)/128)**2;
  const rms=Math.sqrt(s/muestra.length);
  suelo=Math.min(rms,suelo+.0002,.04); /* baja al momento y sube despacio: el control de ganancia cambia el ruido */
  return Math.min(1,Math.max(0,rms-suelo*1.6-.006)/.11)**.8;
}
function animar(){
  if(cuadro) return;
  niveles=[]; ultimo=0; suelo=0;
  const paso=t=>{
    if(!abierta()||onda.hidden){cuadro=0;return;}
    cuadro=requestAnimationFrame(paso);
    const parado=voz.caja.dataset.pausa==="1";
    if(t-ultimo<(quieta.matches?500:60)) return;
    ultimo=t;
    const W=lienzo.clientWidth, H=lienzo.clientHeight, k=window.devicePixelRatio||1;
    if(!W) return;
    if(lienzo.width!==Math.round(W*k)){lienzo.width=Math.round(W*k);lienzo.height=Math.round(H*k);}
    const g=lienzo.getContext("2d"), n=Math.floor(W/5);
    if(!parado){
      const v=nivel(); lienzo.dataset.nivel=v.toFixed(2);
      if(quieta.matches) niveles=Array(n).fill(v); else niveles.push(v);
      niveles=niveles.slice(-n);
    }
    g.setTransform(k,0,0,k,0,0); g.clearRect(0,0,W,H);
    g.fillStyle=getComputedStyle(lienzo).color;
    niveles.forEach((v,i)=>{ const alto=Math.max(2,v*H); g.globalAlpha=v<.05?.35:1; g.fillRect(W-(niveles.length-i)*5,(H-alto)/2,3,alto); });
    g.globalAlpha=1;
  };
  cuadro=requestAnimationFrame(paso);
}
/* «X»: la nota no se manda y se tira, grabada o escrita, también mientras se transcribe o justo después de «enviar».
   Solo lo que ya va de camino al PC no se puede parar: ahí se cierra y sigue lo suyo. Cerrar de otra forma (Escape,
   cambiar de vista) sí deja el borrador. */
async function cancelar(){
  const c=caja;
  if(c.enviando&&c.fase==="enviando"){cerrar();return;}
  c.envio++; c.enviando=false; c.campo.readOnly=false; /* quien estuviera enviando ya no manda nada */
  c.pedido=false; c.lento=false; c.fase="";
  await c.voz.descartar(); /* solo lo de ahora: lo anterior que espera al PC sigue */
  if(!c.voz.vivo()){
    c.campo.value=""; c.ids.forEach(id=>SBN.apartados.quitar(id)); c.ids=[];
    c.campo.dispatchEvent(new Event("input",{bubbles:true}));
  }
  if(c===caja) cerrar();
}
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
  decir(`Enviado a ${nombreDe(a)}. Claude está en ello…`,"va");
  reloj=setTimeout(()=>mirar(sesion),1500);
}
/* Lo que se quedó guardado: cuando sale (o se rechaza, o se descarta), la línea deja de decir que espera. Si mientras
   tanto ya dice otra cosa o la persona la quitó, no se toca. */
async function alSalir(cid,a,texto){
  const mio=turno;
  const res=await window.BandejaExt.esperarEnvios([cid]);
  const sesion=(res.resp&&res.resp.session&&res.resp.session.id)||null;
  if(res.ok&&sesion){recordar(a,sesion);apuntar(a,sesion,texto);}
  if(turno!==mio) return;
  if(res.ok&&sesion) enviado(a,sesion);
  else if(res.error) decir("No se ha enviado. Está en «Pendiente de enviar».","mal");
  else decir(null);
}
async function enviar(){
  const c=caja;
  if(c.enviando) return;
  if(!c.voz.activo()) c.voz.cortar(); /* un micro pedido que aún no ha abierto se anula */
  if(!c.campo.value.trim()&&!c.voz.vivo()){cerrar();return;} /* sin nada que enviar */
  if(!existe(c.proyecto)){pintarProyectos();return;}
  const envio=++c.envio, anulado=()=>c.envio!==envio; /* lo anula la «X» */
  c.enviando=true; c.fallo=false; c.descartado=false; c.pedido=false; c.fase="transcribiendo"; fallo.hidden=true; mandarB.disabled=true;
  /* Qué se envía y a quién se decide al pulsar: después solo se añade la transcripción de su propio dictado. */
  c.porElegir=false; const a=c.proyecto; c.campo.readOnly=true; pintarProyectos();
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
  const tarda=setTimeout(()=>{ if(!anulado()&&c.enviando&&c.fase==="transcribiendo"){c.lento=true;if(c===caja) pintarProyectos();} },4000);
  try{
    const listo=await c.voz.acabar();
    if(anulado()) return;
    if(!c.fuera){
      if(!listo){c.pedido=true;falla("Tu dictado está guardado y se escribirá solo en cuanto se pueda. Envía entonces.");return;}
      await c.voz.terminado(false);
    }
    if(c.fuera) await c.voz.terminado(true);
    if(anulado()) return;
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
    c.fase="enviando"; c.campo.readOnly=false; c.lento=false; if(c===caja) pintarProyectos(); pintarMandos();
    if(c.fuera&&c.aviso===turno) contar(c,`Enviando a ${nombreDe(a)}…`,"va");
    const {r,sesion,cid}=await mandarA(a,texto,c.ids);
    /* Lo escrito mientras se enviaba se queda, con la hoja abierta. */
    const ahora=c.campo.value.trim();
    const queda=ahora===texto?"":ahora.startsWith(texto)?ahora.slice(texto.length).trim():c.campo.value;
    if(queda!==c.campo.value){
      c.campo.value=queda;
      const aviso=new Event("input",{bubbles:true});
      aviso.sbnQuitaDelante=ahora.startsWith(texto); /* lo quita la app, no la persona: el dictado en vivo solo se corre */
      c.campo.dispatchEvent(aviso);
    }
    c.ids.forEach(id=>SBN.apartados.quitar(id)); c.ids=[]; /* enviado: ya no hace falta guardarlo */
    c.enviando=false;
    if(c.fuera) recoger(c,true); else if(!c.campo.value&&!c.voz.vivo()) cerrar();
    clearTimeout(reloj);
    seguida=r?sesion:null;
    if(!r){decir("Guardado. Se enviará al volver la conexión.","va");if(cid) alSalir(cid,a,texto);return;}
    apuntar(a,sesion,texto);
    enviado(a,sesion);
  }catch(e){if(!anulado()) falla("No se ha enviado. Tu mensaje sigue aquí.");}
  finally{clearTimeout(tarda);if(!anulado()){c.lento=false;c.fase="";c.enviando=false;c.campo.readOnly=false;}if(c===caja){pintarProyectos();pintarMandos();}atender();pintarAparte();}
}
/* Cada nota o audio abre su propia conversación: cada petición es una tarea aparte. La última de cada proyecto se
   recuerda solo para que el dictado escriba bien sus nombres. Por la cola del móvil (`cid`): si la respuesta se pierde,
   se reintenta sin mandarlo dos veces. `r` null: queda guardado. */
async function mandarA(a,texto,recupera){
  let cid=null;
  const r=await SBN.apiSeguro("/api/sesiones",{cuerpo:{texto,scope:a},etiqueta:"Mensaje",texto,recupera,alGuardar:id=>{cid=id;}});
  const sesion=r&&r.session?r.session.id:null;
  recordar(a,sesion);
  return {r,sesion,cid};
}
function recordar(a,sesion){ guardar({ultimo:a,...(sesion?{sesiones:{...leer().sesiones,[a]:sesion}}:null)}); }

/* ---------- Lo que has pedido: cada petición y cómo va, al principio del Feed ---------- */
/* Sus preguntas y lo que entregue llegan al Feed como lo de cualquier conversación; esto es lo que dice, sin abrir el
   chat, si cada una está enviada, trabajando o lista. Se recuerda en este dispositivo: las 5 últimas, un día. */
const DIA=86400000, MAX_PETICIONES=5;
const peticiones=()=>(leer().peticiones||[]).filter(p=>p&&p.s&&Date.now()-p.at<DIA);
const ESTADOS={enviada:"Enviada",trabajando:"Trabajando",pregunta:"Te pregunta",lista:"Lista",mal:"No ha terminado"};
let lista=null, sondeo=0, mirando=false;
function apuntar(a,sesion,texto){
  if(!sesion) return;
  guardar({peticiones:[{s:sesion,a,texto:texto.slice(0,140),e:"enviada",at:Date.now()},...peticiones().filter(p=>p.s!==sesion)].slice(0,MAX_PETICIONES)});
  pintarPeticiones(); sondear(1500);
}
function quitarPeticion(s){ guardar({peticiones:peticiones().filter(p=>p.s!==s)}); pintarPeticiones(); }
function estadoDe(d){
  const run=(d.data.lastRun||{}).status, e=d.estado||{};
  if(e.enCola||!run||run==="queued") return "enviada";
  if(run==="running") return /*id*/"trabajando";
  if(e.pregunta) return "pregunta";
  return run==="done"?/*id*/"lista":"mal";
}
function sondear(ms){ clearTimeout(sondeo); sondeo=setTimeout(mirarPeticiones,ms); }
async function mirarPeticiones(){
  if(mirando||!peticiones().length) return;
  if(document.visibilityState==="hidden"){sondear(5000);return;}
  mirando=true;
  const preguntadas=new Set(peticiones().map(p=>p.s)); /* lo enviado después no está en esta respuesta */
  try{
    const todas=await SBN.api("/api/sesiones");
    const por=new Map(todas.map(d=>[d.id,d]));
    /* Una conversación que ya no está, o que la persona ocultó, sale de la lista. */
    guardar({peticiones:peticiones().flatMap(p=>{if(!preguntadas.has(p.s)) return [p]; const d=por.get(p.s); return !d||d.data.hiddenAt?[]:[{...p,e:estadoDe(d)}];})});
  }catch(e){}
  finally{mirando=false;}
  pintarPeticiones();
  /* Lo que no terminó puede reanudarse desde el chat o el PC: se sigue mirando, más despacio. */
  const quedan=peticiones();
  if(quedan.some(p=>p.e!=="lista"&&p.e!=="mal")) sondear(4000);
  else if(quedan.some(p=>p.e==="mal")) sondear(15000);
}
function filaPeticion(p){
  const color=(window.SBT.proyectos().find(s=>s.id===p.a)||{}).color||"#8f98a6";
  const punto=h("span",{class:"sb-pet-punto","aria-hidden":"true"}); punto.style.setProperty("--p",color);
  return h("li",{},
    h("button",{type:"button",class:"sb-pet-abre",onclick:()=>window.BandejaExt.abrirSesion(p.s)},punto,
      h("span",{class:"sb-pet-t"},h("span",{},p.texto),h("small",{},nombreDe(p.a))),h("span",{class:"sb-pet-e","data-e":p.e},ESTADOS[p.e]||ESTADOS.enviada)),
    h("button",{type:"button",class:"sb-pet-x","aria-label":"Quitar de la lista",onclick:()=>quitarPeticion(p.s)},"×"));
}
function pintarPeticiones(){
  const todas=raiz.classList.contains("hay-mic")?peticiones():[];
  const feed=[...document.querySelectorAll(".cj-feed")].find(f=>f.getClientRects().length);
  const antes=!!(lista&&lista.getClientRects().length);
  if(!todas.length){ if(lista){lista.remove();lista=null;} }
  else if(feed){
    const de=JSON.stringify([todas,todas.map(p=>nombreDe(p.a))]);
    if(!lista) lista=h("section",{class:"sb-pet","aria-label":"Lo que has pedido"});
    if(lista.dataset.de!==de){ lista.dataset.de=de; lista.replaceChildren(h("h2",{},"Lo que has pedido"),h("ul",{},...todas.map(filaPeticion))); }
    if(lista.parentElement!==feed) feed.prepend(lista);
  }
  if(dice&&antes!==!!(lista&&lista.getClientRects().length)) rayar();
}
/* Al volver al Feed se pregunta cómo va cada una. */
let vista=false;
new MutationObserver(()=>{
  pintarPeticiones();
  const ve=!!(lista&&lista.getClientRects().length);
  if(ve!==vista){ vista=ve; if(dice) rayar(); if(ve) sondear(0); }
}).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:["hidden"]});
document.addEventListener("click",e=>{
  const en=q=>e.target.closest&&e.target.closest(q);
  /* El botón de la barra solo abre: se envía desde el panel (abierto, el botón no se ve). */
  if(en("[data-micro]")){ if(!abierta()) abrir(); return; }
  if(abierta()&&en(grabando()?"[data-act]":"[data-view],[data-act]")&&!hoja.contains(e.target)) ocultar(); /* otra vista u otra hoja */
},true);
document.addEventListener("keydown",e=>{ if(e.key==="Escape"&&abierta()){ e.preventDefault(); e.stopPropagation(); cerrar(); } },true);
window.addEventListener("popstate",()=>{ if(abierta()) ocultar(); });
window.addEventListener("pagehide",()=>{ if(hoja){ respaldar(); voz.cortar(); } });
/* Lo que estaba por abrir el micro se anula: al volver a la app no se pone a grabar sola. */
document.addEventListener("visibilitychange",()=>{ if(hoja&&document.visibilityState==="hidden"){apertura++; if(!grabando()) voz.cortar();} });
window.addEventListener("sb-cola",pintarAparte);
/* Lo que otra pestaña empieza a apuntar con esta ya abierta: se queda a la espera por si se cierra. */
window.addEventListener("storage",e=>{ if(candados&&e.newValue!==null) heredar(e.key); });
window.addEventListener("sb-proyectos",alLlegar);
/* La sesión ha caducado: se suelta el micro y lo dictado se queda en el borrador para después de entrar. */
window.addEventListener("sb-sin-sesion",()=>{ caducada=true; if(!hoja) return; apertura++; if(abierta()) ocultar(); respaldar(); });
window.BandejaExt.alEntrar(()=>{ caducada=false; if(hoja) respaldar(); });
/* Cerrada la sesión, lo escrito no se queda en un dispositivo que se deja. */
window.addEventListener("sb-olvidar",()=>{ sesionCerrada=true; apuntes().forEach(k=>localStorage.removeItem(k)); });
estrecho.addEventListener("change",()=>{ if(abierta()) ocultar(); mirarOferta(); });
window.addEventListener("resize",colocar);
/* El hueco del botón sube el contenido sin cambiar el tamaño de nada: se apunta en <html>, que es lo que mira la tira de
   «Pendiente de enviar» para recolocarse sobre el cuadro. */
new MutationObserver(()=>{const hay=!!document.querySelector(".app.con-mic"), habia=raiz.classList.contains("hay-mic"), sigue=abierta()&&grabando(); if(hay&&!habia) mirarVoz(); if(hay&&!rescatado){rescatado=true;apuntes().forEach(heredar);} if(!hay&&abierta()&&!sigue) ocultar(); /* el Feed del ordenador se ha ido */ raiz.classList.toggle("hay-mic",hay||sigue);rotular(); alLlegar(); if((hay||sigue)!==habia){SBN.pintarPend();pintarAparte();}})
  .observe(document.getElementById("root"),{subtree:true,childList:true,attributes:true,attributeFilter:["class"]});
})();
