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

from bandeja import plugins_publicar
from bandeja.plugins import (
    DATOS_MAX,
    MANIFIESTO,
    PUBLICABLES,
    ErrorPlugin,
    Plugins,
    carpeta_propia,
    consejos,
    leer_plugin,
    valida_id,
    validar,
)

PLANTILLA = Path(__file__).resolve().parent / "plantilla_plugin"


def registrar(sub: Any) -> None:
    ap = sub.add_parser("plugin", help="Crea, instala y publica plugins de la web")
    cmds = ap.add_subparsers(dest="plugin_cmd", required=True)
    nu = cmds.add_parser("nuevo", help="Crea un plugin que ya funciona y lo instala")
    nu.add_argument("id", help="Minúsculas, cifras y «-»")
    nu.add_argument(
        "--carpeta", type=Path, help="Dónde crearlo (por defecto, ~/scrollbuilder-plugins/<id>)"
    )
    co = cmds.add_parser("comprobar", help="Dice si una carpeta es un plugin válido")
    co.add_argument("carpeta", type=Path, nargs="?", default=Path(), help="Carpeta o id")
    ins = cmds.add_parser("instalar", help="Desde GitHub (persona/repo) o desde una carpeta")
    ins.add_argument("origen")
    cmds.add_parser("lista", help="Los instalados")
    qu = cmds.add_parser("quitar", help="Desinstala un plugin (no toca tu carpeta)")
    qu.add_argument("id")
    qu.add_argument("--borrar-datos", action="store_true", help="Borra también lo que guardó")
    en = cmds.add_parser("entregar", help="Deja un resultado (JSON) para un plugin instalado")
    en.add_argument("id")
    en.add_argument("fichero", type=Path)
    me = cmds.add_parser("medio", help="Deja vídeos o imágenes para un plugin instalado")
    me.add_argument("id")
    me.add_argument("ficheros", nargs="+", help="Rutas (con --quitar, nombres)")
    me.add_argument("--quitar", action="store_true", help="Los borra del plugin")
    da = cmds.add_parser("datos", help="Enseña (JSON) lo guardado y lo entregado")
    da.add_argument("id")
    pu = cmds.add_parser("publicar", help="Lo sube a tu cuenta de GitHub (público por defecto)")
    pu.add_argument("carpeta", type=Path, nargs="?", default=Path(), help="Carpeta o id")
    pu.add_argument("--privado", action="store_true", help="Repo privado, fuera del catálogo")


def nuevo(plugins: Plugins, id_: str, carpeta: Path | None) -> Path:
    valida_id(id_)
    destino = (carpeta or carpeta_propia() / id_).expanduser().resolve()
    if destino.exists() and (not destino.is_dir() or any(destino.iterdir())):
        raise ErrorPlugin(409, "existe", f"{destino} ya existe y no está vacía")
    previo = plugins.registro().get(id_)
    if previo is not None and previo["origen"].get("ruta") != str(destino):
        raise ErrorPlugin(409, "id_ocupado", f"ya tienes un plugin «{id_}» instalado: usa otro id")
    destino.mkdir(parents=True, exist_ok=True)
    nombre = id_.replace("-", " ").strip().capitalize() or id_
    cambios = {"__ID__": id_, "__NOMBRE__": nombre, "__ANIO__": str(datetime.now(UTC).year)}
    for origen in sorted(PLANTILLA.iterdir()):
        texto = origen.read_text(encoding="utf-8")
        for marca, valor in cambios.items():
            texto = texto.replace(marca, valor)
        with open(destino / origen.name, "x", encoding="utf-8") as f:
            f.write(texto)
    plugins.instalar_carpeta(destino)
    return destino


def _permisos(visto: dict[str, Any]) -> None:
    if not visto["permisos"]:
        print("No pide ningún permiso.")
        return
    print("Podrá:")
    for p in visto["permisos"]:
        print(f"  - {p['texto']}" + (" (nuevo)" if p["id"] in visto["permisos_nuevos"] else ""))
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
        return input("Escribe «sí» si las has leído y te fías: ").strip().lower() in ("sí", "si")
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
        procede = f"{repo} · nadie lo revisa" if repo else "viene con Scroll Builder"
        print(f"{visto['manifiesto']['nombre']} · {procede}")
        _permisos(visto)
        ordena = visto["skills"] or any(
            x["id"] == "espacio.instrucciones" for x in visto["permisos"]
        )
        if ordena and repo and not _confirma_skills():
            raise ErrorPlugin(
                422,
                "sin_confirmar",
                "no se ha instalado: trae instrucciones para Claude y las acepta una "
                "persona, en una terminal o en la web («Plugins»)",
            )
        m = plugins.instalar(repo or origen, visto["commit"], [p["id"] for p in visto["permisos"]])
    print(f"Instalado «{m.id}» {m.version}. Ábrelo en la web: «Más» → «Plugins».")
    if plugins.registro()[m.id].get("automaticas_apagada"):
        print("Han cambiado sus instrucciones: ya no se usan en las tareas automáticas.")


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
            "error: publicar lo confirma una persona en una terminal (o desde la web, «Plugins» "
            "→ «Publicar»)",
            file=sys.stderr,
        )
        return 2
    p = plugins_publicar.preparar(carpeta, privado, gh)
    visibilidad = "PRIVADO" if p.privado else "PÚBLICO"
    print(f"Cuenta: {p.cuenta}\nRepo:   {p.repo} ({visibilidad})\nFicheros:")
    for nombre, crudo in p.ficheros.items():
        print(f"  - {nombre} ({len(crudo)} bytes)")
    if p.problemas:
        print("No se publica:", *(f"  - {x}" for x in p.problemas), sep="\n", file=sys.stderr)
        return 1
    if not p.privado:
        print("Lo verá cualquiera y puede copiarse: no se podrá retirar del todo.")
    try:
        escrito = input(f"Escribe «{p.repo}» para publicar: ").strip()
    except (EOFError, KeyboardInterrupt):
        escrito = ""
    if escrito != p.repo:
        print("Cancelado: no se ha publicado nada.", file=sys.stderr)
        return 1
    # Se vuelve a leer: se sube lo que sigue siendo igual a lo enseñado.
    ahora = plugins_publicar.preparar(carpeta, privado, gh)
    print(f"Publicado: {plugins_publicar.publicar(ahora, p.huella, gh)}")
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
            print(f"Creado e instalado en {destino}\nLee {destino / 'GUIA.md'} para hacerlo tuyo.")
        elif args.plugin_cmd == "comprobar":
            carpeta = _carpeta(plugins, args.carpeta).resolve()
            m = validar(leer_plugin(carpeta))
            print(f"Válido: {m.nombre} {m.version} ({m.id}).")
            for x in plugins_publicar.revisar(leer_plugin(carpeta, PUBLICABLES)):
                print(f"aviso, así no se podrá publicar: {x}")
            for sk in sorted((carpeta / "skills").glob("*/SKILL.md")):
                if sk.parent.name not in m.skills:
                    print(f"aviso: skills/{sk.parent.name} no está en «skills» del manifiesto")
            for x in consejos(m, leer_plugin(carpeta)):
                print(f"consejo: {x}")
        elif args.plugin_cmd == "instalar":
            _instalar(plugins, args.origen)
        elif args.plugin_cmd == "lista":
            for p in plugins.lista():
                origen = p["origen"].get("repo") or p["origen"].get("ruta") or "incluido"
                nota = " · BLOQUEADO" if p["bloqueado"] else ""
                nota += f" · error: {p['error']}" if p["error"] else ""
                print(f"{p['id']}  {p['version']}  {origen}{nota}")
        elif args.plugin_cmd == "quitar":
            plugins.quitar(args.id, args.borrar_datos)
            print(f"Quitado «{args.id}».")
        elif args.plugin_cmd == "entregar":
            with open(args.fichero, "rb") as f:
                plugins.entregar(args.id, f.read(DATOS_MAX + 1))
            print(f"Entregado a «{args.id}».")
        elif args.plugin_cmd == "medio":
            for x in args.ficheros:
                if args.quitar:
                    plugins.quitar_medio(args.id, x)
                else:
                    plugins.poner_medio(args.id, Path(x))
            print(f"{'Quitados' if args.quitar else 'Dejados'} {len(args.ficheros)} ficheros.")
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
