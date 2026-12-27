"""Punto de extensión de la bandeja.

Una extensión es un objeto `Extension` que aporta, sin tocar el núcleo:
- **rutas** HTTP (Starlette), con el login y el CSRF del núcleo (`Nucleo.protegido`);
- **vistas** web: un JS (y su CSS) que la web carga si la extensión lo declara, y su entrada en
  el menú. La web no enseña las pestañas que nadie registra;
- **colecciones** del store que la web refresca con `/api/datos?docs=…`;
- **trabajos** del planificador (cada N minutos, o en cada vuelta y la extensión decide);
- **proveedores** de una capacidad (voz, imágenes…), intercambiables;
- **reglas** que se añaden al prompt de sistema de cada run, y **entorno** extra de cada run;
- **bandeja**: elementos de más en `/api/bandeja` (lo que espera al usuario);
- **prompt de tarea**: lo que se añade cuando el usuario responde o habla de una tarea;
- **permisos** de los runs: reglas `allow` y `deny` de Claude Code de más;
- **integraciones**: proveedores de pago (imágenes, voz…) que salen en la vista Integraciones;
- **llamada**: herramientas, consultas y acciones del Mazo de más para la voz de la llamada, el
  `source` de sus encargos y avisos propios (`bandeja.llamada.ganchos`);
- **escucha**: qué quiere que Claude le pase de lo que el usuario diga en sus conversaciones;
- **ganchos** (todos opcionales) para decidir cosas del núcleo sin tocarlo: `antes_de_preguntar`
  (filtrar preguntas repetidas), `puede_pedir_nota` (el tope de peticiones de nota de `mostrar`),
  `etiqueta_persona` (quién es el autor de una respuesta), `ritmo_uso` (el ritmo de gasto que
  enseña `/api/uso`), `avisos_push` (avisos de una vez al móvil, p. ej. un resumen diario) y
  `frena_run` (no lanzar `claude` en una conversación, con el motivo),
  `editar_bandeja` (quitar o enriquecer lo que `/api/bandeja` dice que espera al usuario). Los
  dos primeros los llama el servidor MCP, que es otro proceso: carga la
  config y las extensiones por su cuenta (`mcp_bandeja.py`), así que la extensión no puede contar
  con estado en memoria del servidor web.

Se cargan desde la config (`extensiones = ["paquete.modulo:objeto"]`): `objeto` es una
`Extension` o una función `(cfg) -> Extension`.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bandeja import i18n
from bandeja.llamada import ganchos

if TYPE_CHECKING:
    from starlette.routing import BaseRoute

    from bandeja.cancelar import Reglas as ReglasCancelar
    from bandeja.config import Config
    from bandeja.demos import DemoPropia
    from bandeja.integraciones import Integracion
    from bandeja.llamada.ganchos import AporteLlamada
    from bandeja.store import Store

log = logging.getLogger("bandeja.extensiones")

_ID = "abcdefghijklmnopqrstuvwxyz0123456789-_"
# Así empieza el error de un run que un límite no dejó lanzar: no se ofrece «Reanudar».
LIMITE_PROYECTO = "límite del proyecto"
# Lo que gasta una llamada a `claude` que no es un run (`Runner.resumir`), por proyecto: lo suma el
# límite semanal junto a los runs. Como ellos, `bandeja tablero` no lo escribe.
GASTOS_SUELTOS = "gastos"
SIN_PERSONA = "Claude"  # sin dato, nunca se inventa una persona


def _valida_id(valor: str, que: str) -> str:
    if not valor or any(c not in _ID for c in valor):
        raise ValueError(
            i18n.t("{0}: id inválido {1} (minúsculas, cifras, «-» y «_»)").format(
                i18n.t(que), repr(valor)
            )
        )
    return valor


class ErrorHttp(Exception):
    """Lo que una ruta de extensión lanza para responder un error con su código y su cuerpo
    (`protegido` lo convierte en la respuesta)."""

    def __init__(self, status: int, cuerpo: Mapping[str, Any]) -> None:
        super().__init__(str(cuerpo.get("detalle") or cuerpo.get("error") or status))
        self.status = status
        self.cuerpo = dict(cuerpo)


@dataclass(frozen=True)
class Vista:
    """Una pestaña de la web. `script` y `css` son ficheros de `Extension.estaticos`; el script
    registra la vista con `BandejaExt.vista(id, {montar, cambios, refrescar})`."""

    id: str
    nombre: str
    script: str
    css: tuple[str, ...] = ()
    grupo: str = "principal"  # «principal» o «mas»: solo el orden dentro de «Más»
    icono: str | None = None  # SVG interior de 14 por 14 (sin <svg>), opcional
    # Vista del núcleo («bandeja»…) o de otra extensión tras la que va su pestaña.
    despues: str | None = None
    # Cuándo carga la web su script y su CSS. None (lo normal): al entrar, porque aporta algo que
    # se ve sin abrir su vista (insignias, tarjetas de la Bandeja, ganchos de las tareas…). Una
    # vista (su propio id, o «ajustes» / «directo» si solo aporta secciones de esas vistas del
    # núcleo): se carga al abrir esa vista.
    demanda: str | None = None
    # True: sale fijada en la barra lateral del escritorio (la persona la puede quitar). Lo normal
    # es False: se encuentra en «Más», el buscador de vistas, y cada persona fija las que quiera.
    fijada: bool = False
    # Una frase que dice qué hace: la vista es un plugin de serie, sale en «Plugins» → «Instalados»
    # y cada persona la puede apagar.
    plugin: str = ""
    # True (solo con `plugin`): privado de quien mantiene esta bandeja. Nace apagado, solo se ve en
    # «Plugins» → «Instalados» hasta que se enciende ahí, y no cuenta en las estadísticas.
    privado: bool = False
    # True: herramienta de quien mantiene la bandeja. No sale en «Más» ni en el buscador; se abre
    # con su dirección (`/#<id>`).
    interna: bool = False

    def __post_init__(self) -> None:
        _valida_id(self.id, "vista")
        if self.demanda is not None:
            _valida_id(self.demanda, "vista (demanda)")
        if self.despues is not None:
            _valida_id(self.despues, "vista (despues)")
        if self.grupo not in ("principal", "mas"):
            raise ValueError(
                i18n.t("vista {0}: grupo inválido {1}").format(self.id, repr(self.grupo))
            )
        if self.privado and not self.plugin:
            raise ValueError(i18n.t("vista {0}: solo un plugin puede ser privado").format(self.id))


@dataclass(frozen=True)
class Trabajo:
    """Un trabajo del planificador. Con `cada_minutos`, el núcleo lo lanza cuando toca y guarda la
    hora en el store (un reinicio no lo repite). Sin él, se llama en cada vuelta (60 s) y decide
    la extensión. Devuelve True si hizo algo."""

    nombre: str
    fn: Callable[[Nucleo, datetime], Awaitable[bool]]
    cada_minutos: int | None = None


@dataclass(frozen=True)
class Proveedor:
    """Un proveedor de una capacidad (`voz`, `imagen`…). `crear(conf)` devuelve el objeto que usa
    el núcleo; `disponible()` dice si se puede usar en este equipo. El resto es lo que la web
    pinta en la tarjeta de «configurar al usar»: `tipo` («local» o «nube»), descripción,
    precio, si pide clave (y dónde se crea), y la URL base y el modelo de serie. `en_tarjeta` es
    False en un proveedor que solo existe para probar (el falso de la llamada): no sale en la
    tarjeta de nadie."""

    id: str
    nombre: str
    capacidad: str
    crear: Callable[[Mapping[str, Any]], Any]
    disponible: Callable[[], bool] = lambda: True
    recomendado: bool = False
    tipo: str = "nube"
    descripcion: str = ""
    precio: str | None = None
    necesita_clave: bool = False
    enlace_clave: str | None = None
    url_base: str | None = None
    url_editable: bool = False
    modelo: str | None = None
    en_tarjeta: bool = True


ItemsBandeja = Callable[["Store", str | None, datetime], Mapping[str, Any]]
EntornoRun = Callable[[Mapping[str, Any]], Mapping[str, str]]
# `(nucleo, sesion, preguntas, novedad)` → el aviso para el modelo si la pregunta es una repetición
# (la herramienta la rechaza con ese texto), o None si procede. `preguntas` son las ya validadas.
AntesDePreguntar = Callable[["Nucleo", str, list[dict[str, Any]], str | None], str | None]
# `(nucleo, sesion, clase, peticiones)` → por qué NO se puede pedir nota al usuario, o None si sí.
# `peticiones`: las ya hechas (`{at, sesion, motivo}`); `clase` es la del visual (`imagen`…).
PuedePedirNota = Callable[["Nucleo", str | None, str, list[dict[str, Any]]], str | None]
# `(nucleo, store, ahora)` → los avisos push de una vez que toca mandar ahora, cada uno `(clave,
# aviso)`: el núcleo manda cada clave una sola vez (si ya no toca, la extensión deja de darla).
# El aviso es `{title, body, tag, ...}` (lo que lee `sw.js`; `vista` abre una vista al tocarlo).
AvisosPush = Callable[["Nucleo", "Store", datetime], Sequence[tuple[str, dict[str, Any]]]]
# `(store, items, ahora)` → los items de la bandeja ya editados (ocultar tarjetas, añadir datos).
# Recibe el resultado completo de `bandeja.items` (con lo de las extensiones) y devuelve el dict.
EditarBandeja = Callable[["Store", dict[str, Any], datetime], dict[str, Any]]


# `(store, sesion)` → por qué no se puede lanzar ahora `claude` en esa conversación (el run acaba
# `failed` con ese texto), o None si se puede.
FrenaRun = Callable[["Store", Mapping[str, Any]], str | None]


@dataclass(frozen=True)
class Escucha:
    """La regla que se suma al prompt y las herramientas MCP de la bandeja que necesita."""

    regla: str
    herramientas: tuple[str, ...]
    # Lo que se añade, sin que se vea en el hilo, a un mensaje suyo que lo pide: `(texto)` → nota.
    pista: Callable[[str], str] | None = None


@dataclass(frozen=True)
class PaqueteClaude:
    """Skills para los chats: un plugin de Claude Code y lo que enseña de él el menú «/»."""

    carpeta: Path  # la de `--plugin-dir`
    skills: Sequence[tuple[str, str]]  # («plugin:skill», su descripción)
    de: str = ""  # de quién son, para la persona
    # ¿Cargan también en las tareas automáticas? Solo si la persona lo encendió.
    automaticas: bool = False
    logo: str = ""  # la ruta de su icono en la web; sin ella sale su inicial

    @property
    def ordenes(self) -> tuple[str, ...]:
        return tuple(orden for orden, _ in self.skills)


@dataclass(frozen=True)
class AjustesProyecto:
    """Lo propio de una instalación en «Ajustes, Por proyecto» (`bandeja.ajustes_proyecto_web`)."""

    # `(nucleo, id, ficha del proyecto, detalle)` → claves que se suman al detalle (sus
    # `versiones` se unen a las que ya van).
    detalle: Callable[[Nucleo, str, dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None
    # `(nucleo, id, ficha)` → claves de su fila de la lista (pueden cambiar `propios`).
    fila: Callable[[Nucleo, str, dict[str, Any]], dict[str, Any]] | None = None
    # La lista son los proyectos del tablero, sin añadir los de la config que no tengan ficha.
    solo_tablero: bool = False


@dataclass(frozen=True)
class Mandos:
    """Los mandos de «En directo» (`bandeja.directo_mandos`) sobre un lanzador propio."""

    # `{apagado, bloqueos: {scopes, proyectos: [{id, nombre, sinRepo?, aviso?}]}, pausadas, ficha,
    # crea}`: `ficha` pone «Pausar» en la ficha de la tarea y `crea` dice que además crea tareas
    ver: Callable[[Nucleo], dict[str, Any]]
    apagar: Callable[[Nucleo, Any, datetime], Awaitable[dict[str, Any]]]
    bloquear: Callable[[Nucleo, dict[str, Any], datetime], object]
    pausar: Callable[[Nucleo, str, datetime], Awaitable[dict[str, Any]]]
    reanudar: Callable[[Nucleo, str, datetime], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class Concurrencia:
    """La franja de tareas a la vez (`bandeja.directo_concurrencia`) sobre un lanzador propio."""

    # `{ajustes: {min, media, max, ramMaxGb, techo}, ahora: {enMarcha, …}, estado, uso}`; `{}`, no
    # sale
    ver: Callable[[Nucleo, datetime], dict[str, Any]]
    # `{min, media, max, ramMaxGb, gpuMaxGb, techo}`, los que cambian; ValueError si no valen
    guardar: Callable[[Nucleo, dict[str, Any], datetime], object]


@dataclass(frozen=True)
class Semana:
    """La semana de la suscripción por proyecto (`bandeja.directo_semana`)."""

    # Lo que devuelve `GET /api/directo/semana`; `{}`, no sale
    ver: Callable[[Nucleo, datetime], dict[str, Any]]
    # `(nucleo, proyecto, % o None, ahora)`; ValueError si no vale
    guardar: Callable[[Nucleo, str, float | None, datetime], object]


@dataclass(frozen=True)
class Directo:
    """Lo propio de una instalación en «En directo» (`bandeja.directo`); lo que no dé queda como en
    el paquete."""

    # Cómo llamar a la persona en las filas de sus conversaciones; None, «Tú».
    yo: str | None = None
    # `(nucleo, ahora, en_marcha, tareas_con_run)` → `{motivo, …}`: por qué su lanzador no arranca
    # más, en una frase.
    por_que: Callable[[Nucleo, datetime, int, set[str]], dict[str, Any]] | None = None
    # `(tarea, ahora)`: si un recordatorio ya espera a la persona.
    toca: Callable[[dict[str, Any], datetime], bool] | None = None
    # Parar, seguir y pausar; None, los de las tareas automáticas del paquete.
    mandos: Mandos | None = None
    # Las tareas a la vez; None, las de las tareas automáticas del paquete.
    concurrencia: Concurrencia | None = None
    # El gasto y el límite de cada proyecto, en % de la semana; None, los del paquete.
    semana: Semana | None = None


@dataclass
class Extension:
    nombre: str
    rutas: Callable[[Nucleo], Sequence[BaseRoute]] | None = None
    vistas: Sequence[Vista] = ()
    estaticos: Path | None = None  # se sirve en /ext/<nombre>/
    colecciones: Sequence[str] = ()
    trabajos: Sequence[Trabajo] = ()
    proveedores: Sequence[Proveedor] = ()
    reglas: Sequence[str] = ()
    entorno_run: EntornoRun | None = None
    bandeja: ItemsBandeja | None = None
    prompt_tarea: str | None = None
    # Colecciones que `bandeja tablero` no lee ni escribe (datos que solo ve la web) y documentos
    # `(coleccion, id)` que no escribe (los que van por una ruta propia de la API).
    privadas: Sequence[str] = ()
    # Logo de la barra lateral: un fichero `.svg` o `.png` de `estaticos` (sin la «B» genérica).
    logo: str | None = None
    protegidos: Sequence[tuple[str, str]] = ()
    # Al arrancar y al parar el servidor (dentro del lifespan).
    al_arrancar: Callable[[Nucleo], Awaitable[None] | None] | None = None
    al_parar: Callable[[Nucleo], Awaitable[None] | None] | None = None
    # Reglas de permisos de Claude Code (`Bash(...)`, `Edit(...)`, `Read(...)`) que se suman a las
    # de cada run: `permisos_allow` permite y `permisos_deny` prohíbe (el deny gana siempre).
    permisos_allow: Sequence[str] = ()
    permisos_deny: Sequence[str] = ()
    # Ganchos (ver la cabecera del módulo). Todos opcionales.
    antes_de_preguntar: AntesDePreguntar | None = None
    puede_pedir_nota: PuedePedirNota | None = None
    # Persona de una sesión o de un subagente (`<plugin>:cpo`, `web-cpo`…) → su etiqueta («CPO»);
    # None si no la reconoce. Sin extensión que la dé, el autor de una respuesta es «Claude».
    etiqueta_persona: Callable[[str | None], str | None] | None = None
    # Ritmo real de gasto de la ventana semanal (fracción por hora) para `/api/uso`; None si no
    # se sabe. De él sale cuándo se agotaría la ventana.
    ritmo_uso: Callable[[Nucleo, datetime], float | None] | None = None
    # Avisos push de una vez (cada clave se manda una sola vez); el sondeo del push los pide.
    avisos_push: AvisosPush | None = None
    # Por qué no se puede apagar ahora su plugin de serie (algo en marcha); None si se puede.
    ocupada: Callable[[], str | None] | None = None
    # Edita lo que espera al usuario (`bandeja.items`) antes de que lo vean web, push y voz.
    editar_bandeja: EditarBandeja | None = None
    # El tope de runs a la vez que vale ahora: `(store, tope de la config) -> tope`. Para quien lo
    # mueve en caliente (un ajuste del usuario). Se pregunta cada vez que un run espera plaza.
    tope_runs: Callable[[Store, int], int] | None = None
    # Herramientas MCP propias, como `"paquete.modulo:OBJETO"`: el objeto tiene `definiciones` (lo
    # que sale en `tools/list`; puede ser una lista vacía si ahora no procede) y
    # `llamar(nombre, argumentos)`, que devuelve el resultado MCP o `None` si no es suya. Las del
    # servidor (`preguntar`, `mostrar`…) mandan sobre una con el mismo nombre.
    herramientas_mcp: Sequence[str] = ()
    # Proveedores de pago (imágenes, voz…) que esta extensión da de alta en Integraciones: guarda,
    # valida y enseña el paquete (`bandeja.integraciones_ext`); la extensión pone sus modelos, su
    # tope en euros, cómo se mide su gasto y cómo se prueba la clave. Se llama una vez por servidor.
    integraciones: Callable[[Nucleo], Sequence[Integracion]] | None = None
    # Lo que esta extensión suma a la voz de la llamada (herramientas, consultas, acciones del Mazo,
    # fuente de sus encargos, avisos). `Registro.llamada(nucleo)` junta lo de todas y lo valida.
    llamada: Callable[[Nucleo], AporteLlamada] | None = None
    # Demos que esta extensión enciende a su manera (con invitaciones, turno de GPU…): salen en la
    # vista Demos, en la fila de su proyecto, con el mismo botón (`bandeja.demos.DemoPropia`).
    demos: Callable[[Nucleo], Sequence[DemoPropia]] | None = None
    # Lo suyo en «En directo» (`Directo`).
    directo: Directo | None = None
    # Lo suyo en «Ajustes, Por proyecto».
    ajustes_proyecto: AjustesProyecto | None = None
    # Lo suyo al cancelar una tarea (`bandeja.cancelar.Reglas`). El nombre de la persona sale de
    # `directo.yo`.
    al_cancelar: ReglasCancelar | None = None
    # Lo que quiere oír de las conversaciones del usuario: se pregunta en cada run (lo que escucha
    # puede cambiar sin reiniciar) y vale también en los chats sin proyecto.
    escucha: Callable[[], Escucha | None] | None = None
    # Lo mismo para una conversación sin proyecto, si ahí puede más; sin ella vale `escucha`.
    escucha_sin_proyecto: Callable[[], Escucha | None] | None = None
    # Lo que se suma al prompt de una conversación concreta (el espacio en que se abrió), o None.
    # Se pregunta en cada run y vale también sin proyecto; nunca en las automáticas.
    regla_sesion: Callable[[Mapping[str, Any]], str | None] | None = None
    # Como `regla_sesion`, pero va también en las tareas automáticas: `(store, sesion)` → el texto
    # o None. Se pregunta en cada run; que sea estable para no romper la caché del prompt.
    regla_siempre: Callable[[Store, Mapping[str, Any]], str | None] | None = None
    # Frena un run antes de lanzarlo (un límite de gasto del proyecto).
    frena_run: FrenaRun | None = None
    # Skills para los chats del usuario (y, las que digan `automaticas`, para las tareas
    # automáticas). También se pregunta en cada run y vale sin proyecto.
    skills: Callable[[], Sequence[PaqueteClaude]] | None = None
    # «Yo lanzo las tareas»: la instalación ya tiene su propio lanzador. El de serie
    # (`bandeja.automaticas`) no corre, su ruta no deja escribir y Ajustes no enseña el bloque.
    lanza_tareas: bool = False
    # «Yo limpio el tablero»: la limpieza de serie (`bandeja.limpieza`) ni se enseña ni corre.
    limpia_tareas: bool = False
    # «Yo leo GitHub»: la instalación ya rellena `git` en las tareas y decide cuándo se cierran.
    # Ni la lectura de serie (`bandeja.git_tareas`) corre ni su regla de cierre.
    sigue_git: bool = False
    # «Yo sirvo `/api/ci`»: la instalación tiene su propia lectura de Comprobaciones (puede partir
    # de `bandeja.ci.leer`) y la ruta de serie no se pone.
    sirve_ci: bool = False

    def __post_init__(self) -> None:
        _valida_id(self.nombre, "extensión")
        if self.logo is not None and (
            self.estaticos is None or not re.fullmatch(r"[A-Za-z0-9_.-]+\.(svg|png)", self.logo)
        ):
            raise ValueError(
                i18n.t("extensión {0}: `logo` es un .svg o .png de `estaticos`").format(self.nombre)
            )
        if self.vistas and self.estaticos is None:
            raise ValueError(
                i18n.t("extensión {0}: tiene vistas pero no `estaticos`").format(self.nombre)
            )


@dataclass
class Nucleo:
    """Lo que el núcleo pasa a una extensión: el store, el runner, la config y las ayudas para
    escribir rutas como las del núcleo (`protegido`, `leer_json`, `version`, `ahora`)."""

    store: Store
    cfg: Config
    runner: Any = None
    protegido: Callable[[bool], Callable[..., Any]] | None = None
    leer_json: Callable[..., Awaitable[dict[str, Any]]] | None = None
    version: Callable[[dict[str, Any]], int] | None = None
    ahora: Callable[[], datetime] | None = None
    registro: Registro | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def ajustes(self, extension: str) -> dict[str, Any]:
        """La sección `[ext.<extension>]` de la config (vacía si no hay)."""
        return dict(self.cfg.ext.get(extension, {}))


class Registro:
    """Las extensiones cargadas y lo que aportan, ya validado (sin ids repetidos)."""

    def __init__(self, extensiones: Sequence[Extension] = ()) -> None:
        self.extensiones: list[Extension] = []
        # Referencias de la config que no cargaron y se saltaron (`registro_de(tolerante=True)`),
        # con el motivo: quien las usa decide qué hace sin ellas.
        self.omitidas: list[tuple[str, str]] = []
        self._vistas: dict[str, tuple[Extension, Vista]] = {}
        self._proveedores: dict[tuple[str, str], Proveedor] = {}
        self._huellas: dict[str, str] = {}
        # Los plugins de serie que la persona apagó (lo da `plugins_ext`, que guarda la elección).
        self.apagadas: Callable[[], frozenset[str]] = frozenset
        self.encendidas: Callable[[], frozenset[str]] = frozenset  # los privados, al revés
        for e in extensiones:
            self.anadir(e)

    def anadir(self, e: Extension) -> None:
        if any(x.nombre == e.nombre for x in self.extensiones):
            raise ValueError(i18n.t("extensión repetida: {0}").format(e.nombre))
        for v in e.vistas:
            if v.id in self._vistas or v.id in VISTAS_NUCLEO:
                raise ValueError(f"vista repetida: {v.id}")
        for p in e.proveedores:
            if (p.capacidad, p.id) in self._proveedores:
                raise ValueError(f"proveedor repetido: {p.capacidad}/{p.id}")
        self.extensiones.append(e)
        for v in e.vistas:
            self._vistas[v.id] = (e, v)
        for p in e.proveedores:
            self._proveedores[(p.capacidad, p.id)] = p

    def anadir_proveedor(self, p: Proveedor) -> None:
        """Los del núcleo (p. ej. la voz local) entran por aquí."""
        if (p.capacidad, p.id) in self._proveedores:
            raise ValueError(f"proveedor repetido: {p.capacidad}/{p.id}")
        self._proveedores[(p.capacidad, p.id)] = p

    def herramientas_mcp(self) -> list[Any]:
        """Los objetos de herramientas MCP de las extensiones; una que no carga se salta."""
        objetos: list[Any] = []
        for e in self.extensiones:
            for ruta in e.herramientas_mcp:
                try:
                    modulo, _, atributo = ruta.partition(":")
                    objetos.append(getattr(importlib.import_module(modulo), atributo))
                except Exception as exc:  # una extensión rota no tumba el servidor MCP
                    log.warning(i18n.t("herramienta MCP %s no carga: %s"), ruta, exc)
        return objetos

    def logo(self) -> str | None:
        """La ruta del logo de la primera extensión que lo da (`/ext/<nombre>/<fichero>`)."""
        for e in self.extensiones:
            if e.logo:
                return f"/ext/{e.nombre}/{e.logo}"
        return None

    def huella(self, e: Extension) -> str:
        """`?v=` de los ficheros web de una extensión: cambia con cada despliegue que los toca.

        Un proxy delante (Cloudflare) puede cambiar `no-cache` por horas de caché del navegador; con
        la huella en la URL, un despliegue cambia la URL y nadie sirve el script viejo. Los scripts
        que cargan otros (`llamada.js` → `llamada-live.js`) conservan la misma `?v=`.
        """
        if e.nombre not in self._huellas:
            h = hashlib.sha256()
            if e.estaticos is not None and e.estaticos.is_dir():
                for f in sorted(e.estaticos.rglob("*")):
                    if f.is_file() and f.suffix in (".js", ".css", ".json"):
                        h.update(str(f.relative_to(e.estaticos)).encode())
                        h.update(f.read_bytes())
            self._huellas[e.nombre] = h.hexdigest()[:12]
        huella = self._huellas[e.nombre]
        if sello := i18n.sello():
            return hashlib.sha256(f"{sello}{huella}".encode()).hexdigest()[:12]
        return huella

    def _activos(self) -> Callable[[Vista], bool]:
        """Qué vistas salen: un plugin, salvo si se apagó; uno privado, solo si se encendió."""
        apagadas, encendidas = self.apagadas(), self.encendidas()

        def activa(v: Vista) -> bool:
            if v.privado:
                return v.id in encendidas
            return not v.plugin or v.id not in apagadas

        return activa

    def vistas(self) -> list[dict[str, Any]]:
        """Lo que `/api/yo` da a la web para cargar y pintar cada vista."""
        out = []
        activa = self._activos()
        for e, v in self._vistas.values():
            if not activa(v):
                continue
            q = f"?v={self.huella(e)}"
            vista: dict[str, Any] = {
                "id": v.id,
                "nombre": i18n.t(v.nombre),
                "script": f"/ext/{e.nombre}/{v.script}{q}",
                "css": [f"/ext/{e.nombre}/{c}{q}" for c in v.css],
                "grupo": v.grupo,
                "icono": v.icono,
                "extension": e.nombre,
            }
            if v.despues:
                vista["despues"] = v.despues
            if v.demanda:
                vista["demanda"] = v.demanda
            if v.fijada:
                vista["fijada"] = True
            if v.interna:
                vista["interna"] = True
            out.append(vista)
        return out

    def ocupada(self, vista: str) -> str | None:
        """Por qué no se puede apagar ahora el plugin de serie de esa vista."""
        for e, v in self._vistas.values():
            if v.id == vista and e.ocupada is not None:
                return e.ocupada()
        return None

    def plugins_de_serie(self) -> list[dict[str, Any]]:
        activa = self._activos()
        return [
            {
                "id": v.id,
                "nombre": i18n.t(v.nombre),
                "descripcion": i18n.t(v.plugin),
                "activo": activa(v),
                "privado": v.privado,
                # La misma norma que los demás: `<id>.svg` entre sus estáticos.
                "imagen": f"/ext/{e.nombre}/{v.id}.svg"
                if e.estaticos is not None and (e.estaticos / f"{v.id}.svg").is_file()
                else "",
            }
            # los privados, al final
            for e, v in sorted(self._vistas.values(), key=lambda x: x[1].privado)
            if v.plugin
        ]

    def colecciones(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(c for e in self.extensiones for c in e.colecciones))

    def trabajos(self) -> list[tuple[Extension, Trabajo]]:
        return [(e, t) for e in self.extensiones for t in e.trabajos]

    def proveedores(self, capacidad: str) -> list[Proveedor]:
        """Los de una capacidad, el recomendado primero."""
        lista = [p for (c, _), p in self._proveedores.items() if c == capacidad]
        return sorted(lista, key=lambda p: not p.recomendado)

    def proveedor(self, capacidad: str, id_: str) -> Proveedor:
        try:
            return self._proveedores[(capacidad, id_)]
        except KeyError:
            raise KeyError(f"proveedor desconocido: {capacidad}/{id_}") from None

    def reglas(self) -> list[str]:
        return [r for e in self.extensiones for r in e.reglas]

    def escuchas(self, *, sin_proyecto: bool = False) -> list[Escucha]:
        """Las de ahora. Una extensión que falla no deja al usuario sin conversación."""
        out = []
        for e in self.extensiones:
            escucha = (e.escucha_sin_proyecto if sin_proyecto else None) or e.escucha
            if escucha is None:
                continue
            try:
                if (oye := escucha()) is not None:
                    out.append(oye)
            except Exception:
                log.exception(i18n.t("extensión %s: escucha"), e.nombre)
        return out

    def reglas_sesion(self, sesion: Mapping[str, Any]) -> list[str]:
        """Como `escuchas`: una que falla no deja al usuario sin conversación."""
        out = []
        for e in self.extensiones:
            if e.regla_sesion is None:
                continue
            try:
                if regla := e.regla_sesion(sesion):
                    out.append(regla)
            except Exception:
                log.exception(i18n.t("extensión %s: regla_sesion"), e.nombre)
        return out

    def reglas_siempre(self, store: Store, sesion: Mapping[str, Any]) -> list[str]:
        """Como `escuchas`: una que falla no deja al usuario sin conversación."""
        out = []
        for e in self.extensiones:
            if e.regla_siempre is None:
                continue
            try:
                if regla := e.regla_siempre(store, sesion):
                    out.append(regla)
            except Exception:
                log.exception(i18n.t("extensión %s: regla_siempre"), e.nombre)
        return out

    def frena_run(self, store: Store, sesion: Mapping[str, Any]) -> str | None:
        """El primer motivo para no lanzar. Una extensión que falla no bloquea a nadie."""
        for e in self.extensiones:
            if e.frena_run is None:
                continue
            try:
                motivo = e.frena_run(store, sesion)
                if isinstance(motivo, str) and motivo:
                    return motivo
                if motivo:
                    log.error(i18n.t("extensión %s: frena_run no devolvió un texto"), e.nombre)
            except Exception:
                log.exception(i18n.t("extensión %s: frena_run"), e.nombre)
        return None

    def skills(self) -> list[PaqueteClaude]:
        """Las de ahora. Como `escuchas`: una que falla no deja al usuario sin conversación."""
        out: list[PaqueteClaude] = []
        for e in self.extensiones:
            if e.skills is None:
                continue
            try:
                out += e.skills()
            except Exception:
                log.exception(i18n.t("extensión %s: skills"), e.nombre)
        return out

    def entorno_run(self, sesion: Mapping[str, Any]) -> dict[str, str]:
        out: dict[str, str] = {}
        for e in self.extensiones:
            if e.entorno_run is not None:
                out.update(e.entorno_run(sesion))
        return out

    def items_bandeja(self, store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
        """Lo que añade cada extensión. El `store` puede ser una `Store.foto()`: sus docs se
        comparten entre lecturas, así que un gancho no modifica nada anidado en ellos."""
        out: dict[str, Any] = {}
        for e in self.extensiones:
            if e.bandeja is not None:
                out.update(e.bandeja(store, scope, ahora))
        return out

    def editar_bandeja(
        self, store: Store, items: dict[str, Any], ahora: datetime
    ) -> dict[str, Any]:
        """Pasa los items por el gancho de cada extensión, en orden. Una que falla (o que no da
        un dict) no cambia nada: sigue con lo que había antes de ella. A cada gancho le llega una
        copia superficial: no cambia las claves de primer nivel, pero sí lo anidado si lo muta."""
        for e in self.extensiones:
            if e.editar_bandeja is None:
                continue
            try:
                editados = e.editar_bandeja(store, dict(items), ahora)
            except Exception:
                log.exception(i18n.t("extensión %s: editar bandeja"), e.nombre)
                continue
            if isinstance(editados, dict):
                items = editados
            else:
                log.error(i18n.t("extensión %s: editar bandeja no devolvió un dict"), e.nombre)
        return items

    def prompt_tarea(self) -> str:
        return " ".join(e.prompt_tarea for e in self.extensiones if e.prompt_tarea)

    def lanza_tareas(self) -> bool:
        """¿Alguna extensión cargada lanza las tareas? Se pregunta cada vez: nunca dos."""
        return any(e.lanza_tareas for e in self.extensiones)

    def sirve_ci(self) -> bool:
        """¿Alguna extensión cargada sirve su propia `/api/ci`?"""
        return any(e.sirve_ci for e in self.extensiones)

    def limpia_tareas(self) -> bool:
        """¿Alguna extensión cargada limpia el tablero a su manera?"""
        return any(e.limpia_tareas for e in self.extensiones)

    def directo(self) -> Directo:
        """Lo de «En directo» de la primera extensión que lo dé; sin ninguna, lo del paquete."""
        return next((e.directo for e in self.extensiones if e.directo is not None), Directo())

    def ajustes_proyecto(self) -> AjustesProyecto:
        """Lo de la primera extensión que lo dé; sin ninguna, lo del paquete."""
        return next(
            (e.ajustes_proyecto for e in self.extensiones if e.ajustes_proyecto is not None),
            AjustesProyecto(),
        )

    def al_cancelar(self) -> ReglasCancelar:
        """Lo de cancelar de la primera extensión que lo dé; sin ninguna, lo del paquete."""
        from bandeja.cancelar import REGLAS  # aquí: `cancelar` importa medio núcleo

        return next((e.al_cancelar for e in self.extensiones if e.al_cancelar is not None), REGLAS)

    def sigue_git(self) -> bool:
        """¿Alguna extensión cargada ya lleva el GitHub de las tareas?"""
        return any(e.sigue_git for e in self.extensiones)

    def privadas(self) -> set[str]:
        return {c for e in self.extensiones for c in e.privadas}

    def protegidos(self) -> set[tuple[str, str]]:
        return {tuple(d) for e in self.extensiones for d in e.protegidos}  # type: ignore[misc]

    def permisos(self) -> tuple[list[str], list[str]]:
        """`(allow, deny)` que aportan las extensiones."""
        allow = [r for e in self.extensiones for r in e.permisos_allow]
        deny = [r for e in self.extensiones for r in e.permisos_deny]
        return allow, deny

    def antes_de_preguntar(
        self, nucleo: Nucleo, sesion: str, preguntas: list[dict[str, Any]], novedad: str | None
    ) -> str | None:
        """El primer aviso de repetición que dé una extensión; None si ninguna se opone."""
        for e in self.extensiones:
            if e.antes_de_preguntar is not None and (
                aviso := e.antes_de_preguntar(nucleo, sesion, preguntas, novedad)
            ):
                return aviso
        return None

    def puede_pedir_nota(
        self, nucleo: Nucleo, sesion: str | None, clase: str, peticiones: list[dict[str, Any]]
    ) -> str | None:
        """Por qué no se puede pedir nota; None si se puede. Sin ninguna extensión que valore, no
        se piden notas."""
        reglas = [e.puede_pedir_nota for e in self.extensiones if e.puede_pedir_nota is not None]
        if not reglas:
            return i18n.t("esta bandeja no recoge valoraciones")
        for regla in reglas:
            if motivo := regla(nucleo, sesion, clase, peticiones):
                return motivo
        return None

    def etiqueta_persona(self, valor: str | None) -> str:
        """La etiqueta de quien trabaja (la primera extensión que la reconozca) o «Claude»."""
        for e in self.extensiones:
            if e.etiqueta_persona is not None and (etiqueta := e.etiqueta_persona(valor)):
                return etiqueta
        return SIN_PERSONA

    def ritmo_uso(self, nucleo: Nucleo, ahora: datetime) -> float | None:
        for e in self.extensiones:
            if e.ritmo_uso is not None and (ritmo := e.ritmo_uso(nucleo, ahora)) is not None:
                return ritmo
        return None

    def tope_runs(self, store: Store, base: int) -> int:
        """El tope de runs a la vez vigente: el mayor que dé una extensión; sin ninguna, el de la
        config. Una extensión que falla no baja el tope."""
        topes = [base]
        for e in self.extensiones:
            if e.tope_runs is None:
                continue
            try:
                topes.append(int(e.tope_runs(store, base)))
            except Exception:
                log.exception(i18n.t("extensión %s: tope de runs"), e.nombre)
        return max(1, max(topes))

    def avisos_push(
        self, nucleo: Nucleo, store: Store, ahora: datetime
    ) -> list[tuple[str, dict[str, Any]]]:
        """Los avisos de una vez de todas las extensiones. El fallo de una no calla a las demás."""
        out: list[tuple[str, dict[str, Any]]] = []
        for e in self.extensiones:
            if e.avisos_push is None:
                continue
            try:
                out.extend(e.avisos_push(nucleo, store, ahora))
            except Exception:
                log.exception(i18n.t("extensión %s: avisos push"), e.nombre)
        return out

    def llamada(self, nucleo: Nucleo) -> AporteLlamada:
        """Lo que las extensiones suman a la llamada de voz, junto y validado: sin nombres
        repetidos entre extensiones, ni que choquen con una ruta o una herramienta del paquete
        (`ganchos.RESERVADOS`), ni dos `fuente_voz` distintas. Lo de las extensiones va al final,
        en el orden en que se cargaron. Un `ValueError` dice qué extensión chocó."""
        return ganchos.juntar(
            [(e.nombre, e.llamada(nucleo)) for e in self.extensiones if e.llamada is not None]
        )

    def pantallas(self) -> list[dict[str, str]]:
        """Las vistas de las extensiones a las que la persona puede ir: `{id, nombre, despues}`
        (`despues` vacío si no pide sitio). Un `Vista` también puede ser una pieza que se carga
        sin pantalla propia (insignias, secciones de otra vista): solo cuenta la que su script
        registra con `BandejaExt.vista("<id>"`. Es lo que la voz de la llamada ofrece a
        `cambiar_vista`, junto a `VISTAS_NUCLEO`."""
        out: list[dict[str, str]] = []
        for e, v in self._vistas.values():
            if e.estaticos is None or v.privado:  # un plugin privado no se anuncia a la voz
                continue
            try:
                codigo = (e.estaticos / v.script).read_text(encoding="utf-8")
            except OSError:
                continue
            if re.search(r"BandejaExt\.vista\(\s*[\"']" + re.escape(v.id) + r"[\"']", codigo):
                out.append({"id": v.id, "nombre": v.nombre, "despues": v.despues or ""})
        return out

    def estaticos(self) -> list[tuple[str, Path]]:
        return [(e.nombre, e.estaticos) for e in self.extensiones if e.estaticos is not None]


# Las vistas que la web del núcleo pinta por su cuenta: una extensión no puede quitarles el id.
VISTAS_NUCLEO = frozenset(
    {"bandeja", "chat", "ajustes", "silla", "directo", "empresas", "roles", "todas"}
)


def cargar(ref: str, cfg: Config) -> Extension:
    """Importa `paquete.modulo:objeto` y devuelve la `Extension` (si es una fábrica, la llama)."""
    modulo, _, attr = ref.partition(":")
    if not modulo or not attr:
        raise ValueError(
            i18n.t("extensión {0}: se espera «paquete.modulo:objeto»").format(repr(ref))
        )
    obj = getattr(importlib.import_module(modulo), attr)
    if not isinstance(obj, Extension) and callable(obj):
        obj = obj(cfg)
    if not isinstance(obj, Extension):
        raise TypeError(i18n.t("extensión {0}: no es una Extension").format(repr(ref)))
    return obj


def registro_de(
    cfg: Config, extra: Sequence[Extension] = (), *, tolerante: bool = False
) -> Registro:
    """El registro con las extensiones de la config y las que se pasen a mano (tests).

    Con `tolerante=True` (la terminal: `bandeja tablero`), una extensión que no carga (el módulo
    no importa, p. ej. porque el paquete editable apunta a una carpeta que cambió de rama) se
    salta: queda en `registro.omitidas` y en el log, y las demás siguen. Sin él, la
    primera que falla aborta, que es lo que quiere el servidor web."""
    cargadas: list[Extension] = []
    omitidas: list[tuple[str, str]] = []
    for ref in cfg.extensiones:
        try:
            cargadas.append(cargar(ref, cfg))
        except Exception as exc:
            if not tolerante:
                raise
            log.warning(
                i18n.t("extensión %s no carga y se salta: %s: %s"), ref, type(exc).__name__, exc
            )
            omitidas.append((ref, f"{type(exc).__name__}: {exc}"))
    registro = Registro([*cargadas, *extra])
    registro.omitidas = omitidas
    return registro
