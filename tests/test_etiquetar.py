"""Cuándo etiqueta `etiquetar.yml` según cómo salió `macos.yml`: se ejecuta su paso con `gh` falso."""

import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from bandeja import actualizacion, actualizador

_FLUJO = Path(__file__).parents[1] / ".github/workflows/etiquetar.yml"


def _git(cwd: Path, *args: str) -> str:
    quien = ["-c", "user.name=ci", "-c", "user.email=ci@example.com"]
    orden = ["git", *quien, *args]
    return subprocess.run(orden, cwd=cwd, check=True, capture_output=True, text=True).stdout


def _intento(conclusion: str | None, pasos: int) -> dict[str, object]:
    estado = "completed" if conclusion else "queued"
    return {"status": estado, "conclusion": conclusion, "steps": [{}] * pasos}


@pytest.mark.parametrize(
    ("ejecuciones", "etiqueta"),
    [
        ([], True),  # aún no hay ninguna
        ([[_intento("success", 8)]], True),
        ([[_intento("cancelled", 0)]], True),  # sin máquina: no dice nada
        ([[_intento("failure", 8)]], False),
        ([[_intento("cancelled", 5)]], False),  # cortado a medias
        ([[_intento("cancelled", 0)], [_intento("failure", 8)]], False),
        ([[_intento("failure", 8), _intento("success", 8)]], True),  # relanzado y arreglado
        ([[_intento("failure", 8), _intento("cancelled", 0)]], False),  # relanzado sin máquina
        ([[_intento("failure", 8), _intento(None, 0)], [_intento("success", 8)]], False),  # en cola
    ],
)
def test_solo_un_mac_que_fallo_de_verdad_impide_etiquetar(
    tmp_path: Path, ejecuciones: list[list[dict[str, object]]], etiqueta: bool
) -> None:
    paso = textwrap.dedent(_FLUJO.read_text().split("        run: |\n")[-1])
    origen, copia = tmp_path / "origen.git", tmp_path / "copia"
    _git(tmp_path, "init", "--bare", "-b", "main", str(origen))
    _git(tmp_path, "clone", str(origen), str(copia))
    (copia / "pyproject.toml").write_text('version = "1.2.3"\n')
    _git(copia, "add", ".")
    _git(copia, "commit", "-m", "uno")
    _git(copia, "push", "origin", "HEAD:main")

    api = tmp_path / "api"
    api.mkdir()
    runs = []
    for run, intentos in enumerate(ejecuciones):
        runs.append({"id": run, "event": "push", "conclusion": intentos[-1]["conclusion"]})
        (api / f"{run}.json").write_text(json.dumps({"jobs": intentos}))
        (api / f"{run}-ultimo.json").write_text(json.dumps({"jobs": intentos[-1:]}))
    (api / "runs.json").write_text(json.dumps({"workflow_runs": runs}))
    gh = tmp_path / "bin/gh"
    gh.parent.mkdir()
    # Como la API: sin `filter=all` solo da el último intento. El `--jq` de verdad lo aplica `jq`.
    lanzados = tmp_path / "lanzados"
    gh.write_text(f"""#!/bin/sh
[ "$1" = workflow ] && {{ echo "$*" >> "{lanzados}"; exit 0; }}
case "$2" in
  */jobs*) run="${{2%/jobs*}}"; run="${{run##*/}}"
    case "$2" in *filter=all*) f="$run";; *) f="$run-ultimo";; esac;;
  *) f=runs;;
esac
exec jq -r "$4" "{api}/$f.json"
""")
    gh.chmod(0o755)
    entorno = os.environ | {
        "PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_REPOSITORY": "ejemplo/demo",
    }
    hecho = subprocess.run(["bash", "-e", "-c", paso], cwd=copia, env=entorno, check=False)

    assert (hecho.returncode == 0) is etiqueta
    assert ("v1.2.3" in _git(origen, "tag")) is etiqueta
    # La etiqueta del token del flujo no dispara `installers.yml`: hay que lanzarlo.
    orden = "workflow run installers.yml --repo ejemplo/demo --ref v1.2.3\n"
    assert (lanzados.read_text() if lanzados.exists() else "") == (orden if etiqueta else "")


@pytest.mark.parametrize("con_clave", [False, True])
def test_tras_publicar_etiqueta_desde_el_equipo_sin_github(tmp_path: Path, con_clave: bool) -> None:
    raiz = _FLUJO.parents[2]
    origen, copia = tmp_path / "origen.git", tmp_path / "copia"
    _git(tmp_path, "init", "--bare", "-b", "main", str(origen))
    _git(tmp_path, "clone", str(origen), str(copia))
    for f in (raiz / "tras-publicar.sh", _FLUJO):
        destino = copia / f.relative_to(raiz)
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(f, destino)
    (copia / "pyproject.toml").write_text('version = "1.2.3"\n')
    _git(copia, "add", ".")
    _git(copia, "commit", "-m", "uno")
    _git(copia, "push", "origin", "HEAD:main")
    _git(copia, "tag", "v1.2.3")  # quedó de un intento que no llegó a subir
    gh = tmp_path / "bin/gh"
    gh.parent.mkdir()
    ficheros = tmp_path / "en-la-release"  # ningún `macos.yml`; la Release, lo que haya aquí
    gh.write_text(f'#!/bin/sh\n[ "$1" != release ] || cat "{ficheros}" 2>/dev/null\n')
    gh.chmod(0o755)
    hechas = tmp_path / "releases"
    (copia / "installers").mkdir()
    nombres = "ScrollBuilder-Setup.exe Scroll-Builder-mac.dmg Scroll-Builder-mac.zip"
    (copia / "installers/release.sh").write_text(
        f'echo "$1" >> "{hechas}"\nprintf "%s\\n" {nombres} > "{ficheros}"\n'
    )
    ajustes = tmp_path / "ajustes"  # nunca la clave de verdad de quien corre los tests
    entorno = os.environ | {
        "PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}",
        "XDG_CONFIG_HOME": str(ajustes),
    }
    entorno.pop("FIRMA", None)
    clave = ajustes / "scrollbuilder/firma-versiones"
    if con_clave:
        clave.parent.mkdir(parents=True)
        orden = ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(clave)]
        subprocess.run(orden, check=True)

    for _ in range(2):  # la segunda ya la encuentra puesta
        subprocess.run(["./tras-publicar.sh"], cwd=copia, env=entorno, check=True)

    punta = _git(copia, "rev-parse", "HEAD").strip()
    assert _git(origen, "rev-parse", "refs/tags/v1.2.3^{commit}").strip() == punta
    assert hechas.read_text() == "v1.2.3\n"  # una vez: la segunda ya tiene sus instaladores
    firmantes = tmp_path / "firmantes"
    if con_clave:
        publica = clave.with_suffix(".pub").read_text()
        firmantes.write_text(f'release namespaces="git" {publica}')
        actualizador.verificar_firma(copia, "v1.2.3", firmantes)
    else:
        assert _git(origen, "cat-file", "-t", "refs/tags/v1.2.3").strip() == "commit"


def test_sin_clave_no_gasta_la_version_con_una_etiqueta_sin_firma(tmp_path: Path) -> None:
    raiz = _FLUJO.parents[2]
    origen, copia = tmp_path / "origen.git", tmp_path / "copia"
    _git(tmp_path, "init", "--bare", "-b", "main", str(origen))
    _git(tmp_path, "clone", str(origen), str(copia))
    for f in (raiz / "tras-publicar.sh", _FLUJO, raiz / "src/bandeja/firmantes"):
        destino = copia / f.relative_to(raiz)
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(f, destino)
    (copia / "pyproject.toml").write_text('version = "1.2.3"\n')
    _git(copia, "add", ".")
    _git(copia, "commit", "-m", "uno")
    _git(copia, "push", "origin", "HEAD:main")
    gh = tmp_path / "bin/gh"
    gh.parent.mkdir()
    gh.write_text("#!/bin/sh\n")
    gh.chmod(0o755)
    entorno = os.environ | {
        "PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}",
        "XDG_CONFIG_HOME": str(tmp_path / "sin-clave"),
    }
    entorno.pop("FIRMA", None)

    subprocess.run(["./tras-publicar.sh"], cwd=copia, env=entorno, check=True)

    assert _git(origen, "tag") == ""


def test_el_repo_dice_quien_firma_sus_versiones() -> None:
    assert actualizacion.hay_firmantes()
