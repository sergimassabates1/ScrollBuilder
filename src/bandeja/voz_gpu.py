"""El dictado manda en la GPU.

**Qué pasaba.** La GPU del PC es una sola y la comparten el oído del dictado (Whisper/Parakeet en
Vulkan) con los trabajos del usuario (entrenos, demos, pruebas… en ROCm). Cuando otro proceso la
tiene al 100 %, las órdenes del oído hacen cola detrás de las suyas: una pasada que tarda 0,2 s pasa
a 2-5 s (medido: con un trabajo ROCm de fondo, el p90 del retraso del texto en catalán
pasa de 0,9-1,0 s a 3,9 s, y el oído se queda en `dma_fence_default_wait`, esperando a la GPU). No
es la CPU, ni la memoria, ni los hilos: la carga y la presión de memoria ya estaban descartadas
y de disco no se movía durante los bloqueos.

**Qué se hace.** Si una pasada lleva `SOSPECHA_S` sin contestar y la GPU está ocupada al
`OCUPADA_PCT` % o más, se congelan (`SIGSTOP`) los demás procesos que tienen la GPU abierta y que no
son servicios ni el escritorio. Las órdenes que ya habían mandado se acaban en milisegundos y el
oído tiene la GPU para él; al dejar de dictar (o a los `LEASE_S` s sin pasadas, o a los `MAXIMO_S` s
seguidos) se descongelan (`SIGCONT`) y siguen donde estaban. Con la GPU libre, o sin nadie a quien
congelar, no se hace nada. **Está apagado por defecto** (`BANDEJA_OIDO_CEDER_GPU=on` lo enciende):
hasta ahora el turno de GPU del tablero no se le quita a nadie, y esto lo hace con quien lo tiene.

**Que nada se quede parado.**
1. Un hilo descongela al vencer el plazo.
2. `atexit` descongela al parar el núcleo.
3. Un proceso aparte mira si el núcleo sigue vivo y si lo congelado se sigue renovando (cada
   pasada); si no, lo descongela, aunque el núcleo muera a la fuerza.
4. Lo congelado se apunta en `gpu-cedida.json`: si el núcleo muere sin avisar, el siguiente
   arranque lo descongela (comprobando que el pid sigue siendo el mismo proceso).

**Qué no se congela.** Los servicios del sistema que atienden a alguien (Ollama, la bandeja, el
túnel: ver `PROTEGIDAS`), el escritorio (`gnome-shell`, Xwayland, ibus…), el núcleo mismo y el
oído. Un servicio temporal de una tarea (un ComfyUI de prueba, por ejemplo) sí se congela: es
justo el que frenaba el dictado. **Lo tuyo** (el servidor de una demo, un modelo local que sirve a
otras personas) lo añades tú: `gpu_no_congelar = ["mi-demo"]` en `config.toml` o
`BANDEJA_OIDO_NO_CONGELAR=mi-demo,otro` en el servicio. Son patrones (regex) sobre la unidad de
systemd o el nombre del proceso; las dos listas se suman.

Lo que se congela queda apuntado en `gpu-cedida.jsonl` (hora, segundos, quién y por qué) para
corregir a mano el cronómetro de una medida que coincidiera con un dictado.
"""

from __future__ import annotations

import atexit
import contextlib
import json
import logging
import os
import re
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bandeja import i18n

log = logging.getLogger("bandeja.voz")

SOSPECHA_S = 0.8  # una pasada normal tarda 0,2-0,5 s: con esto sin contestar, algo la frena
OCUPADA_PCT = 85  # el oído solo llega al 53-66 %; con más, hay otro trabajo en la GPU
LEASE_S = 6.0  # sin pasadas durante esto, se descongela
MAXIMO_S = 600.0  # tope de una congelación seguida: un dictado de más de 10 min es un olvido
ENFRIAR_S = 20.0  # tras el tope, hasta pasado esto no se vuelve a congelar
LENTA_MS = 2000  # una pasada que tarda esto o más se apunta en el log con su diagnóstico

# Programas del escritorio y del sonido: usan la GPU para pintar, nunca se paran.
NO_CONGELAR = frozenset(
    {
        "gnome-shell",
        "Xwayland",
        "Xorg",
        "mutter-x11-fram",
        "mutter-x11-frames",
        "ibus-x11",
        "gnome-remote-de",
        "gnome-control-c",
        "gnome-text-edit",
        "nautilus",
        "ptyxis",
        "resources",
        "kwin_wayland",
        "plasmashell",
        "pipewire",
        "wireplumber",
    }
)
# Unidades de systemd que no se congelan nunca: sirven a clientes (demos, túnel, núcleo) o son el
# escritorio. Los servicios temporales de las tareas no están, y los del usuario (una demo, un
# modelo local) tampoco: los declara él en `gpu_no_congelar` (config) o `BANDEJA_OIDO_NO_CONGELAR`.
PROTEGIDAS = re.compile(
    r"^(ollama|bandeja|bandeja-cloudflared|cloudflared|dbus|"
    r"pipewire|pipewire-pulse|wireplumber|tailscaled)\.service$|^org\.gnome\.|^app-.*\.scope$|"
    r"^gnome-|\.slice$|^session-|^init\.scope$"
)
# Patrones que el usuario protege en `config.toml` (`gpu_no_congelar`); la app los fija al arrancar.
NO_CONGELAR_CONFIG: list[str] = []
DISPOSITIVOS = ("/dev/kfd", "/dev/dri/renderD")  # ROCm (KFD) y Vulkan/GL (render)

# Quién tiene el turno de GPU del tablero (`gpu/main`): lo pone la app, que es quien tiene el
# almacén. Sin él, el diagnóstico no lo dice.
TITULAR_GPU: Callable[[], str | None] | None = None


def activada() -> bool:
    """Congelar a otros está apagado salvo que se encienda (`BANDEJA_OIDO_CEDER_GPU=on`):
    quitarle la GPU a quien tiene el turno del tablero es una decisión del usuario. El
    diagnóstico de las pasadas lentas va siempre."""
    return os.environ.get("BANDEJA_OIDO_CEDER_GPU", "").lower() in ("on", "1", "si", "sí", "yes")


def _estado_dir() -> Path:
    return Path(os.environ.get("BANDEJA_GPU_CEDIDA_DIR") or Path.home() / ".local/state/bandeja")


# --- lo que se ve del sistema ----------------------------------------------------------------


def gpu_ocupada() -> tuple[bool, int]:
    """Si la GPU está al `OCUPADA_PCT` % o más (2 de 3 lecturas, 50 ms entre una y otra) y el
    máximo leído. Sin contador de la GPU en este equipo, `(False, -1)`."""
    fichero = None
    for p in sorted(Path("/sys/class/drm").glob("card*/device/gpu_busy_percent")):
        fichero = p
        break
    if fichero is None:
        return False, -1
    lecturas = []
    for i in range(3):
        try:
            lecturas.append(int(fichero.read_text().strip()))
        except (OSError, ValueError):
            return False, -1
        if i < 2:
            time.sleep(0.05)
    return sum(x >= OCUPADA_PCT for x in lecturas) >= 2, max(lecturas)


def _inicio(pid: int) -> str:
    """El instante de arranque del proceso (campo 22 de `stat`): con el pid, lo identifica."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return ""


def _estado(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return ""


def _unidad(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cgroup").read_text().strip().rsplit("/", 1)[-1]
    except OSError:
        return ""


def usuarios_gpu() -> list[dict[str, Any]]:
    """Los procesos del usuario con la GPU abierta (ROCm o render node): `pid`, `comm`, `cmd`,
    `unidad` (la del cgroup: `*.service` es un servicio) y `estado`."""
    uid = os.getuid()
    out = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            if d.stat().st_uid != uid:
                continue
            destinos = [os.readlink(f) for f in (d / "fd").iterdir()]
        except OSError:
            continue
        if not any(x.startswith(DISPOSITIVOS) for x in destinos):
            continue
        kfd = any(x.startswith("/dev/kfd") for x in destinos)
        pid = int(d.name)
        try:
            comm = (d / "comm").read_text().strip()
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        out.append(
            {
                "pid": pid,
                "comm": comm,
                "cmd": cmd.strip()[:120],
                "unidad": _unidad(pid),
                "estado": _estado(pid),
                "kfd": kfd,  # cálculo ROCm: solo a estos se les puede quitar la GPU
            }
        )
    return out


def descendientes(raiz: int) -> set[int]:
    """Los procesos que cuelgan de `raiz` (los oídos de la GPU son hijos del núcleo)."""
    padres: dict[int, int] = {}
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                padres[int(d.name)] = int((d / "stat").read_text().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError, ValueError):
                continue
    out: set[int] = set()
    pendientes = [raiz]
    while pendientes:
        actual = pendientes.pop()
        for pid, padre in padres.items():
            if padre == actual and pid not in out:
                out.add(pid)
                pendientes.append(pid)
    return out


def protegido(u: dict[str, Any]) -> bool:
    """Si por su nombre o su unidad de systemd no se puede parar."""
    extra = [
        x.strip() for x in os.environ.get("BANDEJA_OIDO_NO_CONGELAR", "").split(",") if x.strip()
    ] + [x for x in NO_CONGELAR_CONFIG if x]
    if u["comm"] in NO_CONGELAR or PROTEGIDAS.search(u["unidad"]):
        return True
    for x in extra:
        try:
            if re.search(x, u["unidad"]) or re.search(x, u["comm"]):
                return True
        except re.error:  # un patrón mal escrito no puede romper el dictado
            continue
    return False


def congelables(propios: set[int]) -> list[dict[str, Any]]:
    """De los que tienen la GPU abierta, a los que se puede parar sin hacer daño."""
    yo = {os.getpid(), os.getppid()} | propios | descendientes(os.getpid())
    return [
        u
        for u in usuarios_gpu()
        if u["pid"] not in yo
        and u.get("kfd", True)
        and not protegido(u)
        and u["estado"] not in ("T", "t", "Z", "")
    ]


# --- la cesión --------------------------------------------------------------------------------


class Cesion:
    """Lo que está congelado ahora y cuándo se descongela."""

    def __init__(self) -> None:
        self._candado = threading.Lock()
        self._congelados: dict[int, dict[str, Any]] = {}
        self._desde = 0.0
        self._ultimo = 0.0
        self._no_antes = 0.0
        self._motivo = ""
        self._hilo: threading.Thread | None = None
        self._cierre = threading.Event()

    # lo que pide el oído
    def renovar(self) -> None:
        """Una pasada más del dictado: sigue mandando (y el vigilante externo lo ve)."""
        self._ultimo = time.monotonic()
        if self._congelados:
            with contextlib.suppress(OSError):
                os.utime(_estado_dir() / "gpu-cedida.json")

    def terminar_pronto(self) -> None:
        """Acabó el dictado (pasada final): se descongela en un momento, no a los `LEASE_S`."""
        self._ultimo = time.monotonic() - LEASE_S + 1.5

    def sospecha(self, propios: set[int], motivo: str = "pasada lenta") -> list[int]:
        """Una pasada lleva `SOSPECHA_S` sin contestar: si es la GPU, se congela a quien la usa."""
        return self._ceder(propios, i18n.t(motivo), comprobar=True)

    def al_preparar(self, propios: set[int]) -> list[int]:
        """Empieza un dictado: si la GPU ya está ocupada, se cede antes de la primera pasada."""
        return self._ceder(propios, i18n.t("empieza un dictado con la GPU ocupada"), comprobar=True)

    def _ceder(self, propios: set[int], motivo: str, *, comprobar: bool) -> list[int]:
        if not activada():
            return []
        ahora = time.monotonic()
        self._ultimo = ahora
        if ahora < self._no_antes:
            return []
        if comprobar:
            ocupada, pct = gpu_ocupada()
            if not ocupada:
                return []
            motivo = f"{motivo}{i18n.t(', GPU al ')}{pct} %"
        try:
            nuevos = [u for u in congelables(propios) if u["pid"] not in self._congelados]
        except OSError:
            return []
        parados: list[int] = []
        with self._candado:
            for u in nuevos:
                u["inicio"] = _inicio(u["pid"])
                try:
                    os.kill(u["pid"], signal.SIGSTOP)
                except OSError:
                    continue
                u["en"] = time.time()
                self._congelados[u["pid"]] = u
                parados.append(u["pid"])
            if parados:
                if not self._desde:
                    self._desde = ahora
                self._motivo = motivo
                self._guardar()
                self._rearmar_helper()
        if parados:
            log.warning(
                i18n.t("GPU cedida al dictado (%s): congelados %s"),
                motivo,
                ", ".join(f"{p}:{self._congelados[p]['comm']}" for p in parados),
            )
            self._arrancar_hilo()
        return parados

    # descongelar
    def _arrancar_hilo(self) -> None:
        with self._candado:
            if self._hilo is not None and self._hilo.is_alive():
                return
            self._cierre.clear()
            self._hilo = threading.Thread(
                target=self._vigilar, name="bandeja-gpu-cedida", daemon=True
            )
            self._hilo.start()

    def _vigilar(self) -> None:
        while not self._cierre.wait(0.25):
            with self._candado:
                if not self._congelados:
                    self._hilo = None  # bajo el candado: una congelación nueva arranca otro hilo
                    return
                ahora = time.monotonic()
                vencido = ahora - self._ultimo > LEASE_S
                tope = ahora - self._desde > MAXIMO_S
            if vencido or tope:
                if tope and not vencido:  # antes de soltar: sin hueco para volver a congelar
                    self._no_antes = time.monotonic() + ENFRIAR_S
                self.descongelar(
                    i18n.t("fin del dictado")
                    if vencido
                    else i18n.t("tope de ") + f"{MAXIMO_S:.0f} s"
                )

    def descongelar(self, por_que: str = "") -> None:
        with self._candado:
            if not self._congelados:
                return
            cong, self._congelados = self._congelados, {}
            desde, self._desde = self._desde, 0.0
            motivo = self._motivo
            for pid, u in cong.items():
                if _inicio(pid) == u.get("inicio"):  # sigue siendo el mismo proceso
                    with contextlib.suppress(OSError):
                        os.kill(pid, signal.SIGCONT)
            self._borrar()
        seg = round(time.monotonic() - desde, 1)
        log.warning(
            i18n.t("GPU devuelta tras %s s (%s): descongelados %s"),
            seg,
            por_que,
            ", ".join(f"{p}:{u['comm']}" for p, u in cong.items()),
        )
        self._apuntar(cong, seg, motivo, por_que)

    # seguridad
    def _rearmar_helper(self) -> None:
        """Un proceso aparte, fuera de este, que descongela pase lo que pase: mientras el núcleo
        viva y `gpu-cedida.json` se renueve (cada pasada) no hace nada; si el núcleo muere o deja
        de renovarlo (30 s) o el fichero desaparece (ya se descongeló), envía `SIGCONT`."""
        pids = [str(p) for p in self._congelados]
        guion = (
            "p=$0; f=$1; shift; "
            'while kill -0 "$p" 2>/dev/null && [ -e "$f" ] '
            '&& [ $(( $(date +%s) - $(stat -c %Y "$f") )) -lt 30 ]; do sleep 2; done; '
            'kill -CONT "$@" 2>/dev/null'
        )
        with contextlib.suppress(OSError):
            subprocess.Popen(
                [
                    "sh",
                    "-c",
                    guion,
                    str(os.getpid()),
                    str(_estado_dir() / "gpu-cedida.json"),
                    *pids,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

    def _guardar(self) -> None:
        d = _estado_dir()
        with contextlib.suppress(OSError):
            d.mkdir(parents=True, exist_ok=True)
            (d / "gpu-cedida.json").write_text(
                json.dumps(
                    [
                        {"pid": p, "inicio": u.get("inicio"), "comm": u["comm"]}
                        for p, u in self._congelados.items()
                    ]
                )
            )

    def _borrar(self) -> None:
        with contextlib.suppress(OSError):
            (_estado_dir() / "gpu-cedida.json").unlink()

    def _apuntar(
        self, cong: dict[int, dict[str, Any]], seg: float, motivo: str, por_que: str
    ) -> None:
        with contextlib.suppress(OSError):
            d = _estado_dir()
            d.mkdir(parents=True, exist_ok=True)
            with (d / "gpu-cedida.jsonl").open("a") as f:
                f.write(
                    json.dumps(
                        {
                            "hasta": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                            "segundos": seg,
                            "motivo": motivo,
                            "fin": por_que,
                            "procesos": [
                                {"pid": p, "comm": u["comm"], "cmd": u["cmd"]}
                                for p, u in cong.items()
                            ],
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )

    def recuperar(self) -> int:
        """Al arrancar: si el núcleo anterior murió con algo congelado, se descongela."""
        f = _estado_dir() / "gpu-cedida.json"
        try:
            previos = json.loads(f.read_text())
        except (OSError, ValueError):
            return 0
        n = 0
        for p in previos if isinstance(previos, list) else []:
            try:
                pid = int(p["pid"])
            except (KeyError, TypeError, ValueError):
                continue
            if _inicio(pid) and _inicio(pid) == p.get("inicio"):
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGCONT)
                    n += 1
        with contextlib.suppress(OSError):
            f.unlink()
        if n:
            log.warning(
                i18n.t("GPU cedida: %d procesos que se quedaron congelados, descongelados"), n
            )
        return n


CESION = Cesion()
atexit.register(lambda: CESION.descongelar(i18n.t("el núcleo se para")))
CESION.recuperar()


# --- diagnóstico de las pasadas lentas ---------------------------------------------------------


def diagnostico(nombre: str, ms: float) -> str:
    """La línea de log de una pasada de `LENTA_MS` o más: cuánto, la carga, la GPU, quién la tiene
    abierta y a quién se le dio el turno de GPU del tablero."""
    try:
        carga = os.getloadavg()[0]
    except OSError:
        carga = -1.0
    _, pct = gpu_ocupada()
    try:
        usuarios = [
            f"{u['pid']}:{u['comm']}{'(protegido)' if protegido(u) else ''}" for u in usuarios_gpu()
        ]
    except OSError:
        usuarios = []
    titular = None
    if TITULAR_GPU is not None:
        with contextlib.suppress(Exception):
            titular = TITULAR_GPU()
    # Presión de memoria: segundos de espera acumulados desde el arranque (un salto entre dos
    # pasadas lentas lo delata).
    psi = ""
    with contextlib.suppress(OSError, AttributeError):
        m = re.search(r"total=(\d+)", Path("/proc/pressure/memory").read_text())
        psi = f"{int(m.group(1)) / 1e6:.1f}" if m else ""
    return i18n.t(
        "pasada lenta del oído {0}: {1} ms | carga {2} | GPU al {3} % | con la GPU abierta: {4} | "
        "turno de GPU del tablero: {5} | congelados: {6} | espera de memoria acumulada {7} s"
    ).format(
        nombre,
        f"{ms:.0f}",
        f"{carga:.1f}",
        pct,
        ", ".join(usuarios) or "-",
        titular or "-",
        ", ".join(map(str, list(CESION._congelados))) or "-",
        psi or "-",
    )
