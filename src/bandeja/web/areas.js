/* Áreas de una tarea (ADR-044): la única fuente de nombres y siglas en la web, la misma tabla que
   `areas.py`. Los cargos antiguos siguen en los datos y aquí se traducen a su área. */
(function(){
"use strict";
const LISTA=[["tech","Tech","Tech"],["producto","Producto","Prod"],["marketing","Marketing","Mkt"],["legal","Legal","Legal"],
  ["finanzas","Finanzas","Fin"],["datos","Datos","Datos"],["operaciones","Operaciones","Ops"],["coordinacion","Coordinación","Coor"]];
const POR_ROL={cto:"tech",cpo:"producto",disenador:"producto",cmo:"marketing",clo:"legal",cfo:"finanzas",cdo:"datos",coo:"operaciones",cos:"coordinacion"};
const OTROS={"chief of staff":"coordinacion","diseñador":"producto"};
const own=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
const fila=id=>LISTA.find(a=>a[0]===id);
const nombreArea=id=>{const a=fila(id);return a?a[1]:"";};
/* «CTO», «cto» o «Chief of Staff» → el nombre de su área; un nombre propio, tal cual. */
function nombre(texto){
  const k=String(texto||"").trim().toLowerCase();
  const id=own(POR_ROL,k)?POR_ROL[k]:own(OTROS,k)?OTROS[k]:"";
  return id?nombreArea(id):String(texto||"");
}
/* El sufijo de un responsable (`web-cto`) como se enseña: su área o, si no es un rol, en mayúsculas. */
function deSufijo(suf){const n=nombre(suf);return n===suf?String(suf).toUpperCase():n;}
const sigla=n=>{const a=LISTA.find(x=>x[1]===n);return a?a[2]:"";};
const explicita=t=>typeof t.area==="string"&&fila(t.area)?t.area:"";
/* `area` con otro valor es la zona de un proyecto (`scope.areas`): no cuenta y no se toca. */
const esZona=t=>!!t.area&&!explicita(t);
function areaDe(t){
  const rol=String(t.owner||"").split("-").pop();
  return explicita(t)||(own(POR_ROL,rol)?POR_ROL[rol]:"");
}
const esCoordinacion=id=>/(^|-)cos$/.test(String(id||""));
globalThis.SBAreas={LISTA,POR_ROL,nombre,nombreArea,deSufijo,sigla,areaDe,esZona,esCoordinacion};
})();
