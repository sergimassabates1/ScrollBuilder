"""La tarjeta de una tarea «hecha» dice si su cambio no está en producción."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
JS = Path(__file__).parents[1] / "src" / "bandeja" / "web" / "tablero.js"


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_done_sin_desplegar_lleva_etiqueta_y_desplegada_no() -> None:
    """Si `gitTag` vuelve a callar en las cerradas, nadie ve el PR que quedó sin fusionar."""
    src = JS.read_text(encoding="utf-8")
    trozo = "\n".join(
        re.search(patron, src, re.M | re.S).group(0)  # type: ignore[union-attr]
        for patron in (r"^const PRST=.*?$", r"^const FASE=.*?$", r"^function gitTag\(t\)\{.*?^\}")
    )
    casos = [
        {"status": "done", "git": {"prs": [{"n": 7, "state": "open"}]}},
        {"status": "done", "git": {"fase": "fusionado", "prs": [{"n": 7, "state": "merged"}]}},
        {"status": "done", "git": {"fase": "desplegado", "prs": [{"n": 7, "state": "merged"}]}},
        {"status": "running", "git": {"prs": [{"n": 7, "state": "open"}]}},
    ]
    stubs = (
        "const esc=String, noPr=()=>'', gitOf=t=>t.git, rawSt=t=>t.status,"
        "isClosed=t=>t.status==='done';\n"
    )
    salida = subprocess.run(
        [
            NODE,
            "-e",
            f"{stubs}{trozo}\nconsole.log(JSON.stringify({json.dumps(casos)}.map(gitTag)))",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert [">sin desplegar<" in h for h in json.loads(salida)] == [True, True, False, False]
