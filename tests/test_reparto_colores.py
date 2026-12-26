"""«Consumo» pinta cada proyecto con su color aunque su ficha no lo traiga."""

from datetime import timedelta
from pathlib import Path

from bandeja import circulo, reparto
from bandeja.config import Config
from bandeja.store import Store
from bandeja.transcripts import Indice


def test_los_mismos_colores_que_el_circulo(tmp_path: Path) -> None:
    proyectos = {p: {"repo": str(tmp_path / p), "name": p} for p in ("a", "b", "c")}
    cfg = Config.model_validate({"data_dir": str(tmp_path), "proyectos": proyectos})
    store = Store(tmp_path / "t.db")
    store.set("scopes", "c", {"name": "c", "color": "#123456"}, None)
    # uno quitado de la config no corre los colores de los demás, ni aquí ni en el círculo
    store.set("scopes", "aa", {"name": "Quitado", "fuera": True}, None)
    store.set("scopes", "d", {"name": "Solo del tablero"}, None)
    raiz = tmp_path / "claude"
    for p in proyectos:
        carpeta = raiz / reparto.codificar(tmp_path / p)
        carpeta.mkdir(parents=True)
        (carpeta / f"{p}.jsonl").write_text(
            '{"type":"assistant","timestamp":"2026-03-04T10:00:00Z","message":'
            f'{{"id":"{p}","model":"claude-sonnet-5","usage":{{"output_tokens":100}}}}}}\n'
        )
    op = reparto.Opciones(proyectos={p: (p, tmp_path / p) for p in proyectos})
    ahora = reparto.uso.fecha("2026-03-04T12:00:00Z")
    assert ahora is not None
    indice = Indice(raiz)
    indice.refrescar(ahora - timedelta(days=7))
    vistos = reparto.calcular(store, op, indice, 0, ahora)["cubo"]["dims"]["proyecto"]
    colores = {d["clave"]: d["color"] for d in vistos}
    del_circulo = {p["id"]: p["color"] for p in circulo.proyectos(cfg, store)}
    assert colores == {p: del_circulo[p] for p in proyectos}
    assert set(del_circulo) == {*proyectos, "d"}
    assert del_circulo["d"] == circulo.COLORES[3]  # el quitado no cuenta en el orden
    fichas = {"aa": {"fuera": True, "color": "#000001"}}
    assert circulo.colores(proyectos, fichas)["aa"] == "#000001"
    assert len(set(colores.values())) == 3 and colores["c"] == "#123456"
