"""`bandeja init|doctor|serve|try|usuario|movil|tablero|gpu|plugin|coste|consumo`: instala,
arranca y comprueba."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import getpass
import inspect
import json
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bandeja import (
    __version__,
    actualizacion,
    cli_tablero,
    consumo_cli,
    coste,
    i18n,
    objetivos_cli,
    plugins_cli,
    proyectos,
    turno_gpu,
    versiones_web,
)

if TYPE_CHECKING:
    from bandeja.acceso import Acceso
    from bandeja.config import Config
    from bandeja.desde_movil import Preparado
    from bandeja.extensiones import Extension
    from bandeja.movil import Movil

PASSWORD_MIN = 12
WEB = Path(__file__).resolve().parent / "web"


def _parser() -> argparse.ArgumentParser:
    orden = "scrollbuilder" if Path(sys.argv[0]).stem == "scrollbuilder" else "bandeja"
    en = i18n.idioma() == "en"
    ap = argparse.ArgumentParser(
        prog=orden, description=_t("Scroll Builder: chats con Claude Code y tablero")
    )
    ap.add_argument("--config", type=Path, help=_t("Por defecto, ~/.config/bandeja/config.toml"))
    ap.add_argument("--version", action="version", version=f"bandeja {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    se = sub.add_parser("serve", help=_t("Arranca la API, la web y el planificador"))
    se.add_argument("--port", type=int, help=_t("Por defecto, el de la config (8790)"))
    us = sub.add_parser("usuario", help=_t("Crea o cambia el usuario y la contraseña de la web"))
    us.add_argument("nombre", metavar="name" if en else None)
    us.add_argument(
        "--password-stdin",
        action="store_true",
        help=_t("Lee la contraseña (una línea) de la entrada estándar, para scripts y agentes"),
    )
    ini = sub.add_parser(
        "init",
        help=_t(
            "Instala Scroll Builder: comprueba claude, crea config y usuario, arranque automático"
        ),
    )
    ini.add_argument(
        "--usuario",
        help=_t(
            "Usuario de la web (por defecto, el del sistema; con --no-interactivo, obligatorio)"
        ),
        metavar="NAME" if en else None,
    )
    ini.add_argument(
        "--password-stdin", action="store_true", help=_t("Lee la contraseña de la entrada estándar")
    )
    ini.add_argument(
        "--no-interactivo", action="store_true", help=_t("No pregunta nada: lo que falte, error")
    )
    ayuda = _t("No instala el arranque automático")
    ini.add_argument("--no-servicio", action="store_true", help=ayuda)
    ini.add_argument("--no-abrir", action="store_true", help=_t("No abre el navegador"))
    ini.add_argument(
        "--desde-movil",
        metavar="CODE" if en else "CODIGO",
        help=_t("Lo que preparaste en el móvil (usuario, idioma y proyectos; nunca contraseñas)"),
    )
    vi = sub.add_parser(
        "vincular", help=_t("Vincula este equipo a tu cuenta (lo usa el instalador)")
    )
    vi.add_argument("--cancelable", action="store_true", help=argparse.SUPPRESS)
    doc = sub.add_parser("doctor", help=_t("Dice qué falla y cómo arreglarlo"))
    doc.add_argument(
        "--servicio",
        action="store_true",
        help=_t("Falla (en vez de avisar) si no hay arranque automático"),
    )
    doc.add_argument(
        "--informe",
        action="store_true",
        help=_t(
            "Salida para pegar en una incidencia: sin rutas personales, usuarios, correos, "
            "tokens ni nombre del equipo"
        ),
    )
    pr = sub.add_parser(
        "try",
        help=i18n.t(
            "Pruébalo una vez sin instalar nada: todo va a una carpeta temporal que se borra"
        ),
    )
    pr.add_argument("--port", type=int, help=i18n.t("Por defecto, uno libre"))
    pr.add_argument("--no-abrir", action="store_true", help=i18n.t("No abre el navegador"))
    pr.add_argument("--servir", action="store_true", help=argparse.SUPPRESS)
    mo = sub.add_parser(
        "movil", help=i18n.t("Enseña un QR para conectar un móvil (pide tu contraseña)")
    )
    mo.add_argument("--port", type=int, help=i18n.t("Por defecto, el de la config (8790)"))
    cli_tablero.registrar(sub)
    objetivos_cli.registrar(sub)
    sub.add_parser("proyectos", help=i18n.t("El id y el nombre de tus proyectos, en JSON"))
    en_ = sub.add_parser(
        "encargos", help=i18n.t("Cuánto de lo pedido en un chat quedó apuntado (solo recuentos)")
    )
    en_.add_argument("--dias", type=int, default=7)
    en_.add_argument("--json", action="store_true")
    coste.registrar(sub)
    consumo_cli.registrar(sub)
    versiones_web.registrar(sub)
    plugins_cli.registrar(sub)
    turno_gpu.registrar(sub)
    co = sub.add_parser("cola", help=i18n.t("La cola de publicación (la enciendes en la app)"))
    co.add_argument(
        "accion", choices=["estado", "pasada", "version", "version-activar", "version-desactivar"]
    )
    co.add_argument("proyecto", nargs="?")
    ac = sub.add_parser("actualizar", help=i18n.t("Actualizarse sola (Linux y WSL)"))
    ac.add_argument(
        "accion",
        nargs="?",
        default="estado",
        choices=[
            "estado",
            "activar",
            "desactivar",
            "soltar",
            "canal",
            "reintentar",
            "pasada",
            "mac",
        ],
    )
    ac.add_argument("valor", nargs="?", choices=(*actualizacion.CANALES, "si", "no"))
    return ap


def _t(texto: str, *huecos: object) -> str:
    return i18n.t(texto).format(*huecos)


def _error(texto: str) -> int:
    print(f"error: {texto}", file=sys.stderr)
    return 2


def _leer_password_stdin() -> str:
    return sys.stdin.readline().rstrip("\r\n")


def _pedir_password() -> str:
    """Pide la contraseña dos veces por terminal y repite hasta que valga."""
    print(_t("Contraseña de la web: {0} caracteres o más (no se ve al escribirla).", PASSWORD_MIN))
    while True:
        uno = getpass.getpass(_t("Contraseña: "))
        if len(uno) < PASSWORD_MIN:
            print(_t("Es corta: necesita al menos {0} caracteres. Otra vez.", PASSWORD_MIN))
        elif getpass.getpass(_t("Repítela: ")) != uno:
            print(_t("No coinciden. Otra vez."))
        else:
            return uno


def _pedir_usuario(usuario: str | None, password: str | None) -> tuple[str, str]:
    if not usuario:
        propio = getpass.getuser()
        usuario = input(_t("Usuario de la web [{0}]: ", propio)).strip() or propio
    return usuario, password or _pedir_password()


def _interrumpido() -> int:
    print(_t("\nCancelado: no se ha creado el usuario."), file=sys.stderr)
    return 130


def _usuario(args: argparse.Namespace, auth_path: Path) -> int:
    from bandeja.auth import crear_usuario

    if args.password_stdin:
        uno = _leer_password_stdin()  # una sola línea: quien la pasa ya la tiene confirmada
        if len(uno) < PASSWORD_MIN:
            return _error(_t("la contraseña necesita al menos {0} caracteres", PASSWORD_MIN))
    else:
        try:
            uno = _pedir_password()
        except (KeyboardInterrupt, EOFError):
            return _interrumpido()
    crear_usuario(auth_path, args.nombre, uno)
    print(json.dumps({"usuario": args.nombre, "auth": str(auth_path)}))
    return 0


def _confirmar_proyectos(movil: Preparado) -> bool:
    print(_t("Del móvil: {0}.", ", ".join(movil.proyectos)))
    if movil.idea:
        print(f"  {movil.proyectos[0]}: {movil.idea}")
    r = input(_t("¿Creo sus carpetas en ~/scrollbuilder? Claude podrá trabajar en ellas [S/n]: "))
    return r.strip().lower() in ("", "s", "si", "sí", "y", "yes")


def _init(args: argparse.Namespace) -> int:
    from bandeja import desde_movil, instalar
    from bandeja.config import ruta_config

    _claude_al_alcance()
    ruta = (args.config or ruta_config()).expanduser().resolve()
    instalar.fijar_idioma(ruta)
    usuario: str | None = args.usuario
    password: str | None = _leer_password_stdin() if args.password_stdin else None
    movil = None
    if args.desde_movil:
        try:
            movil = desde_movil.leer(args.desde_movil)
        except ValueError as e:
            return _error(_t(str(e)))
        usuario = usuario or movil.usuario
        instalar.fijar_idioma(ruta, movil)
    if password is not None and len(password) < PASSWORD_MIN:
        return _error(_t("la contraseña necesita al menos {0} caracteres", PASSWORD_MIN))
    existe = False
    if ruta.is_file():
        cfg = instalar.comprobar_config(ruta)[1]
        # Config rota: no se pregunta nada; `init` dice qué le pasa y cómo arreglarlo.
        existe = cfg is None or cfg.auth_path.is_file()
    pedir = None
    nombre = instalar._marca("nombre", "name")
    if not existe and (usuario is None or password is None):
        if args.no_interactivo:
            return _error(_t("sin usuario: pasa `--usuario {0}` y `--password-stdin`", nombre))
        if not sys.stdin.isatty():
            return _error(_t("sin terminal: pasa `--usuario {0}` y `--password-stdin`", nombre))
        pedir = _pedir_usuario  # se pregunta después de comprobar los requisitos
    try:
        return instalar.init(
            args.config,
            usuario=usuario,
            password=password,
            servicio=not args.no_servicio,
            abrir=not args.no_abrir and not args.no_interactivo,
            pedir=pedir,
            movil=movil,
            confirmar=(lambda: _confirmar_proyectos(movil)) if movil and pedir else None,
        )
    except (KeyboardInterrupt, EOFError):
        return _interrumpido()


def systemd_disponible() -> bool:
    """¿Puede cada run ir en su propio scope de systemd? Se prueba una vez al arrancar."""
    if shutil.which("systemd-run") is None:
        return False
    try:
        r = subprocess.run(
            ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", "true"],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


async def _llamar(fn: Any, *args: Any) -> None:
    if fn is None:
        return
    r = fn(*args)
    if inspect.isawaitable(r):
        await r


TELEMETRIA_CADA_S = 900
CONSUMO_CADA_S = 3600
CONSUMO_SIN_ACCESO_S = 24 * 3600


def _telemetria_arranque(tel: Any) -> None:
    with contextlib.suppress(Exception):  # nunca impide arrancar
        tel.al_arrancar()


async def _bucle_telemetria(tel: Any) -> None:
    """Cada 15 min manda lo apuntado si la persona la activó (si no, no hace nada)."""
    while True:
        with contextlib.suppress(Exception):
            await asyncio.to_thread(tel.enviar)
        await asyncio.sleep(TELEMETRIA_CADA_S)


async def _bucle_consumo(cuentas: Any, push: Any) -> None:
    """Cada hora, con la cuenta vinculada: avisa al móvil si el acceso por la web del servicio se
    acerca a su tope diario. Si el servicio dice que no es para esta cuenta, vuelve a preguntar al
    día siguiente: puede encenderse (o vincularse otra cuenta) sin reiniciar."""
    espera = CONSUMO_CADA_S
    while True:
        await asyncio.sleep(espera)
        espera = CONSUMO_CADA_S
        with contextlib.suppress(Exception):  # sin red o sin servicio: a la hora siguiente
            if not await asyncio.to_thread(cuentas.avisar_consumo, push.avisar):
                espera = CONSUMO_SIN_ACCESO_S


def _serve(args: argparse.Namespace) -> int:
    from bandeja.config import cargar_config, ruta_config

    cfg = cargar_config(args.config)
    ruta = (args.config or ruta_config()).expanduser().resolve()
    return servir(cfg, puerto=args.port, config_ruta=ruta)


def _cola(args: argparse.Namespace) -> int:
    """`pasada` la llama el temporizador; no hay orden para pedir ni aprobar desde la terminal:
    el autor y el revisor salen de la conversación."""
    from bandeja import cola_servicio, cola_version
    from bandeja.cola import Cola
    from bandeja.config import cargar_config, ruta_config
    from bandeja.store import Store

    cfg = cargar_config(args.config)
    i18n.fijar(cfg.idioma)
    logging.basicConfig(level="INFO", format="%(name)s %(message)s")
    c = Cola(cfg, Store(cfg.store_path))
    proyectos_ = [args.proyecto] if args.proyecto else c.encendidos()
    if args.accion.startswith("version-"):
        if not args.proyecto:
            return _error(i18n.t("di de qué proyecto"))
        if args.accion == "version-desactivar":
            cola_servicio.desactivar_version(args.proyecto)
        else:
            ruta = (args.config or ruta_config()).expanduser().resolve()
            if motivo := cola_servicio.activar_version(args.proyecto, ruta):
                return _error(motivo)
        return 0
    for pid in proyectos_:
        if args.accion == "version":
            print(f"{pid}: {cola_version.publicar(c, pid)}")
            continue
        if args.accion == "pasada":
            print(f"{pid}: {c.pasada(pid)}")
            continue
        e = c.estado(pid)
        como = "la cola está encendida" if e["encendida"] else "la cola está apagada"
        print(f"{pid}: {_t(como)} {e['aviso']}".rstrip())
        for x in e["cambios"]:
            print(f"  {x['sha'][:9]} {x['estado']} · {x['titulo']} {x['motivo']}".rstrip())
    return 0


def _actualizar(args: argparse.Namespace) -> int:
    from bandeja import actualizador, instalar
    from bandeja.config import cargar_config, ruta_config

    # El que pone el servicio manda: es el que corre y el que hay que probar.
    config = args.config or actualizacion.config_del_servicio()
    ruta = (config or ruta_config()).expanduser().resolve()
    cfg = cargar_config(ruta)
    i18n.fijar(cfg.idioma)
    if args.accion == "pasada":
        logging.basicConfig(level="INFO", format="%(name)s %(message)s")
        print(actualizador.pasada(cfg, ruta if ruta.is_file() else None, __version__))
        return 0
    if args.accion == "canal":
        if args.valor not in actualizacion.CANALES:
            return _error("publicadas | main")
        actualizacion.guardar_estado(canal=args.valor, malas=None, probada=None)
    elif args.accion == "mac":
        if args.valor not in ("si", "no"):
            return _error("si | no")
        if args.valor == "no" and actualizacion.leer_estado().get("consentimiento") == "si":
            # Antes de apagar el ajuste, que es cuando aún ve el servicio.
            actualizacion.decidir(False, instalar.ejecutar)
        actualizacion.guardar_estado(en_mac=True if args.valor == "si" else None)
    elif args.accion in ("activar", "desactivar"):
        if motivo := actualizacion.decidir(args.accion == "activar", instalar.ejecutar):
            return _error(i18n.t(motivo))
    elif args.accion == "soltar":
        actualizacion.soltar(instalar.ejecutar)
    elif args.accion == "reintentar":
        actualizacion.guardar_estado(malas=None, probada=None)
    print(
        json.dumps(
            actualizacion.resumen(__version__, instalar.ejecutar), indent=1, ensure_ascii=False
        )
    )
    return 0


def _claude_al_alcance() -> None:
    """Recién instalados, `claude` y `uv` pueden no estar aún en el PATH de la terminal: sin esto,
    `init` dice que faltan y en `serve` falla el primer mensaje. Misma carpeta que `install.sh`."""
    local = str(Path.home() / ".local" / "bin")
    if any(shutil.which(x) is None and shutil.which(x, path=local) for x in ("claude", "uv")):
        os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", os.defpath), local])


def servir(
    cfg: Config,
    *,
    extra: Sequence[Extension] = (),
    puerto: int | None = None,
    config_ruta: Path | None = None,
    clase_acceso: type[Acceso] | None = None,
    codigos_movil: Movil | None = None,
    nivel_log: str = "info",
) -> int:
    """Arranca la bandeja con una `Config` ya construida (sin leer TOML) y, además de las
    extensiones de la config, las de `extra` (las pasa a mano quien embebe la bandeja).
    `config_ruta` es el TOML del que salió `cfg`: sin él no se añaden proyectos desde la web."""
    import uvicorn

    _claude_al_alcance()

    from bandeja import acumulado, avisos_feed, errores, sesiones
    from bandeja.acceso import Acceso, SistemaReal
    from bandeja.app import crear_app, push_defecto
    from bandeja.auth import Auth
    from bandeja.cuentas import Cuentas
    from bandeja.extensiones import Nucleo, registro_de
    from bandeja.planificador import bucle
    from bandeja.runner import Runner
    from bandeja.store import Store
    from bandeja.telemetria import Telemetria
    from bandeja.titulos import Titulador
    from bandeja.uso import Sondeo
    from bandeja.visuales import Visuales
    from bandeja.webpush import bucle as bucle_push

    logging.basicConfig(level=nivel_log.upper(), format="%(asctime)s %(name)s %(message)s")
    if not cfg.auth_path.is_file():
        nombre = "<name>" if cfg.idioma == "en" else "<nombre>"
        falta = "no hay usuario ({0}); créalo con `bandeja usuario {1}`"
        return _error(_t(falta, cfg.auth_path, nombre))
    if cfg.terminal:
        from bandeja.terminal import extension as terminal

        extra = (*extra, terminal())
    registro = registro_de(cfg, extra)
    # La prueba del actualizador: datos de una copia y nada en marcha (ni planificador, ni runs,
    # ni avisos, ni telemetría).
    ensayo = os.environ.get(actualizacion.ENSAYO)
    if ensayo:
        cfg.data_dir, cfg.store_db = Path(ensayo), None
    cfg.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    store = Store(cfg.store_path)
    systemd = systemd_disponible()
    runner = Runner(store, cfg, systemd=systemd, registro=registro)
    sondeo = Sondeo(store, runner.claude_bin, cfg.leer_cuota)
    titulador = Titulador(store, runner.claude_bin)
    auth = Auth(cfg.auth_path)
    nucleo = Nucleo(store=store, cfg=cfg, runner=runner, registro=registro)
    cuentas = Cuentas(cfg.auth_path.parent, cfg.cuentas_url)
    tel = Telemetria(cfg.data_dir)  # Apagada hasta que la persona la activa
    nucleo.extra["sondeo_uso"] = (
        sondeo.lanzar
    )  # un solo sondeo del uso: el de `/api/uso` y el de las extensiones
    # Web Push; las extensiones pueden añadir avisos de una vez (`Extension.avisos_push`).
    ficha_de = Visuales(cfg.visuales, ()).ficha
    push = push_defecto(
        cfg,
        extras=lambda st, ahora: registro.avisos_push(nucleo, st, ahora),
        feed=lambda st, ahora: avisos_feed.cartas(st, registro, ahora, ficha_de),
    )
    nucleo.extra["push"] = push  # el planificador avisa si el respaldo falla seguido

    @contextlib.asynccontextmanager
    async def lifespan(_app: Any) -> AsyncIterator[None]:
        log = logging.getLogger("bandeja")
        if ensayo:
            yield
            return
        with contextlib.suppress(Exception):  # sin ponerse al día, pero arranca
            await asyncio.to_thread(actualizacion.al_arrancar)
        # El oído de la voz se carga ya y se queda cargado: la primera llamada o dictado del día no
        # espera al modelo. En un hilo, para no retrasar el arranque; si falla, carga al primer uso.
        for nombre in ("precargar_voz", "precargar_modelos"):
            precargar = getattr(_app.state, nombre, None)
            if callable(precargar):
                asyncio.get_running_loop().run_in_executor(None, precargar)
        if not systemd:
            log.warning("sin systemd-run: un reinicio de Scroll Builder cortará los runs en marcha")
        try:
            recalculados = acumulado.migrar(store, cfg.data_dir)  # Una vez, los de antes
            if recalculados:
                log.info("tokens recalculados en %d runs antiguos", recalculados)
        except Exception:  # corregir cifras viejas nunca vale más que arrancar
            log.exception("tokens antiguos sin recalcular; se reintenta al próximo arranque")
        log.info("runs tras el reinicio: %s", await runner.recover())
        rellenadas = runner.rellenar_actividad()  # Una vez, las de antes
        if rellenadas:
            log.info(_t("último mensaje rellenado en %d conversaciones"), rellenadas)
        migradas = sesiones.migrar(store)  # Una vez, las de antes
        if migradas:
            log.info(_t("automáticas y vistas migradas en %d conversaciones"), migradas)
        for e in registro.extensiones:
            await _llamar(e.al_arrancar, nucleo)
        tarea = asyncio.create_task(bucle(nucleo))
        avisos = asyncio.create_task(bucle_push(push, store))  # Con el móvil bloqueado
        await asyncio.to_thread(_telemetria_arranque, tel)
        envios = asyncio.create_task(_bucle_telemetria(tel))
        consumo = asyncio.create_task(_bucle_consumo(cuentas, push))
        crear = asyncio.create_task(_app.state.creador.bucle())
        # Los errores que nadie cuenta: solo dónde y de qué tipo, y solo con el sí (`errores.py`).
        errores.marcar_extensiones(registro.extensiones)
        quitar_errores = errores.instalar(tel.error)
        try:
            yield
        finally:
            quitar_errores()
            tarea.cancel()
            avisos.cancel()
            envios.cancel()
            consumo.cancel()
            crear.cancel()
            for e in registro.extensiones:
                with contextlib.suppress(Exception):
                    await _llamar(e.al_parar, nucleo)

    datos = json.loads(cfg.auth_path.read_text(encoding="utf-8"))
    app = crear_app(
        store,
        runner,
        auth,
        cfg,
        static_dir=WEB,
        cuentas=cuentas,
        usuario=str(datos["usuario"]),
        lifespan=lifespan,
        sondeo_uso=sondeo.lanzar,
        titulador=titulador,
        registro=registro,
        push=push,
        acceso=(clase_acceso or Acceso)(cfg.auth_path.parent, puerto or cfg.port, SistemaReal()),
        codigos_movil=codigos_movil,
        telemetria=tel,
        config_ruta=config_ruta,
    )
    uvicorn.run(
        app,
        host="127.0.0.1",  # solo local: desde fuera se entra por Tailscale o un túnel
        port=puerto or cfg.port,
        proxy_headers=False,
        log_level=nivel_log,
        timeout_graceful_shutdown=5,  # un chat abierto (SSE) no retrasa el apagado
    )
    return 0


def _fijar_idioma(argv: Sequence[str]) -> None:
    """Antes de montar el `argparse`: la ayuda y los mensajes salen en el idioma de la
    instalación. Sin config solo se decide para la ayuda (`init` y `doctor` lo hacen ellos)."""
    from bandeja.config import ruta_config

    previo = argparse.ArgumentParser(add_help=False)
    previo.add_argument("--config", type=Path)
    ruta = (previo.parse_known_args(argv)[0].config or ruta_config()).expanduser().resolve()
    if ruta.exists() or not argv or {"-h", "--help"} & set(argv):
        from bandeja import instalar

        instalar.fijar_idioma(ruta)


def main(argv: Sequence[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    _fijar_idioma(argv)
    args = _parser().parse_args(argv)
    if args.config:  # `bandeja tablero` y los runs leen la misma config
        os.environ["BANDEJA_CONFIG"] = str(args.config.expanduser().resolve())
    if args.cmd == "tablero":
        return cli_tablero.main(args)
    if args.cmd == "cola":
        return _cola(args)
    if args.cmd == "actualizar":
        return _actualizar(args)
    if args.cmd == "gpu":
        from bandeja.config import cargar_config
        from bandeja.store import Store

        with contextlib.suppress(Exception):  # el turno no depende de la config: solo su idioma
            i18n.fijar(cargar_config(args.config).idioma)
        return turno_gpu.main(args, Store(cli_tablero.db_path()))
    if args.cmd == "objetivos":
        return objetivos_cli.main(args, proyectos=proyectos.del_tablero)
    if args.cmd == "proyectos":
        return proyectos.orden()
    if args.cmd == "encargos":
        from bandeja import encargos
        from bandeja.config import cargar_config
        from bandeja.store import Store

        i18n.fijar(cargar_config(args.config).idioma)
        _claude_al_alcance()
        return encargos.main(args, Store(cli_tablero.db_path()), "claude")
    if args.cmd == "coste":
        from bandeja.config import cargar_config

        with contextlib.suppress(Exception):  # medir no depende de la config: solo su idioma
            i18n.fijar(cargar_config(args.config).idioma)
        return coste.main(args)
    if args.cmd == "consumo":
        from bandeja.config import cargar_config

        cfg = cargar_config(args.config)
        i18n.fijar(cfg.idioma)
        return consumo_cli.main(args, cfg)
    if args.cmd == "versiones":
        from bandeja.config import cargar_config

        cfg = cargar_config(args.config)
        i18n.fijar(cfg.idioma)
        return versiones_web.main(args, cfg)
    if args.cmd == "plugin":
        from bandeja.config import cargar_config

        return plugins_cli.main(args, cargar_config(args.config).data_dir)
    if args.cmd == "init":
        return _init(args)
    if args.cmd == "try":
        from bandeja import prueba

        if args.servir:
            return prueba.servir_prueba(args.port, abrir=not args.no_abrir)
        if args.config:
            return _error("`try` uses its own temporary config: remove --config")
        _claude_al_alcance()
        return prueba.probar(args.port, abrir=not args.no_abrir)
    if args.cmd == "vincular":
        from bandeja import instalar, vincular
        from bandeja.config import Config, cargar_config, ruta_config
        from bandeja.cuentas import Cuentas, nombre_equipo

        ruta = (args.config or ruta_config()).expanduser().resolve()
        instalar.fijar_idioma(ruta)
        if ruta.is_file():
            cfg = cargar_config(args.config)
        else:  # el puerto que elegirá `init`: el de siempre puede tenerlo otro programa
            cfg = Config(port=instalar.puerto_para_instalar(ruta)[0])
        cuentas = Cuentas(cfg.auth_path.parent, cfg.cuentas_url)
        ok = vincular.vincular(cuentas, cfg.port, nombre_equipo(), cancelable=args.cancelable)
        return 0 if ok else 1
    if args.cmd == "doctor":
        from bandeja import instalar

        return instalar.doctor(args.config, servicio_exigido=args.servicio, informe=args.informe)
    if args.cmd == "movil":
        from bandeja import movil_cli
        from bandeja.config import cargar_config

        return movil_cli.main(cargar_config(args.config), args.port)
    if args.cmd == "usuario":
        from bandeja import instalar
        from bandeja.config import cargar_config, ruta_config

        instalar.fijar_idioma((args.config or ruta_config()).expanduser().resolve())
        return _usuario(args, cargar_config(args.config).auth_path)
    return _serve(args)


if __name__ == "__main__":
    raise SystemExit(main())
