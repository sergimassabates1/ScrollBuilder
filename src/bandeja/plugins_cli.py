"""`bandeja plugin …` (nuevo, comprobar, instalar, lista, quitar, publicar, entregar, medio, datos).

Instalar desde una carpeta solo se hace aquí. Publicar pide una terminal de verdad y que la
persona escriba el nombre del repo: un agente no puede confirmarlo por ella. Usar las skills de un
plugin en las tareas automáticas no se enciende por aquí, solo en la web.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import i18n, plugins_publicar
from bandeja.plugins import (
    DATOS_MAX,
    INDICE,
    MANIFIESTO,
    PUBLICABLES,
    ErrorPlugin,
    Plugins,
    carpeta_propia,
    consejos,
    fichero_en_idioma,
    leer_plugin,
    pagina_en_idioma,
    valida_id,
    validar,
)

PLANTILLA = Path(__file__).resolve().parent / "plantilla_plugin"


def registrar(sub: Any) -> None:
    t = i18n.t
    en_ = i18n.idioma() == "en"
    # Los nombres de los argumentos salen en la ayuda: en inglés llevan el suyo.
    ap = sub.add_parser("plugin", help=t("Crea, instala y publica plugins de la web"))
    cmds = ap.add_subparsers(dest="plugin_cmd", required=True)

    def arg(p: argparse.ArgumentParser, nombre: str, ingles: str, **kw: Any) -> None:
        if en_:
            kw["metavar"] = ingles
        p.add_argument(nombre, **kw)

    nu = cmds.add_parser("nuevo", help=t("Crea un plugin que ya funciona y lo instala"))
    nu.add_argument("id", help=t("Minúsculas, cifras y «-»"))
    nu.add_argument(
        "--carpeta",
        type=Path,
        help=t("Dónde crearlo (por defecto, ~/scrollbuilder-plugins/<id>)"),
        metavar="FOLDER" if en_ else None,
    )
    co = cmds.add_parser("comprobar", help=t("Dice si una carpeta es un plugin válido"))
    arg(co, "carpeta", "folder", type=Path, nargs="?", default=Path(), help=t("Carpeta o id"))
    ins = cmds.add_parser("instalar", help=t("Desde GitHub (persona/repo) o desde una carpeta"))
    arg(ins, "origen", "source")
    cmds.add_parser("lista", help=t("Los instalados"))
    qu = cmds.add_parser("quitar", help=t("Desinstala un plugin (no toca tu carpeta)"))
    qu.add_argument("id")
    qu.add_argument("--borrar-datos", action="store_true", help=t("Borra también lo que guardó"))
    en = cmds.add_parser("entregar", help=t("Deja un resultado (JSON) para un plugin instalado"))
    en.add_argument("id")
    arg(en, "fichero", "file", type=Path)
    me = cmds.add_parser("medio", help=t("Deja vídeos o imágenes para un plugin instalado"))
    me.add_argument("id")
    arg(me, "ficheros", "files", nargs="+", help=t("Rutas (con --quitar, nombres)"))
    me.add_argument("--quitar", action="store_true", help=t("Los borra del plugin"))
    da = cmds.add_parser("datos", help=t("Enseña (JSON) lo guardado y lo entregado"))
    da.add_argument("id")
    pu = cmds.add_parser("publicar", help=t("Lo sube a tu cuenta de GitHub (público por defecto)"))
    arg(pu, "carpeta", "folder", type=Path, nargs="?", default=Path(), help=t("Carpeta o id"))
    pu.add_argument("--privado", action="store_true", help=t("Repo privado, fuera del catálogo"))


def nuevo(plugins: Plugins, id_: str, carpeta: Path | None) -> Path:
    valida_id(id_)
    destino = (carpeta or carpeta_propia() / id_).expanduser().resolve()
    if destino.exists() and (not destino.is_dir() or any(destino.iterdir())):
        llena = i18n.t("{0} ya existe y no está vacía").format(destino)
        raise ErrorPlugin(409, "existe", llena)
    previo = plugins.registro().get(id_)
    if previo is not None and previo["origen"].get("ruta") != str(destino):
        ocupado = i18n.t("ya tienes un plugin «{0}» instalado: usa otro id").format(id_)
        raise ErrorPlugin(409, "id_ocupado", ocupado)
    destino.mkdir(parents=True, exist_ok=True)
    nombre = id_.replace("-", " ").strip().capitalize() or id_
    cambios = {"__ID__": id_, "__NOMBRE__": nombre, "__ANIO__": str(datetime.now(UTC).year)}
    for origen in sorted(PLANTILLA.iterdir()):
        if origen.stem.endswith(".en"):  # el inglés de otro fichero: va con su nombre
            continue
        texto = fichero_en_idioma(origen).read_text(encoding="utf-8")
        if origen.name == INDICE:
            texto = pagina_en_idioma(texto, origen.parent)
        for marca, valor in cambios.items():
            texto = texto.replace(marca, valor)
        with open(destino / origen.name, "x", encoding="utf-8") as f:
            f.write(texto)
    plugins.instalar_carpeta(destino)
    return destino


def _permisos(visto: dict[str, Any]) -> None:
    if not visto["permisos"]:
        print(i18n.t("No pide ningún permiso."))
        return
    print(i18n.t("Podrá:"))
    for p in visto["permisos"]:
        nuevo_ = " " + i18n.t("(nuevo)") if p["id"] in visto["permisos_nuevos"] else ""
        print(f"  - {p['texto']}{nuevo_}")
        for linea in p.get("detalle", []):
            print(f"      {linea}")
    for s in visto["skills"]:
        print(f"\n--- skill /p-{visto['manifiesto']['id']}:{s['nombre']}: {s['descripcion']}")
        print(s["texto"])
        print("---")


def _confirma_skills() -> bool:
    """Un agente no puede darse a sí mismo las instrucciones de un desconocido."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    try:
        dicho = input(i18n.t("Escribe «sí» si las has leído y te fías: "))
        return dicho.strip().lower() in ("sí", "si", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


def _instalar(plugins: Plugins, origen: str) -> None:
    carpeta = Path(origen).expanduser()
    if (carpeta / MANIFIESTO).is_file():
        visto = plugins.mirar_carpeta(carpeta)
        _permisos(visto)
        m = plugins.instalar_carpeta(carpeta)
    else:
        visto = plugins.mirar(origen)
        repo = visto["origen"].get("repo")
        procede = (
            i18n.t("{0} · nadie lo revisa").format(repo)
            if repo
            else i18n.t("viene con Scroll Builder")
        )
        print(f"{visto['manifiesto']['nombre']} · {procede}")
        _permisos(visto)
        ordena = visto["skills"] or any(
            x["id"] == "espacio.instrucciones" for x in visto["permisos"]
        )
        if ordena and repo and not _confirma_skills():
            raise ErrorPlugin(
                422,
                "sin_confirmar",
                i18n.t(
                    "no se ha instalado: trae instrucciones para Claude y las acepta una "
                    "persona, en una terminal o en la web («Plugins»)"
                ),
            )
        m = plugins.instalar(repo or origen, visto["commit"], [p["id"] for p in visto["permisos"]])
    hecho = i18n.t("Instalado «{0}» {1}. Ábrelo en la web: «Más» → «Plugins».")
    print(hecho.format(m.id, m.version))
    if plugins.registro()[m.id].get("automaticas_apagada"):
        print(i18n.t("Han cambiado sus instrucciones: ya no se usan en las tareas automáticas."))


def _carpeta(plugins: Plugins, dicho: Path) -> Path:
    """La carpeta que se dijo, o la de un plugin instalado desde carpeta si se dio su id."""
    carpeta = dicho.expanduser()
    if not (carpeta / MANIFIESTO).is_file():
        previo = plugins.registro().get(str(dicho))
        if previo is not None and previo["origen"]["tipo"] == "carpeta":
            return Path(previo["origen"]["ruta"])
    return carpeta


def _publicar(carpeta: Path, privado: bool, gh: plugins_publicar.Gh) -> int:
    # Sin terminal no hay persona que confirme: ni se mira la cuenta.
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(
            i18n.t(
                "error: publicar lo confirma una persona en una terminal (o desde la web, "
                "«Plugins» → «Publicar»)"
            ),
            file=sys.stderr,
        )
        return 2
    p = plugins_publicar.preparar(carpeta, privado, gh)
    visibilidad = i18n.t("PRIVADO" if p.privado else "PÚBLICO")
    ficha = i18n.t("Cuenta: {0}\nRepo:   {1} ({2})\nFicheros:")
    print(ficha.format(p.cuenta, p.repo, visibilidad))
    for nombre, crudo in p.ficheros.items():
        print(f"  - {nombre} ({len(crudo)} bytes)")
    if p.problemas:
        no = i18n.t("No se publica:")
        print(no, *(f"  - {x}" for x in p.problemas), sep="\n", file=sys.stderr)
        return 1
    if not p.privado:
        print(i18n.t("Lo verá cualquiera y puede copiarse: no se podrá retirar del todo."))
    try:
        escrito = input(i18n.t("Escribe «{0}» para publicar: ").format(p.repo)).strip()
    except (EOFError, KeyboardInterrupt):
        escrito = ""
    if escrito != p.repo:
        print(i18n.t("Cancelado: no se ha publicado nada."), file=sys.stderr)
        return 1
    # Se vuelve a leer: se sube lo que sigue siendo igual a lo enseñado.
    ahora = plugins_publicar.preparar(carpeta, privado, gh)
    url = plugins_publicar.publicar(ahora, p.huella, gh)
    print(i18n.t("Publicado: {0}").format(url))
    return 0


def main(
    args: argparse.Namespace,
    datos: Path,
    *,
    plugins: Plugins | None = None,
    gh: plugins_publicar.Gh = plugins_publicar.ejecutar_gh,
) -> int:
    plugins = plugins or Plugins(datos)
    try:
        if args.plugin_cmd == "nuevo":
            destino = nuevo(plugins, args.id, args.carpeta)
            creado = i18n.t("Creado e instalado en {0}\nLee {1} para hacerlo tuyo.")
            print(creado.format(destino, destino / "GUIA.md"))
        elif args.plugin_cmd == "comprobar":
            carpeta = _carpeta(plugins, args.carpeta).resolve()
            m = validar(leer_plugin(carpeta))
            print(i18n.t("Válido: {0} {1} ({2}).").format(m.nombre, m.version, m.id))
            for x in plugins_publicar.revisar(leer_plugin(carpeta, PUBLICABLES)):
                print(i18n.t("aviso, así no se podrá publicar: {0}").format(x))
            for sk in sorted((carpeta / "skills").glob("*/SKILL.md")):
                if sk.parent.name not in m.skills:
                    falta = i18n.t("aviso: skills/{0} no está en «skills» del manifiesto")
                    print(falta.format(sk.parent.name))
            for x in consejos(m, leer_plugin(carpeta)):
                print(i18n.t("consejo: {0}").format(x))
        elif args.plugin_cmd == "instalar":
            _instalar(plugins, args.origen)
        elif args.plugin_cmd == "lista":
            for p in plugins.lista():
                origen = p["origen"].get("repo") or p["origen"].get("ruta") or i18n.t("incluido")
                nota = i18n.t(" · BLOQUEADO") if p["bloqueado"] else ""
                nota += f" · error: {p['error']}" if p["error"] else ""
                print(f"{p['id']}  {p['version']}  {origen}{nota}")
        elif args.plugin_cmd == "quitar":
            plugins.quitar(args.id, args.borrar_datos)
            print(i18n.t("Quitado «{0}».").format(args.id))
        elif args.plugin_cmd == "entregar":
            with open(args.fichero, "rb") as f:
                plugins.entregar(args.id, f.read(DATOS_MAX + 1))
            print(i18n.t("Entregado a «{0}».").format(args.id))
        elif args.plugin_cmd == "medio":
            for x in args.ficheros:
                if args.quitar:
                    plugins.quitar_medio(args.id, x)
                else:
                    plugins.poner_medio(args.id, Path(x))
            hechos = i18n.t("Quitados {0} ficheros." if args.quitar else "Dejados {0} ficheros.")
            print(hechos.format(len(args.ficheros)))
        elif args.plugin_cmd == "datos":
            print(json.dumps(plugins.datos(args.id), ensure_ascii=False, indent=1))
        else:
            return _publicar(_carpeta(plugins, args.carpeta), args.privado, gh)
    except ErrorPlugin as exc:
        print(f"error: {exc.detalle}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
