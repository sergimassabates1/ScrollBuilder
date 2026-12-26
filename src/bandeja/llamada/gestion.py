"""Conversaciones e integraciones por voz en la llamada en directo

Dos herramientas de la voz, con la lógica del lado servidor. El servidor **no cambia nada**:
resuelve de qué hablaba la persona, valida y devuelve el plan (`http`: la petición exacta a una ruta
que ya existe, `deshacer`: las que lo revierten, `espera_s`, `confirmar`). La web lo ejecuta con la
sesión de la persona (`llamada-live-herramientas.js`), así que cada cambio pasa por las mismas
validaciones que el botón.

- `conversaciones`: buscar (N0); fijar, ocultar, volver a mostrar, renombrar y abrir una nueva (N1:
  se deshacen con «deshaz»; la nueva gasta cuota y se retiene `ESPERA_S`: «cancela» la para); parar un run (N2: pide
  «sí»).
- `integraciones`: estado y gasto (N0), probar y activar/desactivar (N1), subir o bajar el tope de
  gasto (N2: es dinero). Conectar o renovar es pegar una clave: solo pantalla (N3). Desconectar
  (borrar la clave) no se hace por voz: solo se desactiva.

Reglas: la voz nunca dicta ni lee una clave, ni la cuenta de correo ni el texto de un error del
proveedor (puede nombrar a una persona o una clave); de una integración solo cuenta nombre, estado,
gasto y tope.

El paquete no importa nada de quien lo usa: el nombre de la persona viene de
`mazo_preferencias.registrar_usuario`, y las integraciones que una extensión suma (la voz, por
ejemplo) entran como los `id` de su registro de Integraciones (`declaraciones(proys,
integraciones)`); el estado de cada una se lee de las filas que da quien arma `Gestion`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

from bandeja import i18n, mazo_preferencias, mazo_voz, uso
from bandeja.imagen.catalogo import integraciones_imagen
from bandeja.integraciones import Integracion, Integraciones, ids_ordenados
from bandeja.llamada import herramientas as hv
from bandeja.llamada.ganchos import AporteLlamada
from bandeja.opencode import PROVEEDORES as _OPENCODE
from bandeja.store import Store

ESPERA_S = hv.ESPERA_S
ACCIONES_CONVERSACION = (
    "buscar",
    "fijar",
    "quitar_fija",
    "ocultar",
    "mostrar",
    "renombrar",
    "nueva",
    "parar",
)
ACCIONES_INTEGRACION = (
    "estado",
    "probar",
    "activar",
    "desactivar",
    "tope",
    "conectar",
    "desconectar",
)
BUSQUEDA_MAX = 3  # resultados que se leen en voz alta
TITULO_NUEVO_MAX = 120
TOPE_MAX_EUR = 1000.0
PANTALLA_CLAVES = "ajustes"  # Ajustes, Integraciones: donde se pegan y se borran las claves
SUSCRIPCION = "claude"  # la suscripción de Claude: no es una integración con clave, solo se lee
_ESTADO = {
    "conectado": "conectada",
    "sin-clave": "sin clave",
    "error": "con un fallo en la última prueba",
    "sin-datos": "sin datos todavía",
}
# Lo que un proveedor puede devolver al probar y se parece a una clave: nunca llega a la voz.
_SECRETO = re.compile(r"[A-Za-z0-9_\-./+=]{24,}")


def sin_secretos(texto: Any, maximo: int = 110) -> str:
    """El detalle de una prueba, recortado y sin nada que parezca una clave o un enlace."""
    limpio = _SECRETO.sub("…", str(texto or ""))
    return hv.corto(limpio, maximo)


def _eur(valor: Any) -> str:
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return "?"
    return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " €"


def _peticion(url: str, metodo: str, cuerpo: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"url": url, "metodo": metodo, "cuerpo": cuerpo if cuerpo is not None else {}}


def ids_integraciones(extra: Sequence[Integracion] = ()) -> list[str]:
    """Los `id` que acepta `integraciones`: la suscripción de Claude y, en el orden de la pantalla
    de Integraciones, las de imágenes, OpenCode, las que suman las extensiones (`extra`) y el
    correo. Sale del mismo catálogo que la pantalla, no de una lista aparte."""
    return [SUSCRIPCION, *ids_ordenados([*integraciones_imagen(), *extra])]


def declaraciones(
    proys: list[dict[str, str]], integraciones: Sequence[str] | None = None
) -> list[dict[str, Any]]:
    """Las herramientas de este módulo, para el setup de la llamada en directo.

    `integraciones`: los `id` entre los que elige `integraciones` (`ids_integraciones`); sin ellos,
    los del paquete."""
    quien = mazo_preferencias.nombre_usuario()
    de_quien = "del usuario" if quien == "el usuario" else f"de {quien}"
    ids = list(integraciones) if integraciones is not None else ids_integraciones()
    return [
        {
            "name": "conversaciones",
            "description": (
                "Gestiona las conversaciones de Scroll Builder. `buscar` las que hablaron de algo "
                "(en `texto`: palabras de lo que se dijo o del título); `fijar` / `quitar_fija`; "
                "`ocultar` / `mostrar` (no se borra nada); `renombrar` (nuevo título en `texto`); "
                "`nueva` abre una conversación nueva en un `proyecto`, con el primer mensaje "
                f"{de_quien} en `texto`; `parar` corta lo que está haciendo el agente de una "
                f"conversación (te devuelve una pregunta: cuando {quien} diga «sí», llama a "
                "`mazo` con "
                "`confirmar`). Sin `ref`, `id` ni `posicion` actúa sobre la conversación abierta "
                "(«esta»). Cuenta solo lo que devuelva; «cancela» (lo que aún espera) o «deshaz» (lo ya hecho) es `mazo` con "
                "`deshacer`."
            ),
            "parameters": {
                "type": "OBJECT",
                "properties": {
                    "accion": {
                        "type": "STRING",
                        "description": "Qué hacer.",
                        "enum": list(ACCIONES_CONVERSACION),
                    },
                    "ref": {"type": "STRING", "description": "Palabras de su título."},
                    "id": {
                        "type": "STRING",
                        "description": "El id que dio `consultar` o `buscar`.",
                    },
                    "posicion": {"type": "INTEGER", "description": "1 es la más reciente."},
                    "proyecto": {
                        "type": "STRING",
                        "description": "Con `nueva`: el proyecto. Con otras, restringe `posicion`.",
                        "enum": [p["id"] for p in proys],
                    },
                    "texto": {
                        "type": "STRING",
                        "description": "Con `buscar`: lo que busca. Con `renombrar`: el título "
                        f"nuevo. Con `nueva`: el primer mensaje {de_quien}.",
                    },
                },
                "required": ["accion"],
            },
        },
        {
            "name": "integraciones",
            "description": (
                "Las integraciones de Scroll Builder (proveedores de imagen, de modelos, de voz, "
                "correo y la suscripción de Claude). `estado` cuenta cómo están y cuánto "
                "llevan gastado (sin `integracion`, todas); `probar` hace una llamada mínima; "
                "`activar` / `desactivar` una de imagen (la clave se conserva; solo una está "
                "activa); `tope` fija su tope de gasto mensual en `importe` euros (te devuelve una "
                f"pregunta: cuando {quien} diga «sí», llama a `mazo` con `confirmar`); `conectar` y "
                "`desconectar` NO se hacen por voz: llévalo a la pantalla de Ajustes. «Deshaz» "
                "tras un cambio es `mazo` con `deshacer`. Nunca lees ni dictas una clave."
            ),
            "parameters": {
                "type": "OBJECT",
                "properties": {
                    "accion": {
                        "type": "STRING",
                        "description": "Qué hacer.",
                        "enum": list(ACCIONES_INTEGRACION),
                    },
                    "integracion": {
                        "type": "STRING",
                        "description": "Cuál, por su id o su nombre.",
                        "enum": ids,
                    },
                    "importe": {
                        "type": "NUMBER",
                        "description": "Con `tope`: el tope mensual en euros.",
                    },
                },
                "required": ["accion"],
            },
        },
    ]


def declaraciones_de_voz(
    proys: list[dict[str, str]],
    aporte: AporteLlamada | None = None,
    integraciones: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """Las herramientas de la voz que trae el paquete, en su orden: las del Mazo, las
    conversaciones y las preferencias (`herramientas.declaraciones`), `conversaciones` e
    `integraciones` (este módulo) y, **al final**, las de las extensiones (`aporte.herramientas`).
    Ese orden es el del prompt de la llamada, que se compara byte a byte."""
    ext = aporte or AporteLlamada()
    propias = hv.declaraciones(proys, replace(ext, herramientas=()))
    return [
        *propias,
        *declaraciones(proys, integraciones),
        *(dict(h.declaracion) for h in ext.herramientas),
    ]


def filas_integraciones(
    store: Store, integraciones: Integraciones | None, ahora: datetime
) -> list[dict[str, Any]]:
    """Las integraciones sin su clave (la misma lectura que `GET /api/integraciones`), con la
    suscripción de Claude delante (`soloLectura`: no tiene clave que pegar)."""
    filas = integraciones.filas(ahora) if integraciones else []
    semanal = uso.leer(store, ahora)
    ventana = semanal["windows"].get(uso.VENTANA_SEMANAL) or {}
    claude = {
        "id": SUSCRIPCION,
        "nombre": "Claude",
        "tipo": "suscripcion",
        "soloLectura": True,
        "estado": "conectado" if semanal.get("at") else "sin-datos",
        "uso": {"semanal": ventana.get("utilization")},
    }
    return [claude, *filas]


class Gestion:
    def __init__(
        self,
        store: Store,
        *,
        ahora: Callable[[], datetime],
        filas: Callable[[], list[dict[str, Any]]],
        buscador: Any,
        scopes: Any = None,
    ) -> None:
        self.store = store
        self.ahora = ahora
        self.filas = filas
        self.buscador = buscador
        self.nombres = {
            str(sid): str(getattr(cfg, "name", None) or sid) for sid, cfg in (scopes or {}).items()
        }

    # --- conversaciones ------------------------------------------------------------------------

    def _nombre(self, scope: Any) -> str:
        return self.nombres.get(str(scope), str(scope or "sin proyecto"))

    def _titulo(self, datos: dict[str, Any], maximo: int = 70) -> str:
        return hv.corto(datos.get("title") or "Sin título", maximo)

    def conversaciones(self, body: dict[str, Any]) -> dict[str, Any]:
        accion = body.get("accion")
        if accion not in ACCIONES_CONVERSACION:
            raise ValueError("accion debe ser una de: " + ", ".join(ACCIONES_CONVERSACION))
        if accion == "buscar":
            return self._buscar(body)
        if accion == "nueva":
            return self._nueva(body)
        elegida = self._elegir(body)
        if isinstance(elegida, dict):
            return elegida
        sid, datos = elegida
        titulo = self._titulo(datos)
        if accion in ("fijar", "quitar_fija", "ocultar", "mostrar"):
            return self._estado(accion, sid, datos, titulo)
        if accion == "renombrar":
            return self._renombrar(sid, datos, titulo, body)
        return self._parar(sid, titulo)

    def _elegir(self, body: dict[str, Any]) -> tuple[str, dict[str, Any]] | dict[str, Any]:
        """La conversación de la que habla la persona: `id`, título, posición o la abierta."""
        proyecto = body.get("proyecto") if isinstance(body.get("proyecto"), str) else None
        filas = hv.recientes(self.store, proyecto if proyecto in self.nombres else None)
        ident = str(body.get("id") or "").strip()
        if ident:
            vistas = [f for f in filas if f[0] == ident or f[0].startswith(ident)]
            if len(vistas) == 1:
                return vistas[0]
            return {"ok": False, "texto": "No encuentro esa conversación."}
        ref = str(body.get("ref") or "").strip()
        if ref:
            textos = [f"{f[1].get('title') or ''} {self._nombre(f[1].get('scope'))}" for f in filas]
            hallados = mazo_voz.coincidencias(textos, ref)
            if not hallados:
                return {
                    "ok": False,
                    "texto": f"No encuentro ninguna conversación sobre «{hv.corto(ref, 50)}».",
                }
            if len(hallados) > 1:
                cuales = "; ".join(
                    f"{n}. {self._titulo(filas[i][1], 50)}" for n, i in enumerate(hallados[:3], 1)
                )
                return {"ok": False, "texto": f"Hay varias: {cuales}. Dime cuál."}
            return filas[hallados[0]]
        pos = body.get("posicion")
        if isinstance(pos, int) and not isinstance(pos, bool):
            if 1 <= pos <= len(filas):
                return filas[pos - 1]
            return {"ok": False, "texto": f"Solo hay {len(filas)} conversaciones."}
        actual = str(body.get("actual") or "").strip()
        if actual:
            doc = self.store.get("sessions", actual)
            if doc is not None:
                return actual, doc["data"]
        return {"ok": False, "texto": "¿Cuál? Dime su título o ábrela primero."}

    def _buscar(self, body: dict[str, Any]) -> dict[str, Any]:
        q = str(body.get("texto") or body.get("ref") or "").strip()
        if not q:
            return {"ok": False, "texto": "¿Qué busco? Dime palabras de lo que se habló."}
        hallados = []
        for h in self.buscador.buscar(self.store, q[:200]):
            doc = self.store.get("sessions", h["id"])
            if doc is None or doc["data"].get("auto"):
                continue
            hallados.append((h, doc["data"]))
        if not hallados:
            return {
                "ok": True,
                "total": 0,
                "texto": f"No he encontrado nada sobre «{hv.corto(q, 50)}».",
            }
        top = hallados[:BUSQUEDA_MAX]
        lineas = [
            f"{n}. «{self._titulo(d, 60)}» ({self._nombre(d.get('scope'))}"
            f"{', en un mensaje' if h['en'] == 'mensaje' else ''}; id {hv.id_corto(h['id'])})"
            for n, (h, d) in enumerate(top, 1)
        ]
        mas = f" Hay {len(hallados) - len(top)} más." if len(hallados) > len(top) else ""
        return {
            "ok": True,
            "total": len(hallados),
            "resultados": [
                {"id": hv.id_corto(h["id"]), "titulo": self._titulo(d, 80)} for h, d in top
            ],
            "texto": f"{len(hallados)} encontradas: "
            + " ".join(lineas)
            + mas
            + " Para abrir una, `abrir_conversacion` con su id.",
        }

    def _estado(self, accion: str, sid: str, datos: dict[str, Any], titulo: str) -> dict[str, Any]:
        fijada, oculta = bool(datos.get("pinnedAt")), bool(datos.get("hiddenAt"))
        url = f"/api/sesiones/{sid}"
        if accion == "fijar":
            if fijada:
                return {"ok": True, "texto": f"«{titulo}» ya está fijada."}
            # Fijar saca la conversación de las ocultas: el deshacer la devuelve a donde estaba.
            vuelta = {"hidden": True} if oculta else {"pinned": False}
            hecho = i18n.t("Hecho: «{0}» fijada.").format(titulo)
            deshecho = i18n.t("«{0}» ya no está fijada.").format(titulo)
            cambio = {"pinned": True}
        elif accion == "quitar_fija":
            if not fijada:
                return {"ok": True, "texto": f"«{titulo}» no estaba fijada."}
            vuelta, cambio = {"pinned": True}, {"pinned": False}
            hecho = i18n.t("Hecho: «{0}» ya no está fijada.").format(titulo)
            deshecho = i18n.t("«{0}» vuelve a estar fijada.").format(titulo)
        elif accion == "ocultar":
            if oculta:
                return {"ok": True, "texto": f"«{titulo}» ya está oculta."}
            vuelta = {"pinned": True} if fijada else {"hidden": False}
            cambio = {"hidden": True}
            hecho = i18n.t("Hecho: «{0}» oculta (no se borra). Di «deshaz» y vuelve.").format(
                titulo
            )
            deshecho = i18n.t("«{0}» vuelve a verse.").format(titulo)
        else:
            if not oculta:
                return {"ok": True, "texto": f"«{titulo}» ya se ve."}
            vuelta, cambio = {"hidden": True}, {"hidden": False}
            hecho = i18n.t("Hecho: «{0}» vuelve a verse.").format(titulo)
            deshecho = i18n.t("«{0}» otra vez oculta.").format(titulo)
        return {
            "ok": True,
            "plan": True,
            "sesion": sid,
            "http": _peticion(url, "PATCH", cambio),
            "deshacer": [_peticion(url, "PATCH", vuelta)],
            "espera_s": 0,  # N1 que se deshace exacto: al momento, con «deshaz»
            "hecho": hecho,
            "deshecho": deshecho,
            "texto": hecho,
        }

    def _renombrar(
        self, sid: str, datos: dict[str, Any], titulo: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        nuevo = " ".join(str(body.get("texto") or "").split())[: hv.TITULO_MAX + 30]
        if not nuevo:
            return {"ok": False, "texto": "¿Qué nombre le pongo?"}
        antes = str(datos.get("title") or "")
        url = f"/api/sesiones/{sid}"
        hecho = i18n.t("Hecho: ahora se llama «{0}».").format(hv.corto(nuevo, 70))
        return {
            "ok": True,
            "plan": True,
            "sesion": sid,
            "http": _peticion(url, "PATCH", {"title": nuevo}),
            "deshacer": [_peticion(url, "PATCH", {"title": antes})] if antes.strip() else None,
            "espera_s": 0,
            "hecho": hecho,
            "deshecho": i18n.t("Vuelve a llamarse «{0}».").format(titulo),
            "texto": hecho,
        }

    def _nueva(self, body: dict[str, Any]) -> dict[str, Any]:
        proyecto = body.get("proyecto")
        if not isinstance(proyecto, str) or proyecto not in self.nombres:
            actual = self.store.get("sessions", str(body.get("actual") or ""))
            proyecto = str(actual["data"].get("scope") or "") if actual else ""
        if proyecto not in self.nombres:
            return {"ok": False, "texto": "¿En qué proyecto abro la conversación nueva?"}
        texto = " ".join(str(body.get("texto") or "").split())[: TITULO_NUEVO_MAX * 20]
        if not texto:
            return {
                "ok": False,
                "texto": "¿Qué le digo para empezar? Necesita un primer mensaje.",
            }
        nombre = self._nombre(proyecto)
        return {
            "ok": True,
            "plan": True,
            "http": _peticion("/api/sesiones", "POST", {"scope": proyecto, "texto": texto}),
            "resultado": "nueva",
            "espera_s": ESPERA_S,  # arranca un agente: gasta cuota, así que se retiene
            "hecho": i18n.t("Hecho: conversación nueva en {0}.").format(nombre),
            "deshecho": i18n.t("Conversación nueva oculta y parada."),
            "texto": i18n.t(
                "Entendido: abro una conversación nueva en {0} con «{1}». "
                "Lo hago en {2} segundos; di «cancela» para pararlo."
            ).format(nombre, hv.corto(texto, 60), ESPERA_S),
        }

    def _parar(self, sid: str, titulo: str) -> dict[str, Any]:
        vivos = [
            d
            for d in self.store.query("runs", [("session", "==", sid)], sin=("steps",))
            if d["data"].get("status") in ("queued", "running")
        ]
        if not vivos:
            return {"ok": True, "texto": f"«{titulo}» no está haciendo nada ahora mismo."}
        return {
            "ok": True,
            "plan": True,
            "sesion": sid,
            "http": _peticion(f"/api/sesiones/{sid}/parar", "POST"),
            "deshacer": None,
            "confirmar": True,
            "espera_s": 0,
            "hecho": i18n.t("Hecho: he parado «{0}». Lo que ya hizo se queda.").format(titulo),
            "texto": i18n.t(
                "Voy a parar lo que está haciendo «{0}»: lo que lleve a medias se corta. "
                "¿Lo hago? Dime «sí»."
            ).format(titulo),
        }

    # --- integraciones -------------------------------------------------------------------------

    def _fila(self, body: dict[str, Any]) -> dict[str, Any] | str:
        """La fila de la integración de la que habla la persona, o por qué no se sabe."""
        filas = self.filas()
        pedida = str(body.get("integracion") or "").strip()
        if not pedida:
            return "¿De cuál? " + self._nombres(filas)
        plano = hv.texto_plano(pedida)
        por_nombre = [f for f in filas if plano == hv.texto_plano(f["nombre"])]
        if len(por_nombre) == 1:
            return por_nombre[0]
        # Por id o por parte del nombre: «opencode» sirve a Go y a Zen, y entonces se pregunta.
        hallados = [f for f in filas if plano in hv.texto_plano(f"{f['id']} {f['nombre']}")]
        if len(hallados) == 1:
            return hallados[0]
        if hallados:
            return f"Hay varias: {self._nombres(hallados)}. Dime cuál."
        return f"No conozco la integración «{hv.corto(pedida, 40)}». {self._nombres(filas)}"

    @staticmethod
    def _nombres(filas: list[dict[str, Any]]) -> str:
        return "Tengo: " + ", ".join(str(f["nombre"]) for f in filas) + "."

    @staticmethod
    def _linea(f: dict[str, Any]) -> str:
        """Una integración en voz: estado, activa, gasto y tope. Nunca la clave ni la cuenta."""
        partes = [f"{f['nombre']}: {_ESTADO.get(str(f.get('estado')), str(f.get('estado')))}"]
        if f.get("tipo") == "suscripcion":
            u = (f.get("uso") or {}).get("semanal")
            if isinstance(u, int | float):
                partes.append(f"lleva el {round(float(u) * 100)} % de la semana")
        if f.get("activo") is True:
            partes.append("activa")
        elif f.get("tipo") == "imagen" and f.get("estado") == "conectado":
            partes.append("desactivada")
        if "topeEur" in f:
            gasto = f.get("gastoMesEur") or 0
            est = " (estimado)" if f.get("estimado") else ""
            partes.append(f"{_eur(gasto)} de un tope de {_eur(f['topeEur'])} este mes{est}")
        return ", ".join(partes)

    def integraciones(self, body: dict[str, Any]) -> dict[str, Any]:
        accion = body.get("accion")
        if accion not in ACCIONES_INTEGRACION:
            raise ValueError("accion debe ser una de: " + ", ".join(ACCIONES_INTEGRACION))
        if accion == "estado" and not str(body.get("integracion") or "").strip():
            return self._estado_todas()
        fila = self._fila(body)
        if isinstance(fila, str):
            return {"ok": False, "texto": fila}
        if accion == "estado":
            return {"ok": True, "texto": self._linea(fila) + "."}
        if accion in ("conectar", "desconectar"):
            return self._solo_pantalla(accion, fila)
        if accion == "probar":
            return self._probar(fila)
        if accion == "tope":
            return self._tope(fila, body)
        return self._activar(accion == "activar", fila)

    def _estado_todas(self) -> dict[str, Any]:
        filas = self.filas()
        cuenta: dict[str, int] = {}
        for f in filas:
            cuenta[str(f.get("estado"))] = cuenta.get(str(f.get("estado")), 0) + 1
        resumen = ", ".join(
            f"{n} {_ESTADO.get(e, e)}" for e, n in sorted(cuenta.items(), key=lambda x: -x[1])
        )
        problemas = [f for f in filas if f.get("estado") in ("error", "sin-clave")]
        con_gasto = [f for f in filas if "topeEur" in f]
        texto = f"{len(filas)} integraciones: {resumen}."
        if problemas:
            texto += " " + "; ".join(self._linea(f) for f in problemas[:3]) + "."
        if con_gasto:
            gasto = sum(float(f.get("gastoMesEur") or 0) for f in con_gasto)
            texto += f" Gasto del mes en las de pago: {_eur(gasto)}."
        return {
            "ok": True,
            "total": len(filas),
            "integraciones": [self._linea(f) for f in filas],
            "texto": texto,
        }

    @staticmethod
    def _solo_pantalla(accion: str, f: dict[str, Any]) -> dict[str, Any]:
        if f.get("soloLectura"):
            return {
                "ok": False,
                "texto": f"{f['nombre']} es solo de lectura: no tiene clave que pegar.",
            }
        if accion == "conectar":
            texto = (
                f"Pegar la clave de {f['nombre']} se hace en pantalla, no por voz: "
                "te abro Ajustes, "
                "Integraciones. Pégala ahí y dale a guardar."
            )
        else:
            texto = (
                f"No borro claves por voz. Puedo desactivar {f['nombre']} y la clave se conserva; "
                "para borrarla, te abro Ajustes, Integraciones."
            )
        return {"ok": True, "pantalla": PANTALLA_CLAVES, "texto": texto}

    def _probar(self, f: dict[str, Any]) -> dict[str, Any]:
        if f.get("soloLectura"):
            return {
                "ok": False,
                "texto": f"{f['nombre']} es solo de lectura: no hay nada que probar.",
            }
        if f.get("estado") == "sin-clave":
            return {
                "ok": False,
                "pantalla": PANTALLA_CLAVES,
                "texto": f"{f['nombre']} no tiene clave: se pega en Ajustes; te lo abro.",
            }
        cuesta = f.get("tipo") == "modelos" and f["id"] in _OPENCODE  # Zen gasta un token
        return {
            "ok": True,
            "plan": True,
            "http": _peticion(f"/api/integraciones/{f['id']}/probar", "POST"),
            "resultado": "probar",
            "deshacer": None,
            "espera_s": ESPERA_S if cuesta else 0,
            "hecho_ok": i18n.t("{0} responde.").format(f["nombre"]),
            "hecho_error": i18n.t(
                "{0} falla: mira el detalle en Ajustes › Integraciones."  # noqa: RUF001
            ).format(f["nombre"]),
            "texto": i18n.t("Pruebo {0}.").format(f["nombre"])
            + (
                " "
                + i18n.t(
                    "Gasta un token: lo hago en {0} segundos; di «cancela» para pararlo."
                ).format(ESPERA_S)
                if cuesta
                else ""
            ),
        }

    def _activar(self, activar: bool, f: dict[str, Any]) -> dict[str, Any]:
        if "activo" not in f:
            return {
                "ok": False,
                "texto": f"{f['nombre']} no se activa ni se desactiva: solo las de imagen.",
            }
        if f.get("activo") is activar:
            return {
                "ok": True,
                "texto": f"{f['nombre']} ya está {'activa' if activar else 'desactivada'}.",
            }
        if activar and f.get("estado") == "sin-clave":
            return {
                "ok": False,
                "pantalla": PANTALLA_CLAVES,
                "texto": f"{f['nombre']} no tiene clave: pégala en Ajustes; te lo abro.",
            }
        url = f"/api/integraciones/{f['id']}"
        otra = next(
            (x for x in self.filas() if x["id"] != f["id"] and x.get("activo") is True), None
        )
        if activar:  # solo una de imagen está activa: la anterior queda desactivada
            vuelta = (
                [_peticion(f"/api/integraciones/{otra['id']}", "POST", {"activo": True})]
                if otra
                else [_peticion(url, "POST", {"activo": False})]
            )
            hecho = i18n.t("Hecho: {0} activa.").format(f["nombre"])
            deshecho = i18n.t("{0} desactivada.").format(f["nombre"])
            if otra:
                queda = i18n.t("{0} queda desactivada.").format(otra["nombre"])
                hecho = f"{hecho} {queda}"
                deshecho = i18n.t("{0} desactivada y {1} activa otra vez.").format(
                    f["nombre"], otra["nombre"]
                )
        else:
            vuelta = [_peticion(url, "POST", {"activo": True})]
            hecho = i18n.t(
                "Hecho: {0} desactivada (la clave se conserva). "
                "Sin ninguna activa no se generan imágenes."
            ).format(f["nombre"])
            deshecho = i18n.t("{0} activa otra vez.").format(f["nombre"])
        return {
            "ok": True,
            "plan": True,
            "http": _peticion(url, "POST", {"activo": activar}),
            "deshacer": vuelta,
            "espera_s": 0,
            "hecho": hecho,
            "deshecho": deshecho,
            "texto": hecho,
        }

    def _tope(self, f: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        if "topeEur" not in f:
            return {"ok": False, "texto": f"{f['nombre']} no tiene tope de gasto."}
        importe = body.get("importe")
        if isinstance(importe, bool) or not isinstance(importe, int | float):
            return {
                "ok": False,
                "texto": f"¿A cuántos euros? Ahora está en {_eur(f['topeEur'])} al mes.",
            }
        if not 0 < importe <= TOPE_MAX_EUR:
            return {
                "ok": False,
                "texto": f"El tope tiene que estar entre 0 y {TOPE_MAX_EUR:.0f} euros.",
            }
        antes = float(f["topeEur"])
        url = f"/api/integraciones/{f['id']}"
        gasto = float(f.get("gastoMesEur") or 0)
        aviso = ""
        if gasto > importe:
            aviso = " " + i18n.t("Ojo: este mes ya lleva {0}.").format(_eur(gasto))
        return {
            "ok": True,
            "plan": True,
            "http": _peticion(url, "POST", {"topeEur": float(importe)}),
            "deshacer": [_peticion(url, "POST", {"topeEur": antes})],
            "confirmar": True,  # N2: es dinero
            "espera_s": 0,
            "hecho": i18n.t("Hecho: tope de {0} en {1} (antes {2}).").format(
                f["nombre"], _eur(importe), _eur(antes)
            ),
            "deshecho": i18n.t("Tope de {0} otra vez en {1}.").format(f["nombre"], _eur(antes)),
            "texto": i18n.t("Pongo el tope de {0} en {1} al mes; ahora {2}.").format(
                f["nombre"], _eur(importe), _eur(antes)
            )
            + aviso
            + " "
            + i18n.t("¿Lo hago? Dime «sí»."),
        }
