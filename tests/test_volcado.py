import json
from pathlib import Path

from bandeja.store import Store
from bandeja.volcado import huella, importar, volcar

FIX = Path(__file__).parent / "fixtures" / "tablero_min"


def test_importar_cuenta_por_coleccion(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    assert importar(store, FIX) == {"config": 1, "gpu": 1, "tasks": 3}
    assert store.get("tasks", "T-1")["version"] == 1  # type: ignore[index]


def test_importar_volcar_huella_igual(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    importar(store, FIX)
    out = tmp_path / "dump"
    assert volcar(store, out) == {"config": 1, "gpu": 1, "tasks": 3}
    assert huella(out) == huella(FIX) == huella(store)


def test_volcado_es_un_arbol_de_json_por_coleccion(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    importar(store, FIX)
    out = tmp_path / "dump"
    volcar(store, out)
    tareas = sorted(p.stem for p in (out / "tasks").glob("*.json"))
    assert tareas == ["T-1", "T-2", "T-3"]
    config = json.loads((out / "config" / "main.json").read_text(encoding="utf-8"))
    assert config["urgentLimit"] == 3


def test_volcar_borra_huerfanos(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    importar(store, FIX)
    out = tmp_path / "dump"
    volcar(store, out)
    store.delete("tasks", "T-3", 1)
    volcar(store, out)
    assert not (out / "tasks" / "T-3.json").exists()


def test_volcar_es_json_legible(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"t": "ñ"}, None)
    volcar(store, tmp_path / "d")
    texto = (tmp_path / "d" / "tasks" / "A.json").read_text(encoding="utf-8")
    assert "ñ" in texto
    assert json.loads(texto) == {"t": "ñ"}


def test_huella_cambia_con_datos(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    importar(store, FIX)
    antes = huella(store)
    store.update("tasks", "T-1", {"title": "otro"}, 1)
    assert huella(store) != antes


def test_volcar_no_borra_carpeta_ajena(tmp_path: Path) -> None:
    ajena = tmp_path / "repo"
    (ajena / "ops").mkdir(parents=True)
    (ajena / "ops" / "nucleo.json").write_text("{}")
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {}, None)
    import pytest

    with pytest.raises(ValueError, match="volcado"):
        volcar(store, ajena)
    assert (ajena / "ops" / "nucleo.json").is_file()


def test_importar_carpeta_vacia_falla(tmp_path: Path) -> None:
    import pytest

    with pytest.raises(ValueError):
        importar(Store(tmp_path / "t.db"), tmp_path / "no-existe")


def test_volcar_no_guarda_los_pasos_de_los_runs(tmp_path: Path) -> None:
    """Los pasos del chat (entradas y resultados de herramientas) no van al respaldo de GitHub."""
    store = Store(tmp_path / "t.db")
    importar(store, FIX)
    pasos = [{"type": "tool", "name": "Bash", "input": "cat .env", "output": "TOKEN=secreto"}]
    ensenado = {"at": "2026-11-30T10:00:00Z", "pasos": [{"visual": {"titulo": "secreto"}}]}
    store.set(
        "runs",
        "r1",
        {"session": "s1", "status": "done", "steps": pasos, "ensenado": ensenado},
        None,
    )
    out = tmp_path / "d"
    volcar(store, out)
    texto = (out / "runs" / "r1.json").read_text(encoding="utf-8")
    assert "steps" not in json.loads(texto) and "ensenado" not in json.loads(texto)
    assert "secreto" not in texto
    assert json.loads(texto)["status"] == "done"
    assert store.get("runs", "r1")["data"]["steps"] == pasos  # type: ignore[index]
    assert huella(store) == huella(out)  # la huella compara lo que se respalda


def test_volcar_no_guarda_los_adjuntos_de_los_runs(tmp_path: Path) -> None:
    """Los nombres de lo que el usuario adjunta en el chat tampoco van a GitHub."""
    store = Store(tmp_path / "t.db")
    adj = [{"id": "a" * 32, "nombre": "nómina-octubre.pdf", "tipo": "application/pdf", "tamano": 9}]
    store.set("runs", "r1", {"session": "s1", "status": "done", "adjuntos": adj}, None)
    out = tmp_path / "d"
    volcar(store, out)
    texto = (out / "runs" / "r1.json").read_text(encoding="utf-8")
    assert "adjuntos" not in json.loads(texto)
    assert "nómina" not in texto


def test_volcar_acepta_la_marca_antigua_sb_volcado_y_la_conserva(tmp_path: Path) -> None:
    """La carpeta real del respaldo tiene `.sb-volcado`: volcar la aceptaba mal y fallaba cada hora."""
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"t": 1}, None)
    out = tmp_path / "docs"
    (out / "tasks").mkdir(parents=True)
    (out / ".sb-volcado").write_text("marca vieja\n")
    (out / "tasks" / "viejo.json").write_text("{}")
    assert volcar(store, out) == {"tasks": 1}
    assert (out / "tasks" / "A.json").is_file()
    assert not (out / "tasks" / "viejo.json").exists()  # sigue limpiando huérfanos
    assert (out / ".sb-volcado").read_text() == "marca vieja\n"
    assert not (out / ".bandeja-volcado").exists()  # no añade la otra


def test_volcar_carpeta_nueva_escribe_la_marca_propia(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    out = tmp_path / "nueva"
    volcar(store, out)
    assert (out / ".bandeja-volcado").is_file()
    volcar(store, out)  # idempotente: se reconoce a sí misma


def test_volcar_carpeta_con_ficheros_sin_ninguna_marca_se_niega(tmp_path: Path) -> None:
    import pytest

    ajena = tmp_path / "docs"
    ajena.mkdir()
    (ajena / "notas.md").write_text("mío")
    with pytest.raises(ValueError, match="volcado"):
        volcar(Store(tmp_path / "t.db"), ajena)
    assert (ajena / "notas.md").read_text() == "mío"


def test_quitar_lo_privado_en_sqlite_no_cambia_el_resto(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    resto = {"t": "ñ \u2028 \x00 \U0001f600", "n": [1.0, 0.1 + 0.2, 1e-07, 2**70, -0.0, None, True]}
    store.set("runs", "r1", {**resto, "steps": [{"x": "secreto"}], "adjuntos": [1]}, None)
    store.set("runs", "r2", dict(resto), None)
    volcar(store, tmp_path / "d")
    esperado = json.dumps(resto, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    for rid in ("r1", "r2"):
        assert (tmp_path / "d" / "runs" / f"{rid}.json").read_text(encoding="utf-8") == esperado
    assert huella(store) == huella(tmp_path / "d")
