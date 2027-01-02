// Cerrar un HTML tirando de él, como una imagen. El visor no ve los dedos sobre su marco, así que se los cuenta este
// guion (hoja.py lo mete en cada HTML al servirlo): un arrastre vertical que ya no puede recorrer nada, desde el
// principio hacia abajo o desde el final hacia arriba, mueve el visor (`{sbTirar}`) y al soltar decide (`{sbSoltar}`).
// Solo cuando el visor lo pide (`{sbVisor}`): en las tarjetas, el dedo sigue siendo de la lista de debajo.
// `overscroll-behavior` evita que el navegador tome el sobrante por «recargar la página». Los gestos que la propia
// página se queda (`preventDefault`, `touch-action: none`, deslizadores) no se tocan.
(function(){
if(parent===window)return;
// Un vídeo a todo el ancho no cabe en un móvil tumbado: se encoge hasta verse entero.
var estilo=document.createElement("style");
estilo.textContent="@media (orientation:landscape) and (max-height:500px){video{max-height:100vh!important;object-fit:contain}}";
document.documentElement.append(estilo);
var g=null,puesto=false;
function recorre(n,dy){var r=document.scrollingElement||document.documentElement;
  for(;n&&n!==r&&n!==document.body;n=n.parentElement){
    if(/auto|scroll/.test(getComputedStyle(n).overflowY)&&queda(n,dy,n.clientHeight))return true}
  return queda(r,dy,r.clientHeight)||(document.body!==r&&
    /auto|scroll/.test(getComputedStyle(document.body).overflowY)&&queda(document.body,dy,document.body.clientHeight))}
function queda(n,dy,alto){return dy>0?n.scrollTop>0:n.scrollTop+alto<n.scrollHeight-1}
function suyo(n){for(;n&&n.nodeType===1;n=n.parentElement){
  if(getComputedStyle(n).touchAction==="none"||n.matches("input[type=range],textarea,[draggable=true]"))return true}
  return false}
function soltar(cancelado){
  if(g&&g.tira)parent.postMessage({sbSoltar:{dy:g.dy,v:g.v,cancelado:cancelado}},"*");
  g=null}
function baja(ev){
  if(ev.touches.length!==1){soltar(true);return}
  var t=ev.touches[0],n=ev.target.nodeType===1?ev.target:ev.target.parentElement;
  g=suyo(n)?null:{x:t.screenX,y:t.screenY,n:n,tira:null,dy:0,v:0,ult:t.screenY,t:ev.timeStamp}}
function mueve(ev){
  if(!g||ev.touches.length!==1)return;
  var t=ev.touches[0],dx=t.screenX-g.x,dy=t.screenY-g.y;
  if(g.tira===null){
    if(!dx&&!dy)return;
    g.tira=!ev.defaultPrevented&&ev.cancelable&&Math.abs(dy)>Math.abs(dx)&&!recorre(g.n,dy)}
  if(!g.tira)return;
  if(ev.cancelable)ev.preventDefault();
  if(ev.timeStamp>g.t){g.v=(t.screenY-g.ult)/(ev.timeStamp-g.t);g.ult=t.screenY;g.t=ev.timeStamp}
  g.dy=dy;parent.postMessage({sbTirar:dy},"*")}
function pone(){
  if(puesto)return;puesto=true;
  document.documentElement.style.overscrollBehavior="none";
  addEventListener("touchstart",baja,{passive:true});
  addEventListener("touchmove",mueve,{passive:false});
  addEventListener("touchend",function(){soltar(false)});
  addEventListener("touchcancel",function(){soltar(true)})}
addEventListener("message",function(ev){if(ev.source===parent&&ev.data&&ev.data.sbVisor)pone()})})()
