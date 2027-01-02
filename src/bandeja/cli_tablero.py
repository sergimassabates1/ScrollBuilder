"""`bandeja tablero`: la puerta de lectura y escritura del store desde la terminal y las sesiones.

Imita a ArtifactData: cada escritura sobre un documento existente lleva `--if-version`; si la
versión no cuadra, sale con código 3 y `{"error": "version", "current": N}` por stderr.

Las extensiones pueden cerrar colecciones (`Extension.privadas`: datos que solo lee la web) y
documentos (`Extension.protegidos`: los que solo se escriben por su ruta de la API).

El núcleo cierra además a la escritura, siempre, lo que sostiene sus propios frenos: las
conversaciones y su gasto (`runs`, `sessions`, `gastos`: de ahí salen el límite por proyecto y las
reglas concedidas a una conversación), `config/permisos`, `config/git`, los de la limpieza
(`config/limpieza`, `config/limpieza-pasada`, `config/resueltas`) y los de las tareas automáticas
(`config/automaticas`, `config/automaticas-estado`, `config/concurrencia`, `config/apagado`,
`config/reparto`, `config/bloqueos`, `config/relleno` y `pausas`). Se leen como antes; los escribe
el servidor. De `directivas` solo se anota `discusion` y `lastAction`. Nada de esto depende de
`BANDEJA_SESSION`.
Sin otro lanzador, una conversación que abrieron las tareas automáticas (y sus subagentes y
comandos, que heredan `BANDEJA_SESSION`) no puede dar tareas a Claude: ni crearlas con un
responsable distinto de `yo` ni cambiarlo a otro. Y el `status` y el `scope` solo los cambia (o
borra) en su tarea y en las que ella creó: en las demás lee y anota, y no les quita lo que las
hace esperar (`_comprobar_espera`). No escribe `dadaAt` en ninguna. Tampoco toca la pausa, el foco
ni el veto, ni con un cambio en tareas u objetivos que deje sin freno una tarea frenada (tampoco
cerrando la suya para reabrirla después).

Que la orden sale de una tarea automática se sabe por `BANDEJA_SESSION` y, en Linux con systemd,
también por el scope del proceso (`bandeja-run-<run>.scope`): quitar la variable no basta. En macOS
y sin systemd solo queda la variable.

No es un aislamiento: quien ejecuta código en el equipo puede abrir el store o salirse del scope.
"""

import argparse
import contextlib
import json
import os
import sys
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from bandeja import (
    bloqueos,
    directivas,
    git_tareas,
    i18n,
    modelo_tarea,
    modelos,
    objetivos_cambiar,
    objetivos_modelo,
    piezas,
    recordatorios,
    repetidas,
    resultados,
    sitio,
)
from bandeja.mcp_bandeja import ENV_SESION
from bandeja.store import Doc, Store, VersionConflict, _mezclar
from bandeja.tareas import (
    bloquea_a_otras,
    desbloquean_prioritaria,
    es_ia,
    es_prioritaria,
    espera_al_usuario,
    estado,
)
from bandeja.visuales import Visuales
from bandeja.volcado import huella, importar, volcar

CONFLICTO = 3
INVALIDO = 2

SOLO_LECTURA = frozenset({"runs", "sessions", "gastos"})
DOCS_DEL_NUCLEO = frozenset(
    {
        ("config", "permisos"),
        ("config", "git"),
        # Las tareas automáticas: una no puede encenderlas, subirse el límite ni borrar sus topes.
        ("config", "automaticas"),
        # La limpieza del tablero: una no puede encender su gasto ni dar por aceptada una propuesta.
        ("config", "limpieza"),
        ("config", "limpieza-pasada"),
        ("config", "resueltas"),
        # Las oportunidades: una tarea no enciende su gasto ni se aprueba una propuesta.
        ("config", "oportunidades"),
        ("config", "oportunidades-estado"),
        ("config", "siguientes"),
        ("config", "siguientes-estado"),
        ("config", "automaticas-estado"),
        ("config", "concurrencia"),
        ("config", "apagado"),
        ("config", "asesor"),
        ("config", "niveles"),  # en qué proyectos arranca solo lo prioritario
        ("config", "reparto"),  # qué parte del gasto toca a cada proyecto
        ("config", "modelo-tarea"),  # una tarea no se sube de modelo
        ("config", "modelos"),  # ni se lo sube a todas
        # Sostienen la pausa de todo o de un proyecto, el apagado y el modo relleno.
        ("config", "bloqueos"),
        ("config", "relleno"),
    }
)
# Borrar la pausa de una tarea la suelta: la quita la persona desde su ficha.
# Tampoco `gasto_tarea`: desde cuándo cuenta el tope y qué tarea no se corta por el límite.
# Ni `acciones`: ahí está el «sí» de la persona a crear un proyecto (`proyecto_nuevo`).
# Ni `publicaciones`: el «sí» a sacar una web a internet. Está cerrada también con su extensión
# apagada: si no, una conversación dejaría escrito un sí que valdría al encenderla.
COLECCIONES_DEL_NUCLEO = frozenset({"pausas", "gasto_tarea", "acciones", "publicaciones"})
# De una directiva por aquí solo se anota lo que se habla de ella; crearla, cambiarla o retirarla
# lo cambia todo (un veto menos) y va por su ruta.
ANOTABLE_DIRECTIVA = frozenset({"discusion", "lastAction"})


# La pausa, el foco, el veto y el modo relleno los pone la persona: una tarea automática no
FRENOS = frozenset({"directivas", "pausas"})
DOCS_FRENOS = frozenset({("config", "bloqueos"), ("config", "relleno"), ("config", "niveles")})


def db_path() -> Path:
    """`BANDEJA_DB` (la ponen los runs) o el de la config. Nunca depende de la carpeta actual: un
    store por carpeta serían varias fuentes de verdad."""
    env = os.environ.get("BANDEJA_DB")
    if env:
        return Path(env)
    from bandeja.config import cargar_config

    return cargar_config().store_path


def _ruta_cerradas() -> Path:
    return db_path().with_name(db_path().name + ".cerradas.json")


def _cerradas() -> tuple[set[str], set[tuple[str, str]], bool]:
    """Colecciones privadas y documentos protegidos que declaran las extensiones de la config, y
    si alguna lanza las tareas (`lanza_tareas`).

    Una extensión que no carga no tumba la herramienta (si la carpeta del paquete cambia
    de rama, todo `bandeja tablero` fallaba): se avisa por stderr y se siguen cerrando las
    colecciones que esa extensión cerró la última vez que cargó (guardadas junto al store). Falla
    cerrado, no abierto."""
    from bandeja.config import cargar_config
    from bandeja.extensiones import registro_de

    try:
        registro = registro_de(cargar_config(), tolerante=True)
    except FileNotFoundError as exc:
        # `BANDEJA_CONFIG` señala un fichero que no está: sin saber qué cierran las extensiones no
        # se toca nada (falla cerrado). Sin la variable, la config de serie no tiene extensiones.
        cerrado = i18n.t("no se puede comprobar qué está cerrado: {0}")
        raise ValueError(cerrado.format(exc)) from exc
    privadas, protegidos = registro.privadas(), registro.protegidos()
    lanza = registro.lanza_tareas()
    cache = _ruta_cerradas()
    if not registro.omitidas:
        # la caché es un respaldo: sin ella, solo se pierde ese respaldo
        with contextlib.suppress(OSError):
            cache.write_text(
                json.dumps(
                    {
                        "privadas": sorted(privadas),
                        "protegidos": sorted(protegidos),
                        "lanzaTareas": lanza,
                    }
                ),
                encoding="utf-8",
            )
        return privadas, protegidos, lanza
    for ref, motivo in registro.omitidas:
        aviso = i18n.t("aviso: la extensión {0} no carga y se salta ({1})")
        print(aviso.format(ref, motivo), file=sys.stderr)
    try:
        previo = json.loads(cache.read_text(encoding="utf-8"))
        privadas |= {str(c) for c in previo.get("privadas", [])}
        protegidos |= {(str(c), str(d)) for c, d in previo.get("protegidos", [])}
        lanza = lanza or previo.get("lanzaTareas") is True
    except (OSError, ValueError, TypeError):
        print(
            i18n.t("aviso: sin lista guardada de lo que cerraban; solo vale lo de las que cargan"),
            file=sys.stderr,
        )
    return privadas, protegidos, lanza


def _valor(texto: str) -> Any:
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        return texto


def _datos(arg: str) -> Any:
    if arg == "-":
        return json.loads(sys.stdin.read())
    if arg.startswith("@"):
        return json.loads(Path(arg[1:]).read_text(encoding="utf-8"))
    return json.loads(arg)


def _comprobar(destinos: list[tuple[Any, Any]], escribe: bool) -> None:
    privadas, protegidos, _ = _cerradas()
    for coll, doc_id in destinos:
        if coll in privadas:
            mal = i18n.t("la colección {0} no se toca con bandeja tablero: solo la web")
            raise ValueError(mal.format(coll))
        if escribe and coll in SOLO_LECTURA:
            mal = i18n.t(
                "la colección {0} es de solo lectura en bandeja tablero: guarda las "
                "conversaciones y su gasto, y la escribe el servidor"
            )
            raise ValueError(mal.format(coll))
        if escribe and (
            coll in COLECCIONES_DEL_NUCLEO or (coll, doc_id) in protegidos | DOCS_DEL_NUCLEO
        ):
            raise ValueError(
                i18n.t("{0}/{1} no se escribe con bandeja tablero: va por su ruta").format(
                    coll, doc_id
                )
            )


def _comprobar_directivas(writes: list[Any]) -> None:
    for w in writes:
        if not isinstance(w, dict) or w.get("collection") != directivas.COLECCION:
            continue
        datos = w.get("data")
        solo_anota = isinstance(datos, dict) and datos.keys() <= ANOTABLE_DIRECTIVA
        if w.get("op") != "update" or not solo_anota:
            raise ValueError(
                f"directivas/{w.get('doc_id')}: con bandeja tablero solo se anota `discusion` y "
                "`lastAction` (update); crear, cambiar o retirar una directiva va por su ruta"
            )


def _comprobar_importar(store: Store, dump_dir: Path) -> None:
    """`importar` solo crea, pero crear también cambia un freno (un run con tokens negativos, un
    permiso «siempre»): lo cerrado se restaura solo en un store sin conversaciones."""
    if not any(store.versiones(c) for c in SOLO_LECTURA):
        return
    cerrados = DOCS_DEL_NUCLEO | _cerradas()[1]
    for ruta in dump_dir.glob("*/*.json"):
        coll, doc_id = ruta.parent.name, ruta.stem
        enteras = SOLO_LECTURA | COLECCIONES_DEL_NUCLEO | {directivas.COLECCION}
        if coll in enteras or (coll, doc_id) in cerrados:
            mal = i18n.t(
                "{0}/{1} solo se importa en un store sin conversaciones (restaurar un respaldo "
                "en una instalación nueva)"
            )
            raise ValueError(mal.format(coll, doc_id))


CGROUP = Path("/proc/self/cgroup")  # solo existe en Linux


def _runs_del_scope() -> list[str]:
    """Los runs en cuyo scope de systemd corre este proceso."""
    try:
        rutas = CGROUP.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return []
    from bandeja.config import cargar_config

    prefijos = ["bandeja-run-"]
    with contextlib.suppress(OSError, ValueError):  # los de una instalación anterior, aún vivos
        prefijos += [p for p in cargar_config().scopes_legado if p]
    return [
        parte.removeprefix(p).removesuffix(".scope")
        for parte in rutas.replace("\n", "/").split("/")
        if parte.endswith(".scope")
        for p in prefijos
        if parte.startswith(p)
    ]


def _sesiones_de_la_orden(store: Store) -> Iterator[str]:
    # Antes el scope que las variables: desde una automática no vale decir que se es otra.
    # El scope lleva el id del run que arrancó el proceso; un mensaje que entra en un `claude` ya
    # en marcha es otro run, pero de la misma conversación.
    for rid in _runs_del_scope():
        run = store.get("runs", rid)
        if run and (sid := run["data"].get("session")):
            yield str(sid)
    for nombre in ("BANDEJA_SESSION", ENV_SESION):  # los runs ponen la primera; los MCP, la otra
        if sid := os.environ.get(nombre):
            yield sid


def _automatica(store: Store) -> Doc | None:
    """La conversación de las tareas automáticas de la que sale la orden; None si no lo es."""
    for sid in _sesiones_de_la_orden(store):
        sesion = store.get("sessions", sid)
        if sesion and (sesion["data"].get("launcher") or sesion["data"].get("review")):
            return None if _cerradas()[2] else sesion  # con otro lanzador, sus reglas
    return None


def _la_pidio_la_persona(store: Store, sesion: Doc) -> bool:
    """Si el turno de la orden lo arrancó la persona al escribir o contestar en una automática:
    su `usuarioAt` no es anterior al run. Lo que siga solo después vuelve a ser automático."""
    s = sesion["data"]
    ultimo = str((s.get("lastRun") or {}).get("id") or "")
    for rid in (*_runs_del_scope(), ultimo):
        run = store.get("runs", rid) if rid else None
        if run and run["data"].get("session") == sesion["id"]:
            creado = str(run["data"].get("createdAt") or "")[:19]  # `usuarioAt` va sin milésimas
            return bool(creado) and str(s.get("usuarioAt") or "")[:19] >= creado
    return False


def _frenos(vista: directivas.Vista, pausa: bloqueos.Bloqueos, tarea: dict[str, Any]) -> set[str]:
    """Qué impide arrancar la tarea por orden de la persona."""
    try:
        puestos = {
            "veto": vista.bloqueo(tarea) is not None,
            "foco": not vista.en_foco(tarea),
            "pausa": pausa.bloquea(str(tarea.get("scope") or "")),
        }
    except Exception:  # una tarea que no se puede mirar tampoco arranca
        return {"veto", "foco", "pausa"}
    return {nombre for nombre, puesto in puestos.items() if puesto}


CERRADAS = ("done", "cancelled")


def _lista(valor: Any) -> list[str]:
    return [x for x in valor if isinstance(x, str)] if isinstance(valor, list) else []


def _hijas(tid: str, tasks: dict[str, dict[str, Any]]) -> set[str]:
    return {
        i
        for i, h in tasks.items()
        if i != tid and (h.get("epic") == tid or (not h.get("epic") and h.get("from") == tid))
    }


def _empieza(tarea: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(tarea.get("start")))
    except ValueError:
        return None


def _comprobar_espera(
    antes: dict[str, dict[str, Any]], despues: dict[str, dict[str, Any]], propias: set[Any]
) -> None:
    """A una tarea de otros que Claude pueda arrancar no se le quita lo que la hace esperar:
    `later`, una tarea sin hacer de su `blockedBy` (tampoco convirtiendo esa en recordatorio), una
    fecha de inicio por llegar, su pregunta abierta a la persona o las hijas de un plan. Que la
    bloqueadora se cierre sí la libera: es el recorrido normal."""
    hoy = datetime.now().astimezone().date()
    for tid, previa in antes.items():
        tarea = despues.get(tid)
        if tarea is None or tid in propias or not es_ia(tarea) or estado(tarea) in CERRADAS:
            continue
        esperaba = [
            b
            for b in _lista(previa.get("blockedBy"))
            if estado(antes.get(b, {})) != "done" and bloquea_a_otras(antes.get(b))
        ]
        sigue = _lista(tarea.get("blockedBy"))
        inicio, nuevo = _empieza(previa), _empieza(tarea)
        hijas = _hijas(tid, antes) if previa.get("kind") == "plan-epic" else set()
        quita = {
            "`later`": previa.get("later") is True and tarea.get("later") is not True,
            "`blockedBy`": any(
                b not in sigue or not bloquea_a_otras(despues.get(b)) for b in esperaba
            ),
            "`start`": inicio is not None and inicio > hoy and (nuevo is None or nuevo < inicio),
            "`question`": espera_al_usuario(previa) and not espera_al_usuario(tarea),
            # Borrar una hija que ella misma creó no cuenta: deja el plan como estaba
            "el plan (`kind` o sus hijas)": bool(hijas)
            and (
                tarea.get("kind") != "plan-epic"
                or (not _hijas(tid, despues) and not hijas <= propias)
            ),
        }
        if que := [nombre for nombre, quitado in quita.items() if quitado]:
            raise ValueError(
                f"tasks/{tid}: una tarea automática no le quita {', '.join(que)} a una tarea que "
                "no es suya; anótalo y que lo decida la persona"
            )


def _comprobar_frenos(store: Store, writes: list[Any], propias: set[Any]) -> None:
    """Una tarea automática no levanta el foco, un veto, una pausa ni «solo lo prioritario»,
    toque el campo que toque (área, objetivo, texto, prioridad, `blockedBy`, el padre de un
    objetivo…): se comparan antes y después de sus escrituras las tareas que luego pueda arrancar
    Claude (ni de la persona ni cerradas). Las suyas cuentan también cerradas, porque las puede
    reabrir."""
    if not any(isinstance(w, dict) and w.get("collection") in ("tasks", "goals") for w in writes):
        return
    antes = {c: {d["id"]: d["data"] for d in store.list(c)} for c in ("tasks", "goals")}
    despues = {c: dict(docs) for c, docs in antes.items()}
    for w in writes:
        if not isinstance(w, dict) or w.get("collection") not in despues:
            continue
        docs, i, datos = despues[w["collection"]], str(w.get("doc_id")), w.get("data")
        if w.get("op") == "delete":
            docs.pop(i, None)
        elif isinstance(datos, dict):
            docs[i] = _mezclar(docs.get(i, {}), datos) if w.get("op") == "update" else datos

    _comprobar_espera(antes["tasks"], despues["tasks"], propias)
    vigentes, _ = directivas.leer_con_ilegibles(store)
    pausa = bloqueos.leer(store)
    solo_prio = bloqueos.solo_prioritarias(store)
    if not vigentes and not pausa.scopes and not solo_prio:
        return

    def mirar(tablas: dict[str, dict[str, Any]]) -> dict[str, set[str]]:
        tasks = {i: {**d, "id": i} for i, d in tablas["tasks"].items()}
        vista = directivas.vista(vigentes, tablas["goals"], tasks)
        libres = desbloquean_prioritaria(tasks) if solo_prio else set()
        return {
            i: _frenos(vista, pausa, t)
            | (
                {"solo lo prioritario"}
                if str(t.get("scope") or "") in solo_prio
                and not es_prioritaria(t)
                and i not in libres
                else set()
            )
            for i, t in tasks.items()
        }

    queda = mirar(despues)
    for tid, frenos in mirar(antes).items():
        tarea = despues["tasks"].get(tid)
        if tarea is None or not es_ia(tarea) or (estado(tarea) in CERRADAS and tid not in propias):
            continue
        if frenos - queda[tid]:
            raise ValueError(
                f"tasks/{tid}: con este cambio dejaría de estar frenada por el foco, un veto, "
                "una pausa o «solo lo prioritario», y eso lo decide la persona; anótalo y que lo "
                "decida"
            )


def _comprobar_objetivos(store: Store, writes: list[Any], suyos: set[Any]) -> set[str]:
    """Una tarea automática no cambia los objetivos de la persona ni los que no propuso su sesión
    (solo su avance, sus fechas y el paso a logrado), ni crea uno como de la persona, ni activa los
    que propone. `suyos` son las marcas `goals/<id>` de su conversación; devuelve las que crea."""
    nuevos: set[str] = set()
    for w in writes:
        if not isinstance(w, dict) or w.get("collection") != "goals":
            continue
        gid, datos, op = str(w.get("doc_id")), w.get("data"), w.get("op")
        previo = store.get("goals", gid)
        antes = previo["data"] if previo else None
        propio = f"goals/{gid}" in suyos | nuevos
        if op == "delete":
            if antes is not None and (not propio or objetivos_modelo.de_la_persona(antes)):
                raise ValueError(
                    f"goals/{gid}: una tarea automática no borra objetivos que no propuso"
                )
            continue
        if not isinstance(datos, dict):
            continue
        despues = _mezclar(antes or {}, datos) if op == "update" else dict(datos)
        if antes is None:
            if despues.get("decidedBy", "yo") == "yo":
                raise ValueError(
                    f'goals/{gid}: un objetivo de una tarea automática lleva "decidedBy" y no '
                    'es "yo"'
                )
            nuevos.add(f"goals/{gid}")
        objetivos_cambiar.comprobar_permiso(antes, despues, "automatica")
        if antes is not None and not propio:
            objetivos_cambiar.comprobar_ajeno(antes, despues)
    return nuevos


def _peso(store: Store, antes: dict[str, Any], datos: dict[str, Any], op: Any) -> float:
    """Cuánto más caro sería el modelo de la tarea después de escribir `datos`."""
    despues = datos if op == "set" else _mezclar(antes, datos)

    def de(tarea: dict[str, Any]) -> float:
        sano = {**tarea, "scope": str(tarea.get("scope") or "")}
        if not isinstance(sano.get("labels"), list):
            sano["labels"] = []
        return float(modelos.MODELOS[modelo_tarea.de_serie(store, sano)[1]]["peso"])

    return de(despues) - de(antes)


def _comprobar_manos(store: Store, writes: list[Any]) -> tuple[str, set[str]] | None:
    """Una tarea automática puede dejarle a Claude las tareas que crea, pero no darle una que ya
    existía ni volver a crear la suya, y solo mueve de estado o de proyecto la suya y las que
    creó, salvo en el turno que pide la persona. Devuelve su
    conversación y las que estas escrituras crean, para apuntarlas."""
    sesion = _automatica(store)
    if sesion is None:
        return None
    s = sesion["data"]
    propias = {s.get("task"), s.get("review"), *(s.get("creadas") or [])}
    solo_prio = bloqueos.solo_prioritarias(store)
    borradas: set[str] = set()
    nuevas: set[str] = set()
    pedido = s.get("launcher") and _la_pidio_la_persona(store, sesion)
    for w in writes:
        if isinstance(w, dict) and (
            w.get("collection") in FRENOS or (w.get("collection"), w.get("doc_id")) in DOCS_FRENOS
        ):
            raise ValueError(
                f"{w.get('collection')}/{w.get('doc_id')}: la pausa, el foco y el veto los pone "
                "la persona, no una tarea automática"
            )
        if not isinstance(w, dict) or w.get("collection") != "tasks":
            continue
        tid, datos, op = str(w.get("doc_id")), w.get("data"), w.get("op")
        antes = store.get("tasks", tid)
        ajena = antes is not None and tid not in propias
        if op == "delete":
            if ajena:  # borrar y volver a crear sería moverla
                mal = i18n.t("tasks/{0}: una tarea automática no borra tareas de otros")
                raise ValueError(mal.format(tid))
            borradas.add(tid)
            continue
        if not isinstance(datos, dict):
            continue
        dada = (antes["data"] if antes else {}).get("dadaAt")
        if datos.get("dadaAt") not in (None, {"__delete__": True}, dada):
            raise ValueError(
                f"tasks/{tid}: `dadaAt` dice que la persona se la volvió a dar a Claude; no lo "
                "escribe una tarea automática"
            )
        if antes is not None and _peso(store, antes["data"], datos, op) > 0:
            raise ValueError(
                f"tasks/{tid}: una tarea automática no sube el modelo de una tarea (etiqueta "
                "`tipo:`, `kind`, `tamano` o proyecto); anótalo y que la persona decida"
            )
        if antes is None:
            nuevas.add(tid)
        elif (
            ajena
            and not pedido
            and any(
                (op == "set" or k in datos) and datos.get(k) != antes["data"].get(k)
                for k in ("status", "scope")
            )
        ):
            mal = i18n.t(
                "tasks/{0}: una tarea automática solo cambia `status` o `scope` de su tarea y "
                "de las que ha creado; en esta, anótalo y que la persona decida"
            )
            raise ValueError(mal.format(tid))
        if op != "set" and "owner" not in datos:
            continue
        owner = datos.get("owner")
        if owner in (None, "yo", {"__delete__": True}):
            continue
        if antes is None and tid not in propias | borradas:
            if str(datos.get("scope") or "") in solo_prio and es_prioritaria(datos):
                mal = i18n.t(
                    "tasks/{0}: con «solo lo prioritario», lo prioritario lo elige la persona; "
                    "crea la tarea con `priority` 3 o 4"
                )
                raise ValueError(mal.format(tid))
            continue
        if antes is None or tid in borradas or antes["data"].get("owner") != owner:
            mal = i18n.t(
                "tasks/{0}: una tarea automática no le da a Claude una tarea que ya existía; no "
                "cambies su `owner` y la persona decide"
            )
            raise ValueError(mal.format(tid))
    objetivos = _comprobar_objetivos(store, writes, propias)
    _comprobar_frenos(store, writes, propias | nuevas)
    nuevas |= objetivos
    return sesion["id"], nuevas


def _poner_proyecto(store: Store, writes: list[Any]) -> None:
    """La tarea que crea una conversación con proyecto es de ese proyecto aunque no lo diga: sin
    `scope` saldría como «Para todos» y fuera de su lista. `"scope": ""` sí es para todos."""
    for sid in _sesiones_de_la_orden(store):
        if sesion := store.get("sessions", sid):
            break
    else:
        return
    if not (scope := sesion["data"].get("scope")):
        return
    for w in writes:
        if not isinstance(w, dict) or w.get("collection") != "tasks" or w.get("op") != "set":
            continue
        datos = w.get("data")
        if not isinstance(datos, dict) or datos.get("scope") is not None:
            continue
        if store.get("tasks", str(w.get("doc_id"))) is None:
            datos["scope"] = scope


def _marcar_pedidas(store: Store, writes: list[Any]) -> None:
    """Los encargos que Claude apunta en una conversación de la persona (no en una automática):
    su entrega vuelve al Feed como carta «Resultado». Cuáles son, en `resultados.encargo`."""
    sid = os.environ.get("BANDEJA_SESSION") or os.environ.get(ENV_SESION)
    sesion = store.get("sessions", sid) if sid else None
    if sesion is None or sesion["data"].get("auto") or _automatica(store) is not None:
        return
    if not piezas.activas(store):
        return
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    for w in writes:
        if not isinstance(w, dict) or w.get("collection") != "tasks" or w.get("op") == "delete":
            continue
        datos = w.get("data")
        if not isinstance(datos, dict) or not resultados.encargo(datos):
            continue
        if store.get("tasks", str(w.get("doc_id"))) is None:
            datos["pedida"] = at


def _comprobar_prueba(store: Store, writes: list[Any]) -> None:
    """Desde una conversación, un encargo no se entrega sin captura, demo o enlace en vivo."""
    sid = os.environ.get("BANDEJA_SESSION") or os.environ.get(ENV_SESION)
    if not sid or store.get("sessions", sid) is None or not piezas.activas(store):
        return  # fuera de la bandeja no hay `mostrar` con que cumplirlo
    leido = _config_y_registro()
    if leido is None:
        return
    visuales = Visuales(leido[0].visuales, ())

    def meta(vid: str) -> dict[str, Any] | None:
        try:
            return visuales.meta(vid) or None
        except (OSError, ValueError, KeyError):
            return None

    finales: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}  # id → (antes, después)
    for w in writes:
        if not isinstance(w, dict) or w.get("collection") != "tasks":
            continue
        tid = str(w.get("doc_id"))
        previo = store.get("tasks", tid)
        base: dict[str, Any] = previo["data"] if previo else {}
        antes, ahora = finales.get(tid, (base, base))
        datos = w.get("data")
        if w.get("op") == "delete" or not isinstance(datos, dict):
            continue
        # un lote puede escribir varias veces la misma: cuenta cómo queda al final
        finales[tid] = (antes, datos if w.get("op") == "set" else _mezclar(ahora, datos))
    for tid, (antes, despues) in finales.items():
        if not (resultados.pedida(antes) or resultados.pedida(despues)):
            continue
        if motivo := resultados.motivo_sin_prueba(tid, antes, despues, meta):
            raise ValueError(motivo)


def _conservar_pedida(store: Store, writes: list[Any]) -> None:
    """Un `set` que reescribe la tarea entera sin la marca no la borra."""
    for w in writes:
        if not isinstance(w, dict) or w.get("collection") != "tasks" or w.get("op") != "set":
            continue
        datos = w.get("data")
        previo = store.get("tasks", str(w.get("doc_id")))
        if isinstance(datos, dict) and previo and previo["data"].get("pedida"):
            datos.setdefault("pedida", previo["data"]["pedida"])


def _apuntar_creadas(store: Store, manos: tuple[str, set[str]] | None) -> None:
    """En su conversación, que `bandeja tablero` no escribe."""
    if manos is None or not manos[1]:
        return
    sid, nuevas = manos
    for _ in range(5):  # el servidor escribe la conversación mientras el run vive
        sesion = store.get("sessions", sid)
        if sesion is None:
            return
        creadas = sorted({*(sesion["data"].get("creadas") or []), *nuevas})
        with contextlib.suppress(VersionConflict):
            store.update("sessions", sid, {"creadas": creadas}, sesion["version"])
            return


def _comprobar_timeline(coll: Any, data: Any) -> None:
    """`timeline` de una tarea es una lista de dicts.

    Pegar un `{"timeline": [...]}` sin desenvolver rompe lo que lee el historial.
    `{"__delete__": true}` (borrar el campo con `update`) sí se admite.
    """
    if coll != "tasks" or not isinstance(data, dict) or "timeline" not in data:
        return
    tl = data["timeline"]
    if tl == {"__delete__": True}:
        return
    if not isinstance(tl, list) or not all(isinstance(e, dict) for e in tl):
        raise ValueError(
            i18n.t(
                "timeline debe ser una lista de objetos; si pegaste un objeto con la clave "
                '"timeline", desenvuélvela: usa el valor de la clave "timeline", no el objeto '
                "entero"
            )
        )


def _comprobar_cierre(store: Store, writes: list[Any]) -> None:
    """Una tarea con su PR sin fusionar (o sin desplegar) no pasa a `done`."""
    cierran = [
        w
        for w in writes
        if isinstance(w, dict)
        and w.get("collection") == "tasks"
        and w.get("op") != "delete"
        and isinstance(w.get("data"), dict)
        and w["data"].get("status") == "done"
    ]
    if not cierran:
        return
    leido = _config_y_registro()
    if leido is None or leido[1].sigue_git():
        return
    for w in cierran:
        tid = str(w.get("doc_id"))
        previo = store.get("tasks", tid)
        antes = previo["data"] if previo else {}
        despues = w["data"] if w.get("op") == "set" else {**antes, **w["data"]}
        if motivo := git_tareas.motivo_no_cerrar(leido[0], tid, antes, despues):
            raise ValueError(motivo)


def _config_y_registro() -> tuple[Any, Any] | None:
    from bandeja.config import cargar_config
    from bandeja.extensiones import registro_de

    try:
        cfg = cargar_config()
        return cfg, registro_de(cfg, tolerante=True)
    except (OSError, ValueError):
        return None


def _aviso_apagada(store: Store, tid: str) -> str | None:
    from bandeja import ofrecer_automaticas

    cfg, registro = _config_y_registro() or (None, None)
    return ofrecer_automaticas.aviso(store, cfg, registro, tid, datetime.now(UTC))


def _github(store: Store) -> Any:
    leido = _config_y_registro()
    if leido is None:
        raise ValueError(i18n.t("no se puede leer la configuración"))
    if leido[1].sigue_git():
        raise ValueError("el GitHub de las tareas ya lo lee una extensión")
    return {"actualizadas": git_tareas.actualizar(leido[0], store, datetime.now(UTC))}


def registrar(sub: Any) -> None:
    en = i18n.idioma() == "en"
    tb = sub.add_parser(
        "tablero", help=i18n.t("Tareas del store local (lee y escribe como ArtifactData)")
    )
    acc = tb.add_subparsers(dest="action", required=True)
    for nombre in ("get", "list", "query", "set", "update", "delete"):
        p = acc.add_parser(nombre)
        p.add_argument("--coll", required=True)
        if nombre not in ("list", "query"):
            p.add_argument("--id", required=True)
        if nombre in ("set", "update"):
            p.add_argument("--data", required=True, help=i18n.t("JSON, @fichero o - (stdin)"))
        if nombre in ("set", "update", "delete"):
            p.add_argument("--if-version", type=int)
        if nombre == "query":
            p.add_argument(
                "--where",
                nargs=3,
                action="append",
                default=[],
                metavar=("FIELD", "OP", "VALUE") if en else ("CAMPO", "OP", "VALOR"),
            )
        if nombre in ("list", "query"):
            p.add_argument("--out-dir", type=Path)
    b = acc.add_parser("batch")
    b.add_argument("--data", required=True, help=i18n.t("Lista de writes: JSON, @fichero o -"))
    rec = acc.add_parser("recordar", help=i18n.t("Crea un recordatorio para la persona"))
    rec.add_argument("--titulo", required=True)
    rec.add_argument("--cuando", required=True, help=i18n.t("AAAA-MM-DD o AAAA-MM-DDTHH:MM"))
    rec.add_argument("--detalle", default="")
    rec.add_argument("--pregunta", default="", help=i18n.t("Lo que se decide desde la carta"))
    rec.add_argument("--opcion", action="append", default=[], help=i18n.t("Una opción (de 2 a 4)"))
    rec.add_argument("--recomendada", default="", help=i18n.t("El texto de la opción recomendada"))
    rec.add_argument(
        "--proyecto", help=i18n.t("id del proyecto (por defecto, el de la conversación)")
    )
    imp = acc.add_parser("importar", help=i18n.t("Importa un volcado de ArtifactData (out_dir)"))
    imp.add_argument("dir", type=Path)
    vol = acc.add_parser("volcar", help=i18n.t("Vuelca todo el store con el formato de out_dir"))
    vol.add_argument("--out-dir", type=Path, required=True)
    acc.add_parser("huella", help=i18n.t("sha256 del contenido del store"))
    acc.add_parser(
        "github", help=i18n.t("Lee ya la rama, el PR y la fase de las tareas (con `gh`)")
    )


def _imprimir(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def _decir(avisos: list[str]) -> None:
    """Por stderr, que la salida es el documento."""
    for aviso in avisos:
        print(aviso, file=sys.stderr)


def main(args: argparse.Namespace, *, github: bool = True) -> int:
    """`github=False`: quien envuelve la orden ya lleva el GitHub de las tareas."""
    a = args.action
    try:
        store = Store(db_path())
        if a in ("get", "list", "query"):
            _comprobar([(args.coll, None)], escribe=False)
        if a in ("set", "update", "delete"):
            _comprobar([(args.coll, args.id)], escribe=True)
        if a == "get":
            _imprimir(store.get(args.coll, args.id))
        elif a in ("list", "query"):
            where = [(c, op, _valor(v)) for c, op, v in getattr(args, "where", [])]
            docs = store.query(args.coll, where) if where else store.list(args.coll)
            if args.out_dir:
                carpeta = args.out_dir / args.coll
                carpeta.mkdir(parents=True, exist_ok=True)
                for d in docs:
                    (carpeta / f"{d['id']}.json").write_text(
                        json.dumps(d["data"], ensure_ascii=False, indent=2), encoding="utf-8"
                    )
                _imprimir([{"id": d["id"], "version": d["version"]} for d in docs])
            else:
                _imprimir(docs)
        elif a in ("set", "update"):
            datos = _datos(args.data)
            _comprobar_timeline(args.coll, datos)
            alta = [{"op": a, "collection": args.coll, "doc_id": args.id, "data": datos}]
            _poner_proyecto(store, alta)
            avisos = sitio.objetivo_al_crear(store, alta)
            _comprobar_directivas(
                [{"op": a, "collection": args.coll, "doc_id": args.id, "data": datos}]
            )
            manos = _comprobar_manos(
                store, [{"op": a, "collection": args.coll, "doc_id": args.id, "data": datos}]
            )
            repetidas.comprobar_escritura(
                store, [{"op": a, "collection": args.coll, "doc_id": args.id, "data": datos}]
            )
            if github:
                _comprobar_cierre(
                    store, [{"op": a, "collection": args.coll, "doc_id": args.id, "data": datos}]
                )
            escritura = [{"op": a, "collection": args.coll, "doc_id": args.id, "data": datos}]
            _conservar_pedida(store, escritura)
            _marcar_pedidas(store, escritura)
            _comprobar_prueba(store, escritura)
            escribir = store.set if a == "set" else store.update
            doc = escribir(args.coll, args.id, datos, args.if_version)
            _apuntar_creadas(store, manos)
            _imprimir(doc)
            if (
                a == "set"
                and args.coll == "tasks"
                and str(doc["data"].get("source") or "").startswith("usuario")
                and piezas.activas(store)
                and (apagada := _aviso_apagada(store, args.id))
            ):
                avisos = [*avisos, apagada]
            _decir(avisos)
        elif a == "delete":
            _comprobar_directivas([{"op": a, "collection": args.coll, "doc_id": args.id}])
            _comprobar_manos(store, [{"op": a, "collection": args.coll, "doc_id": args.id}])
            store.delete(args.coll, args.id, args.if_version)
            _imprimir({"deleted": args.id})
        elif a == "batch":
            writes = _datos(args.data)
            if isinstance(writes, list):
                _comprobar(
                    [(w.get("collection"), w.get("doc_id")) for w in writes if isinstance(w, dict)],
                    escribe=True,
                )
                for w in writes:
                    if isinstance(w, dict):
                        _comprobar_timeline(w.get("collection"), w.get("data"))
                _poner_proyecto(store, writes)
                avisos = sitio.objetivo_al_crear(store, writes)
                _comprobar_directivas(writes)
            manos = _comprobar_manos(store, writes) if isinstance(writes, list) else None
            if isinstance(writes, list):
                repetidas.comprobar_escritura(store, writes)
                if github:
                    _comprobar_cierre(store, writes)
                _conservar_pedida(store, writes)
                _marcar_pedidas(store, writes)
                _comprobar_prueba(store, writes)
            docs = store.batch(writes)
            _apuntar_creadas(store, manos)
            _imprimir(docs)
            _decir(avisos if isinstance(writes, list) else [])
        elif a == "recordar":
            sesion = store.get("sessions", os.environ.get("BANDEJA_SESSION") or "")
            scope = args.proyecto
            if scope is None:
                scope = str((sesion["data"].get("scope") if sesion else "") or "")
            tid, datos = recordatorios.nuevo(
                store,
                titulo=args.titulo,
                cuando=args.cuando,
                detalle=args.detalle,
                scope=scope,
                pregunta=args.pregunta,
                opciones=args.opcion,
                recomendada=args.recomendada,
            )
            _comprobar([("tasks", tid)], escribe=True)
            manos = _comprobar_manos(
                store, [{"op": "set", "collection": "tasks", "doc_id": tid, "data": datos}]
            )
            doc = store.set("tasks", tid, datos, None)
            _apuntar_creadas(store, manos)
            _imprimir(doc)
        elif a == "importar":
            if _automatica(store):
                raise ValueError(i18n.t("importar no vale desde una tarea automática"))
            _comprobar_importar(store, args.dir)
            _imprimir({"importados": importar(store, args.dir), "huella": huella(store)})
        elif a == "volcar":
            _imprimir({"volcados": volcar(store, args.out_dir), "huella": huella(store)})
        elif a == "github":
            if not github:
                raise ValueError("aquí el GitHub de las tareas lo lee otro proceso")
            _imprimir(_github(store))
        elif a == "huella":
            _imprimir({"huella": huella(store)})
    except VersionConflict as exc:
        print(json.dumps({"error": "version", "current": exc.current}), file=sys.stderr)
        return CONFLICTO
    except (ValueError, KeyError, OSError) as exc:  # JSONDecodeError es ValueError
        print(
            json.dumps({"error": "invalido", "detalle": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return INVALIDO
    return 0
