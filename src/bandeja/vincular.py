"""`scrollbuilder vincular`: vincular este equipo a una cuenta (Google…) cuando todavía no hay
usuario ni servidor en marcha. Lo usa la ventana del instalador (`setup.sh`).

Hace lo mismo que Ajustes → Cuenta (PKCE, un solo uso), con un servidor de un momento en el puerto
de la app, que solo escucha en 127.0.0.1 y solo atiende la vuelta del servicio. No abre ningún
navegador: imprime `@url <dirección>` y lo abre quien lo llama.

La cuenta queda como única forma de entrar (`sinPassword`): quien lo llama crea el usuario con una
contraseña al azar, y en Ajustes → Cuenta se pone una propia antes de poder desvincular.
"""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from bandeja import i18n
from bandeja.cuentas import CUERPO_MAX, SIN_RASTRO, Cuentas, ErrorCuenta

ESPERA_S = 600

PAGINA = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta name="color-scheme" content="light dark"><title>Scroll Builder</title>
<body style="font:16px system-ui;text-align:center;margin:20vh 24px"><p id="t">…</p><script>
const d = new URLSearchParams(location.hash.slice(1));
history.replaceState(null, "", location.pathname);
fetch("/cuenta/canje", {method: "POST", headers: {"content-type": "application/json"},
  body: JSON.stringify({codigo: d.get("codigo"), estado: d.get("estado")})})
  .then((r) => r.json()).then((r) => { document.getElementById("t").textContent = r.texto; });
</script>"""


def vincular(
    cuentas: Cuentas,
    puerto: int,
    nombre: str,
    *,
    cancelable: bool = False,
    espera: float = ESPERA_S,
) -> bool:
    """Imprime la dirección, espera la vuelta y guarda la vinculación. False si no sale."""
    origen = f"http://127.0.0.1:{puerto}"
    fin = threading.Event()
    hecho: list[bool] = []
    navegador = ""

    class Vuelta(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return  # la petición lleva el código: nada al registro

        def _responder(self, estado: int, tipo: str, cuerpo: str) -> None:
            datos = cuerpo.encode()
            self.send_response(estado)
            self.send_header("Content-Type", f"{tipo}; charset=utf-8")
            self.send_header("Content-Length", str(len(datos)))
            for k, v in SIN_RASTRO.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(datos)

        def _es_local(self) -> bool:  # sin nombres ajenos que apunten aquí (DNS rebinding)
            return self.headers.get("host", "") == f"127.0.0.1:{puerto}"

        def do_GET(self) -> None:
            if not self._es_local() or self.path.split("?")[0] != "/cuenta/vuelta":
                self._responder(404, "text/plain", "")
                return
            self._responder(200, "text/html", PAGINA)

        def do_POST(self) -> None:
            largo = int(self.headers.get("content-length") or 0)
            tipo = self.headers.get("content-type", "").split(";")[0].strip()
            if (
                not self._es_local()
                or self.path != "/cuenta/canje"
                or tipo != "application/json"
                or not 0 < largo <= CUERPO_MAX
            ):
                self._responder(404, "text/plain", "")
                return
            try:
                d = json.loads(self.rfile.read(largo))
                intento = cuentas.tomar(str(d.get("estado") or ""), navegador)
                cuentas.canjear(intento, str(d.get("codigo") or ""), nombre)
            except ErrorCuenta as exc:
                self._responder(exc.status, "application/json", json.dumps({"texto": exc.detalle}))
                return
            except (ValueError, AttributeError):
                self._responder(400, "application/json", "{}")
                return
            cuentas.marcar(sinPassword=True, abrirFuera=True)
            listo = i18n.t("Listo. Vuelve a la ventana del instalador.")
            self._responder(200, "application/json", json.dumps({"texto": listo}))
            hecho.append(True)
            fin.set()

    try:
        servidor = ThreadingHTTPServer(("127.0.0.1", puerto), Vuelta)
    except OSError as exc:
        print(f"vincular: {exc}", flush=True)
        return False
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        url, navegador = cuentas.iniciar("vincular", origen, nombre, origen, "127.0.0.1")
        print(f"@url {url}", flush=True)
        if cancelable:
            # Exactamente los bytes de la orden: lo que venga detrás es de quien nos llamó.
            def atender() -> None:
                try:  # la orden, o nada: la entrada cerrada es la ventana cerrada
                    os.read(0, len(b"cancel\n"))
                finally:
                    fin.set()

            threading.Thread(target=atender, daemon=True).start()
        fin.wait(espera)
    except ErrorCuenta as exc:
        print(f"vincular: {exc.detalle}", flush=True)
    finally:
        servidor.shutdown()
        servidor.server_close()
    return bool(hecho)
