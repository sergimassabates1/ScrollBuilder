(function(){
"use strict";
/* Espacios (ADR-039, Enmienda 10): un plugin instalado puede poner su propio menú, inicio y colores en toda la app, si la
   persona lo activa. Aquí está cuál hay puesto en este dispositivo y cómo se sale. Reglas:
   - solo datos de una lista cerrada (el núcleo ya los comprobó; los colores se vuelven a mirar aquí);
   - nada se quita: lo que un espacio no pone en su barra sigue en «Más»;
   - siempre se puede volver: el botón es de la app, `/#normal` lo quita al abrir, un plugin quitado o roto lo apaga, y si la
     página se colgó con el espacio puesto, la siguiente carga arranca en la vista habitual. */
const ELEGIDO="sb-espacio", ORIGEN="sb-espacio-origen", LATIDO="sb-espacio-latido", CADA=2000, MUERTO=7000;
const VISTA={chat:"chat",feed:"cartas",directo:"directo",tareas:"todas"};
const COLOR=/^#[0-9a-f]{6}$/i, ID=/^[a-z0-9-]{2,38}$/;
const TOKEN={acento:"--accent",fondo:"--bg",panel:"--panel"};
const leer=(a,k)=>{try{return a().getItem(k);}catch(e){return null;}};
const poner=(a,k,v)=>{try{if(v===null)a().removeItem(k);else a().setItem(k,v);}catch(e){}};
const L=()=>localStorage, SS=()=>sessionStorage;

/* El espacio de un plugin de la lista del núcleo, listo para la barra; null si no trae o no se puede abrir. */
function de(p){
  const e=p&&p.espacio;
  if(!e||!ID.test(p.id)||p.bloqueado||p.error||!Array.isArray(e.barra)) return null;
  const barra=e.barra.map(b=>[b.vista==="plugin"?"p-"+p.id:VISTA[b.vista],String(b.nombre||"").slice(0,14)]).filter(b=>b[0]&&b[1]);
  return barra.length?{id:p.id,de:p.de,nombre:String(p.nombre||p.id).slice(0,40),barra,colores:e.colores||null}:null;
}
/* Los colores como variables de la app, por tema. El doble `:root` gana a los de `styles.css`. */
function css(colores){
  const tema=t=>{const c=(colores&&colores[t])||{};
    return Object.keys(TOKEN).filter(k=>COLOR.test(c[k]||"")).map(k=>TOKEN[k]+":"+c[k]+";"+(k==="acento"?"--accent-soft:"+c[k]+"24;--s-done:"+c[k]+";":"")).join("");};
  const claro=tema("claro"), oscuro=tema("oscuro");
  return (claro?`@media not (prefers-color-scheme:dark){:root:root:not([data-theme="dark"]){${claro}}}:root:root[data-theme="light"]{${claro}}`:"")
    +(oscuro?`@media (prefers-color-scheme:dark){:root:root:not([data-theme="light"]){${oscuro}}}:root:root[data-theme="dark"]{${oscuro}}`:"");
}
/* ¿Se colgó la última vez? En esta pestaña, si se recarga y quedó la marca (al salir bien se borra) o la marca es vieja;
   una reciente sin recargar es una pestaña duplicada, que copia la de su origen. En otra, si su latido lleva un rato
   parado: una pestaña sana con el espacio abierto sigue latiendo. */
const viejo=(latido,ahora)=>Number(latido)>0&&ahora-Number(latido)>MUERTO;
const colgada=(aqui,latido,ahora,recarga)=>(!!aqui&&(!!recarga||viejo(aqui,ahora)))||viejo(latido,ahora);
const recargada=()=>{try{return performance.getEntriesByType("navigation")[0].type==="reload";}catch(e){return false;}};
const esNormal=()=>(location.hash||"").toLowerCase()==="#normal";

const E={
  activo:null, aviso:"", oyentes:[], timer:0,
  elegido(){const id=leer(L,ELEGIDO);return id&&ID.test(id)?id:null;},
  /* Al cargar la página, antes de que exista ningún marco. */
  arrancar(){
    if(esNormal()){ poner(L,ELEGIDO,null); poner(SS,"sb-vista",null); try{history.replaceState(null,"",location.pathname+location.search);}catch(e){} }
    else if(this.elegido()&&colgada(leer(SS,LATIDO),leer(L,LATIDO),Date.now(),recargada())){
      poner(L,ELEGIDO,null); poner(SS,"sb-vista",null);
      this.aviso="El espacio no se cerró bien la última vez. Has vuelto a Scroll Builder.";
    }
    this.marcar(false);
  },
  /* La lista de instalados manda. Se llama solo cuando el núcleo la ha dado: un corte de red no cambia nada. */
  aplicar(plugins){
    const id=this.elegido(), era=leer(L,ORIGEN);
    let nuevo=id?de(plugins.find(p=>p.id===id)):null;
    if(nuevo&&era&&nuevo.de&&era!==nuevo.de) nuevo=null; /* el mismo id, pero es otro plugin: no hereda el sí */
    if(id&&!nuevo) poner(L,ELEGIDO,null); /* se quitó, se bloqueó, se cambió o ya no trae espacio */
    else if(nuevo&&nuevo.de) poner(L,ORIGEN,nuevo.de); /* el elegido antes de apuntar el origen lo toma ahora */
    return this.cambiar(nuevo);
  },
  entrar(p){ const n=de(p); if(!n) return false; poner(L,ELEGIDO,n.id); poner(L,ORIGEN,n.de||null); this.cambiar(n); return true; },
  salir(){ poner(L,ELEGIDO,null); return this.cambiar(null); },
  cambiar(n){
    if(JSON.stringify(n)===JSON.stringify(this.activo)) return false;
    this.activo=n;
    let s=document.getElementById("sb-espacio-colores");
    if(n&&n.colores){ if(!s){s=document.createElement("style");s.id="sb-espacio-colores";document.head.appendChild(s);} s.textContent=css(n.colores); }
    else if(s) s.remove();
    this.marcar(!!n);
    return true;
  },
  /* El latido: con la página a la vista y el espacio puesto. Oculta o cerrada como toca, no hay marca (el móvil mata
     las páginas ocultas sin avisar, y eso no es un cuelgue). */
  marcar(si){
    clearInterval(this.timer); this.timer=0;
    const late=()=>{const t=String(Date.now());poner(L,LATIDO,t);poner(SS,LATIDO,t);};
    if(si&&document.visibilityState!=="hidden"){ late(); this.timer=setInterval(late,CADA); }
    else { poner(L,LATIDO,null); poner(SS,LATIDO,null); }
  },
  inicio(){return this.activo?this.activo.barra[0][0]:null;},
  nombre(vista){const b=this.activo&&this.activo.barra.find(x=>x[0]===vista);return b?b[1]:null;}
};
/* `/#normal` escrito en una pestaña ya abierta: el navegador no recarga, así que se hace aquí. Va antes que el oyente de la
   app (tablero.js), que borraría el hash. */
const irANormal=ev=>{
  if(!esNormal()) return;
  ev.stopImmediatePropagation();
  poner(L,ELEGIDO,null); poner(SS,"sb-vista",null);
  try{history.replaceState(null,"",location.pathname+location.search);}catch(e){}
  location.reload();
};
window.addEventListener("popstate",irANormal); /* llega antes que hashchange */
window.addEventListener("hashchange",irANormal);
window.addEventListener("pagehide",()=>E.marcar(false));
window.addEventListener("pageshow",()=>E.marcar(!!E.activo));
document.addEventListener("visibilitychange",()=>E.marcar(!!E.activo));
window.SBESP=Object.assign(E,{de,css,colgada});
E.arrancar();
})();
