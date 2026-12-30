// Día y noche de cualquier HTML, sin que quien lo escribe haga nada. No lo carga la web: hoja.py lo mete en cada
// HTML al servirlo, así vale también para los ya guardados. El visor lo pide al abrir (`#sbtema=oscuro`) o después
// (`postMessage({sbPon})`) y el documento contesta cómo se ve (`{sbTema}`). Primero se fuerzan sus reglas
// `prefers-color-scheme`; si aun así no queda como se pide (no trae ese tema), se invierten los colores, menos los
// de imágenes y vídeos. Sin petición, no se toca nada.
(function(){
var d=document.documentElement,quiere=null,regla=new Map(),hoja=null,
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
function detras(e){for(;e;e=e.parentElement){var s=getComputedStyle(e),c=color(s.backgroundColor);
  if(c[3]>127)return luz(c)<128;
  if((e===document.body||e===d)&&/gradient/.test(s.backgroundImage))
    return luz(color(getComputedStyle(document.body).color))>=128}
  return getComputedStyle(d).colorScheme==="dark"||
    (/dark/.test(getComputedStyle(d).colorScheme)&&(quiere===null?mq.matches:quiere))}
function oscuro(){var n=0,t=0;for(var x of[.1,.5,.9])for(var y of[.1,.5,.9]){
  var e=document.elementFromPoint(innerWidth*x,innerHeight*y);
  if(e){t++;if(detras(e))n++}}
  return t?n*2>t:detras(document.body)}
function aplicar(){
  if(hoja){hoja.remove();hoja=null}
  d.style.removeProperty("color-scheme");
  for(var h of document.styleSheets){try{reglas(h.cssRules,quiere)}catch(_){}}
  if(quiere!==null){var cs=getComputedStyle(d).colorScheme;
    if(/dark/.test(cs)&&/light/.test(cs))d.style.colorScheme=quiere?"dark":"light"}
  var es=oscuro();
  if(quiere!==null&&es!==quiere){
    var liso=[d,document.body].every(function(e){var s=getComputedStyle(e);
      return color(s.backgroundColor)[3]===0&&s.backgroundImage==="none"});
    hoja=document.createElement("style");
    hoja.textContent="html{filter:invert(1) hue-rotate(180deg)!important"+
      (liso?";background:"+(es?"#000":"#fff")+"!important":"")+"}"+
      "img,video,iframe,svg image,sb-firma{filter:invert(1) hue-rotate(180deg)!important}";
    document.head.append(hoja);es=quiere}
  if(parent!==window)parent.postMessage({sbTema:es?"oscuro":"claro"},"*")}
function pedir(t){quiere=t==="oscuro"?true:t==="claro"?false:null;aplicar()}
addEventListener("message",function(ev){
  if(parent!==window&&ev.source===parent&&ev.data&&"sbPon" in ev.data)pedir(ev.data.sbPon)});
mq.addEventListener("change",aplicar);addEventListener("load",aplicar);
pedir((/[#&]sbtema=(claro|oscuro)/.exec(location.hash)||[])[1])})()
