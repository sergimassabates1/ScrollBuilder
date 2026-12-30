// Día y noche de cualquier HTML, sin que quien lo escribe haga nada. No lo carga la web: hoja.py lo mete en cada
// HTML al servirlo, así vale también para los ya guardados. El visor lo pide al abrir (`#sbtema=oscuro`) o después
// (`postMessage({sbPon})`) y el documento contesta cómo se ve (`{sbTema}`). Primero se fuerzan sus reglas
// `prefers-color-scheme`; si aun así no queda como se pide (no trae ese tema), se invierten los colores, menos los
// de imágenes y vídeos. Cómo se ve lo dice el fondo de la página, salvo que otros lo tapen casi entero (sin contar la firma). Sin petición solo se pinta el fondo del que no trae ninguno: el marco
// es blanco y, con la app y el documento en oscuro, el navegador lo dejaría ver.
(function(){
var d=document.documentElement,quiere=null,regla=new Map(),puestas=[],suyo=d.style.colorScheme,
  mq=matchMedia("(prefers-color-scheme:dark)"),
  pincel=document.createElement("canvas").getContext("2d",{willReadFrequently:true});
function color(c){pincel.clearRect(0,0,1,1);pincel.fillStyle="#000";pincel.fillStyle=c;
  pincel.fillRect(0,0,1,1);return pincel.getImageData(0,0,1,1).data}
function luz(c){return(c[0]*299+c[1]*587+c[2]*114)/1000}
function reglas(lista,osc){for(var r of lista){
  if(r.media&&(regla.has(r)||/prefers-color-scheme/i.test(r.media.mediaText))){
    if(!regla.has(r))regla.set(r,r.media.mediaText);
    r.media.mediaText=osc===null?regla.get(r):regla.get(r).replace(
      /\(\s*prefers-color-scheme\s*:\s*(dark|light)\s*\)/gi,function(_,q){
        return(q.toLowerCase()==="dark")===osc?"(min-width:0px)":"(max-width:0px)"})}
  if(r.cssRules)reglas(r.cssRules,osc)}}
function nada(e){var s=getComputedStyle(e);return color(s.backgroundColor)[3]===0&&s.backgroundImage==="none"}
function pone(css){var e=document.createElement("style");e.textContent=css;document.head.append(e);puestas.push(e)}
function fondo(e){var s=getComputedStyle(e),c=color(s.backgroundColor);
  if(c[3]>127)return luz(c)<128;
  return/gradient/.test(s.backgroundImage)?luz(color(getComputedStyle(e===d?document.body:e).color))>=128:null}
function oscuro(){
  var base=fondo(document.body);if(base===null)base=fondo(d);
  var firma=document.querySelector("sb-firma"),fin=firma?firma.getBoundingClientRect().top+scrollY:0;
  var alto=fin>0?fin:Math.max(d.scrollHeight,1),tramos=new Array(200).fill(!!base),n=0;
  for(var e of document.body.querySelectorAll("*")){if(++n>3000)break;
    var r=e.getBoundingClientRect();
    if(r.width<innerWidth*.6||r.height<alto/200||getComputedStyle(e).position==="fixed")continue;
    var f=fondo(e);if(f===null)continue;
    var a=Math.round((r.top+scrollY)/alto*200),b=Math.round((r.bottom+scrollY)/alto*200);
    tramos.fill(f,Math.max(0,a),Math.max(0,b))}
  var otros=tramos.filter(function(x){return x!==!!base}).length;
  return otros>170?!base:!!base}
function aplicar(){
  puestas.forEach(function(e){e.remove()});puestas=[];
  d.style.colorScheme=suyo;
  for(var h of document.styleSheets){try{reglas(h.cssRules,quiere)}catch(_){}}
  var cs=getComputedStyle(d).colorScheme,meta=document.querySelector('meta[name="color-scheme" i]');
  if(cs==="normal"&&meta)cs=meta.content;
  if(quiere!==null&&/dark/.test(cs)&&/light/.test(cs))d.style.colorScheme=quiere?"dark":"light";
  if(nada(d)&&nada(document.body))pone("html{background-color:Canvas!important}");
  var es=oscuro();
  if(quiere!==null&&es!==quiere){
    pone("html{filter:invert(1) hue-rotate(180deg)!important}"+
      "img,video,iframe,svg image,sb-firma{filter:invert(1) hue-rotate(180deg)!important}");
    es=quiere}
  if(parent!==window)parent.postMessage({sbTema:es?"oscuro":"claro"},"*")}
function pedir(t){quiere=t==="oscuro"?true:t==="claro"?false:null;aplicar()}
addEventListener("message",function(ev){
  if(parent!==window&&ev.source===parent&&ev.data&&"sbPon" in ev.data)pedir(ev.data.sbPon)});
mq.addEventListener("change",aplicar);addEventListener("load",aplicar);
pedir((/[#&]sbtema=(claro|oscuro)/.exec(location.hash)||[])[1])})()
