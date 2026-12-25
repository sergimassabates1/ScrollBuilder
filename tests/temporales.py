"""Cada sesión de pytest, con su propia carpeta temporal.

Dos problemas con `/tmp` compartido (lo usan `tests/conftest.py` y `bandeja/tests/conftest.py`):

- pytest 9.2 con `tmp_path_retention_policy = "failed"` deja que una sesión le borre la carpeta a
  otra que sigue viva;
- lo que los tests crean con `tempfile` y no borran se acumula en `/tmp`.

`aislar()` mueve `TMPDIR` a `<tmp>/sbt-*`: ahí van `tmp_path`, `mkdtemp` y los procesos hijos, y
se borra al salir. Si quedan tests fallidos, se conservan sus carpetas (como mucho 3 sesiones).
"""

import atexit
import os
import shutil
import tempfile
import time
from pathlib import Path

PREFIJO = "sbt-"  # corto: las rutas de los sockets Unix tienen tope (108 caracteres)
CONSERVAR = 3  # sesiones con fallos que se guardan, como el `keep` de pytest
SIN_CANDADO_S = 3600.0  # una carpeta sin candado y más nueva que esto puede estar naciendo


def aislar() -> None:
    """Se llama al importar el `conftest.py`. Los procesos de xdist heredan el `TMPDIR`."""
    if os.environ.get("PYTEST_XDIST_WORKER"):
        return
    base = Path(tempfile.gettempdir())
    _barrer(base)
    raiz = Path(tempfile.mkdtemp(prefix=PREFIJO, dir=base))
    (raiz / ".lock").write_text(str(os.getpid()))
    os.environ["TMPDIR"] = tempfile.tempdir = str(raiz)
    # Registrado antes que los de pytest: `atexit` lo ejecuta después de ellos.
    atexit.register(_cerrar, raiz, os.getpid())


def _cerrar(raiz: Path, pid: int) -> None:
    """Borra la carpeta de la sesión, salvo lo que pytest ha dejado de tests fallidos."""
    if os.getpid() != pid:  # un hijo por `fork` no borra la carpeta de su padre
        return
    fallidos = any(d.is_dir() and not d.is_symlink() for d in raiz.glob("pytest-of-*/pytest-*"))
    if not fallidos:
        shutil.rmtree(raiz, ignore_errors=True)
        return
    for hijo in raiz.iterdir():
        if hijo.name != ".lock" and not hijo.name.startswith("pytest-of-"):
            if hijo.is_dir() and not hijo.is_symlink():
                shutil.rmtree(hijo, ignore_errors=True)
            else:
                hijo.unlink(missing_ok=True)


def _barrer(base: Path) -> None:
    """Deja solo las `CONSERVAR` carpetas más nuevas de sesiones que ya no están vivas."""
    muertas: list[tuple[float, Path]] = []
    for raiz in base.glob(PREFIJO + "*"):
        try:
            info = raiz.lstat()
            if info.st_uid != os.getuid() or raiz.is_symlink() or not raiz.is_dir():
                continue
            try:
                os.kill(int((raiz / ".lock").read_text()), 0)
                continue  # sigue viva
            except ProcessLookupError:
                pass
            except (FileNotFoundError, ValueError):
                if time.time() - info.st_mtime < SIN_CANDADO_S:
                    continue
            muertas.append((info.st_mtime, raiz))
        except OSError:
            continue
    for _, raiz in sorted(muertas, reverse=True)[CONSERVAR:]:
        shutil.rmtree(raiz, ignore_errors=True)
