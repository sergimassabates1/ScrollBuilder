"""Buscador del chat de la bandeja: por título y dentro de lo que se dijo."""

from pathlib import Path
from typing import Any

from bandeja.busqueda import Buscador, normalizar
from bandeja.store import Store


def _sesion(store: Store, sid: str, titulo: str, at: str, **extra: Any) -> None:
    store.set(
        "sessions",
        sid,
        {"scope": "proy-a", "title": titulo, "createdAt": at, "lastMessageAt": at, **extra},
        None,
    )


def _run(store: Store, rid: str, sid: str, prompt: str, *textos: str, **extra: Any) -> None:
    pasos: list[dict[str, Any]] = [{"type": "text", "text": t} for t in textos]
    store.set(
        "runs",
        rid,
        {
            "session": sid,
            "prompt": prompt,
            "createdAt": "2026-11-20T10:00:00Z",
            "steps": pasos,
            **extra,
        },
        None,
    )


def test_normalizar_quita_tildes_y_mayusculas_sin_mover_posiciones() -> None:
    texto = "Revisión del DOMINIO ñandú"
    n = normalizar(texto)
    assert n == "revision del dominio nandu"
    assert len(n) == len(texto)


def test_busca_en_el_titulo_y_en_lo_que_se_dijo(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    _sesion(store, "s1", "Precios de la demo", "2026-11-20T09:00:00Z")
    _sesion(store, "s2", "Otra cosa", "2026-11-20T11:00:00Z")
    _sesion(store, "s3", "Nada que ver", "2026-11-20T12:00:00Z")
    _run(store, "r1", "s2", "¿qué tal?", "El dominio ejemplo.com está libre en Namecheap.")
    _run(store, "r2", "s3", "hola", "adiós")
    b = Buscador()
    r = b.buscar(store, "DEMO")
    assert [x["id"] for x in r] == ["s1"] and r[0]["en"] == "titulo"
    (x,) = b.buscar(store, "dominio namecheap")  # todas las palabras, en cualquier orden
    assert x["id"] == "s2" and x["en"] == "mensaje"
    assert "Namecheap" in x["snippet"]
    assert b.buscar(store, "revisión") == [] and b.buscar(store, "  ") == []


def test_busca_en_el_mensaje_del_usuario_y_en_el_informe_de_un_subagente(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    _sesion(store, "s1", "x", "2026-11-20T09:00:00Z")
    _sesion(store, "s2", "y", "2026-11-20T10:00:00Z")
    _run(store, "r1", "s1", "prompt largo", display="Mira la competencia de la app de recetas")
    store.set(
        "runs",
        "r2",
        {
            "session": "s2",
            "prompt": "z",
            "createdAt": "2026-11-20T10:00:00Z",
            "steps": [
                {"type": "tool", "name": "Agent", "agent": {"report": "Hallazgo: formulario roto"}}
            ],
        },
        None,
    )
    b = Buscador()
    assert [x["id"] for x in b.buscar(store, "recetas")] == ["s1"]
    assert [x["id"] for x in b.buscar(store, "formulario")] == ["s2"]


def test_no_busca_en_las_salidas_de_herramientas(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    _sesion(store, "s1", "x", "2026-11-20T09:00:00Z")
    store.set(
        "runs",
        "r1",
        {
            "session": "s1",
            "prompt": "p",
            "createdAt": "2026-11-20T10:00:00Z",
            "steps": [
                {"type": "tool", "name": "Bash", "input": "cat secreto", "output": "zanahoria"}
            ],
        },
        None,
    )
    assert Buscador().buscar(store, "zanahoria") == []


def test_ordena_por_ultimo_mensaje_y_respeta_el_limite(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    for i in range(5):
        _sesion(store, f"s{i}", f"Tema {i}", f"2026-11-2{i}T10:00:00Z")
    r = Buscador().buscar(store, "tema", limite=3)
    assert [x["id"] for x in r] == ["s4", "s3", "s2"]


def test_cache_se_renueva_cuando_cambia_el_run(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    _sesion(store, "s1", "x", "2026-11-20T09:00:00Z")
    _run(store, "r1", "s1", "p", "primero")
    b = Buscador()
    assert b.buscar(store, "segundo") == []
    doc = store.get("runs", "r1")
    assert doc is not None
    store.update("runs", "r1", {"steps": [{"type": "text", "text": "segundo"}]}, doc["version"])
    assert [x["id"] for x in b.buscar(store, "segundo")] == ["s1"]
    store.delete("runs", "r1", store.get("runs", "r1")["version"])  # type: ignore[index]
    assert b.buscar(store, "segundo") == []


def test_busquedas_a_la_vez_mientras_se_crean_runs(tmp_path: Path) -> None:
    # Sin candado, dos hilos chocaban en la caché («dictionary changed size»).
    import sys
    import threading

    store = Store(tmp_path / "t.db")
    _sesion(store, "s1", "x", "2026-11-20T09:00:00Z")
    b = Buscador()
    errores: list[BaseException] = []
    parar = threading.Event()

    def buscar() -> None:
        while not parar.is_set():
            try:
                b.buscar(store, "algo")
            except BaseException as exc:
                errores.append(exc)

    previo = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        hilos = [threading.Thread(target=buscar) for _ in range(4)]
        for t in hilos:
            t.start()
        for i in range(60):
            _run(store, f"r{i}", "s1", "p", f"texto {i}")
            if i:  # borrar también: sin candado, el `del` de la caché chocaba (KeyError)
                store.delete("runs", f"r{i - 1}", store.get("runs", f"r{i - 1}")["version"])  # type: ignore[index]
        parar.set()
        for t in hilos:
            t.join()
    finally:
        sys.setswitchinterval(previo)
    assert errores == []
