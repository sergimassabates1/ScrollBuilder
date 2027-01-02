"""Con varios procesos (`pytest -n`), los tests que comparten un montaje de módulo van al mismo.

Un `scope="module"` se monta una vez **por proceso**: repartidos test a test, el mismo guion de
navegador (hasta 2 minutos) corría otra vez en cada proceso que recibía uno de sus tests.
"""

import pytest
from _pytest.nodeid import coerce_node_id


def agrupar(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Junta en un grupo de `--dist loadgroup` los tests unidos por algún montaje de módulo."""
    padre: dict[str, str] = {}

    def raiz(clave: str) -> str:
        while padre.setdefault(clave, clave) != clave:
            clave = padre[clave]
        return clave

    suyas: list[tuple[pytest.Item, str]] = []
    for item in items:
        if not isinstance(item, pytest.Function):
            continue
        claves = []
        for nombre, definiciones in item._fixtureinfo.name2fixturedefs.items():
            if definiciones[-1].scope != "module":
                continue
            # Cada parámetro de un montaje parametrizado es un montaje distinto.
            callspec = getattr(item, "callspec", None)
            indice = callspec.indices.get(nombre, 0) if callspec else 0
            claves.append(f"{item.path.stem}:{nombre}:{indice}")
        if claves:
            for otra in claves[1:]:
                padre[raiz(otra)] = raiz(claves[0])
            suyas.append((item, claves[0]))
    # xdist lee el grupo del final del identificador (`…@grupo`) y lo pone él escribiendo `_nodeid`, que
    # pytest 9.2 ya no usa: sin esto `loadgroup` reparte test a test sin avisar.
    if not config.getoption("loadgroup", False):  # solo en los procesos de un `--dist loadgroup`
        return
    for item, clave in suyas:
        grupo = raiz(clave).replace("@", "_").replace("]", "_")
        item._id = coerce_node_id(f"{item.nodeid}@{grupo}")  # type: ignore[attr-defined]
