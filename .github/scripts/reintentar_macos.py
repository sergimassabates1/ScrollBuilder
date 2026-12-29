"""Relanza el trabajo `macos` de `main` (`macos.yml`) cuando GitHub no le dio máquina.

GitHub cancela a los ~15 minutos un trabajo que ningún runner ha recogido: no ejecuta ningún paso y
la ejecución no sale en verde sin que el código tenga nada. Solo ese caso se relanza; uno de verdad
(con pasos ejecutados, o en otro trabajo) se queda en rojo.
"""

import json
import os
import subprocess
import time
from collections.abc import Callable
from typing import Any

INTENTOS = 4  # el primero y tres relanzamientos
PAUSA = 60

Api = Callable[..., Any]


def gh(*args: str) -> Any:
    salida = subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout
    return json.loads(salida) if salida.strip() else None


def sin_maquina(trabajos: list[dict[str, Any]]) -> int | None:
    """El id de `macos` si es lo único que no salió bien y no llegó a ejecutar nada."""
    mal = [t for t in trabajos if t["conclusion"] not in ("success", "skipped")]
    if len(mal) != 1:
        return None
    (t,) = mal
    if t["name"] != "macos" or t["conclusion"] != "cancelled" or t["steps"]:
        return None
    return int(t["id"])


def vigilar(api: Api, repo: str, run: str, dormir: Callable[[float], None] = time.sleep) -> str:
    base = f"repos/{repo}/actions"
    pedido = 0  # el intento que ya se ha mandado relanzar
    while True:
        e = api(f"{base}/runs/{run}")
        # Justo después de pedirlo, la API puede seguir enseñando el intento anterior.
        if e["status"] != "completed" or e["run_attempt"] <= pedido:
            dormir(PAUSA)
            continue
        # Si el único trabajo se queda sin máquina, la ejecución puede salir como `cancelled`.
        if e["conclusion"] not in ("failure", "cancelled"):
            return f"nada que relanzar: {e['conclusion']}"
        job = sin_maquina(api(f"{base}/runs/{run}/jobs?per_page=100")["jobs"])
        if job is None:
            return "rojo de verdad: no es un macOS sin máquina"
        if e["run_attempt"] >= INTENTOS:
            return f"sin máquina en {e['run_attempt']} intentos: se deja en rojo"
        # Con un commit más nuevo en `main` no se relanza este: le quitaría el turno. `branch=main`
        # trae también los PR de un fork cuya rama se llama `main`: esos no cuentan.
        lista = api(f"{base}/workflows/{e['workflow_id']}/runs?branch=main&per_page=30")
        propias = [r["id"] for r in lista["workflow_runs"] if r["event"] != "pull_request"]
        if propias and propias[0] != e["id"]:
            return "hay una ejecución más nueva en main: no se relanza"
        api("-X", "POST", f"{base}/jobs/{job}/rerun")
        pedido = e["run_attempt"]
        print(f"intento {pedido} sin máquina: relanzado", flush=True)
        dormir(PAUSA)


if __name__ == "__main__":
    print(vigilar(gh, os.environ["GITHUB_REPOSITORY"], os.environ["RUN_ID"]))
