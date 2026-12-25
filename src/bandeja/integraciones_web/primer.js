"use strict";
// Las filas «Imágenes» y «Gmail» del paso «Elige tus herramientas» de «Empieza por aquí». Se carga al entrar; la
// vista de Integraciones, solo al abrirla: por eso la ficha que hay que abrir se deja apuntada. textContent siempre.
(function () {
  if (!window.SBHERR) return;
  const { api } = window.SBN;
  let provs = [];
  const ir = (id) => { window.SB_ABRIR_INTEGRACION = id || null; window.BandejaExt.irA("integraciones"); };
  window.SBHERR.anadir({
    leer: () => api("/api/integraciones").then((d) => { provs = d.proveedores; }).catch(() => null),
    filas: () => {
      const imagen = provs.find((p) => p.activo), gmail = provs.find((p) => p.id === "gmail");
      const si = !!gmail && gmail.estado === "conectado";
      return [provs.length ? { id: "imagenes", nombre: "Imágenes", valor: imagen ? imagen.nombre : "Sin elegir", accion: imagen ? "Cambiar" : "Elegir", ir: () => ir("comparar") } : null,
        gmail ? { id: "gmail", nombre: "Gmail", valor: si ? "Conectado" : "Sin conectar", accion: si ? "Cambiar" : "Conectar", ir: () => ir("gmail") } : null].filter(Boolean);
    },
  });
})();
