"""Cuándo etiqueta `etiquetar.yml` según cómo salió `macos.yml`: se ejecuta su paso con `gh` falso."""

import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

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


def test_tras_publicar_etiqueta_desde_el_equipo_sin_github(tmp_path: Path) -> None:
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
    gh.write_text("#!/bin/sh\n")  # ningún `macos.yml`
    gh.chmod(0o755)
    entorno = os.environ | {"PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}"}

    for _ in range(2):  # la segunda ya la encuentra puesta
        subprocess.run(["./tras-publicar.sh"], cwd=copia, env=entorno, check=True)

    punta = _git(copia, "rev-parse", "HEAD").strip()
    assert _git(origen, "rev-parse", "refs/tags/v1.2.3").strip() == punta
