"""Qué `install.sh` ejecuta el lanzador del `.deb` la primera vez: nada sale a la red."""

import hashlib
import subprocess
from pathlib import Path

import pytest

LANZADOR = Path(__file__).parent.parent / "deb" / "launch"


def instalar(tmp_path: Path, publicado: str | None, suma_de: str | None = None) -> str:
    """Lanza `--setup` con un instalador en el paquete y, si `publicado`, otro en la release."""
    share, release, casa = tmp_path / "share", tmp_path / "release", tmp_path / "casa"
    for carpeta in (share, release, casa):
        carpeta.mkdir()
    (share / "install.sh").write_text('echo del-paquete >> "$HOME/corrio"\n')
    if publicado is not None:
        (release / "install.sh").write_text(publicado)
        suma = hashlib.sha256((suma_de or publicado).encode()).hexdigest()
        (release / "SHA256SUMS").write_text(f"{'0' * 64}  otro\n{suma}  install.sh\n")
    r = subprocess.run(
        ["sh", str(LANZADOR), "--setup"],
        env={
            "HOME": str(casa),
            "PATH": "/usr/bin:/bin",
            "SCROLLBUILDER_SHARE": str(share),
            "SCROLLBUILDER_RELEASES": f"file://{release}",
        },
        input="\n",
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return (casa / "corrio").read_text().strip()


NUEVO = 'echo de-la-release >> "$HOME/corrio"\n'


def test_usa_el_instalador_de_la_ultima_version(tmp_path: Path) -> None:
    """Si un `.deb` antiguo instala con su copia congelada, sin los arreglos de después."""
    assert instalar(tmp_path, NUEVO) == "de-la-release"


@pytest.mark.parametrize(
    ("publicado", "suma_de"), [(None, None), (NUEVO, "otra cosa")], ids=["sin-red", "no-cuadra"]
)
def test_sin_release_o_con_la_suma_mal_usa_el_del_paquete(
    tmp_path: Path, publicado: str | None, suma_de: str | None
) -> None:
    """Si sin red no instala, o ejecuta una descarga que no es la publicada."""
    assert instalar(tmp_path, publicado, suma_de) == "del-paquete"
