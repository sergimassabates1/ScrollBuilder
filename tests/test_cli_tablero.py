import json
from pathlib import Path

import pytest

from bandeja.cli import main
from bandeja.cli_tablero import db_path
from bandeja.store import Store

FIX = Path(__file__).parent / "fixtures" / "tablero_min"


@pytest.fixture(autouse=True)
def _db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "t.db"
    monkeypatch.setenv("BANDEJA_DB", str(db))
    monkeypatch.delenv("BANDEJA_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))  # sin config: la de serie
    return db


def _out(capsys: pytest.CaptureFixture[str]) -> object:
    return json.loads(capsys.readouterr().out)


def test_cli_set_get_roundtrip(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["tablero", "set", "--coll", "tasks", "--id", "A", "--data", '{"x": "ñ"}']) == 0
    assert _out(capsys) == {"id": "A", "version": 1, "data": {"x": "ñ"}}
    assert main(["tablero", "get", "--coll", "tasks", "--id", "A"]) == 0
    assert _out(capsys) == {"id": "A", "version": 1, "data": {"x": "ñ"}}


def test_cli_update_con_fichero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["tablero", "set", "--coll", "tasks", "--id", "A", "--data", '{"x": 1}'])
    capsys.readouterr()
    f = tmp_path / "d.json"
    f.write_text('{"y": 2}')
    code = main(
        [
            "tablero",
            "update",
            "--coll",
            "tasks",
            "--id",
            "A",
            "--data",
            f"@{f}",
            "--if-version",
            "1",
        ]
    )
    assert code == 0
    assert _out(capsys) == {"id": "A", "version": 2, "data": {"x": 1, "y": 2}}


def test_cli_no_escribe_conversaciones_gasto_ni_permisos(
    tmp_path: Path, _db: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Sin esto, una sesión quitaba el límite por proyecto reescribiendo su gasto."""
    store = Store(_db)
    cerrados = [("runs", "r1"), ("sessions", "s1"), ("config", "permisos"), ("config", "git")]
    for coll, doc_id in cerrados:
        store.set(coll, doc_id, {"x": 1}, None)
    dump = tmp_path / "dump"
    for coll, doc_id in cerrados:
        destino = ["--coll", coll, "--id", doc_id]
        for orden in (
            ["update", *destino, "--data", "{}", "--if-version", "1"],
            ["set", *destino, "--data", "{}", "--if-version", "1"],
            ["delete", *destino, "--if-version", "1"],
            ["set", "--coll", coll, "--id", doc_id, "--data", "{}"],
        ):
            assert main(["tablero", *orden]) == 2, (coll, orden)
        lote = [
            {"op": "set", "collection": coll, "doc_id": "nuevo" if coll != "config" else doc_id}
        ]
        assert main(["tablero", "batch", "--data", json.dumps(lote)]) == 2
        (dump / coll).mkdir(parents=True, exist_ok=True)
        (
            dump / coll / "otro.json" if coll != "config" else dump / coll / f"{doc_id}.json"
        ).write_text("{}")
        assert main(["tablero", "importar", str(dump)]) == 2
        next((dump / coll).glob("*.json")).unlink()
        assert store.get(coll, doc_id) == {"id": doc_id, "version": 1, "data": {"x": 1}}
        capsys.readouterr()
        assert main(["tablero", "get", *destino]) == 0  # leer sigue valiendo


def test_cli_importar_restaura_conversaciones_en_un_store_nuevo(tmp_path: Path, _db: Path) -> None:
    for coll in ("runs", "sessions"):
        (tmp_path / "dump" / coll).mkdir(parents=True)
        (tmp_path / "dump" / coll / "a.json").write_text("{}")
    assert main(["tablero", "importar", str(tmp_path / "dump")]) == 0
    assert Store(_db).get("runs", "a") is not None


def test_cli_conflicto_sale_3(capsys: pytest.CaptureFixture[str]) -> None:
    main(["tablero", "set", "--coll", "tasks", "--id", "A", "--data", "{}"])
    capsys.readouterr()
    code = main(
        ["tablero", "update", "--coll", "tasks", "--id", "A", "--data", "{}", "--if-version", "5"]
    )
    assert code == 3
    assert json.loads(capsys.readouterr().err) == {"error": "version", "current": 1}


def test_cli_query_where(capsys: pytest.CaptureFixture[str]) -> None:
    main(["tablero", "importar", str(FIX)])
    capsys.readouterr()
    assert main(["tablero", "query", "--coll", "tasks", "--where", "owner", "==", "yo"]) == 0
    assert [d["id"] for d in _out(capsys)] == ["T-2"]  # type: ignore[attr-defined]


def test_cli_batch(capsys: pytest.CaptureFixture[str]) -> None:
    writes = [
        {"op": "set", "collection": "tasks", "doc_id": "A", "data": {}},
        {"op": "set", "collection": "tasks", "doc_id": "B", "data": {}},
    ]
    assert main(["tablero", "batch", "--data", json.dumps(writes)]) == 0
    assert [d["id"] for d in _out(capsys)] == ["A", "B"]  # type: ignore[attr-defined]


def test_cli_list_out_dir(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["tablero", "importar", str(FIX)])
    capsys.readouterr()
    out = tmp_path / "dump"
    assert main(["tablero", "volcar", "--out-dir", str(out)]) == 0
    assert (out / "tasks" / "T-1.json").is_file()
    assert (out / "config" / "main.json").is_file()


def test_db_path_con_entorno(_db: Path) -> None:
    assert db_path() == _db


def test_db_path_sale_de_la_config_y_no_depende_de_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    datos = tmp_path / "datos"
    datos.mkdir()
    conf = tmp_path / "c.toml"
    conf.write_text(f'data_dir = "{datos}"\n', encoding="utf-8")
    monkeypatch.delenv("BANDEJA_DB")
    monkeypatch.setenv("BANDEJA_CONFIG", str(conf))
    rutas = set()
    for cwd in (tmp_path, datos, Path("/")):
        monkeypatch.chdir(cwd)
        rutas.add(db_path())
    assert rutas == {datos / "tablero.db"}


def test_cli_error_legible(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["tablero", "set", "--coll", "tasks", "--id", "../x", "--data", "{}"])
    assert code == 2
    assert json.loads(capsys.readouterr().err)["error"] == "invalido"


# --- colecciones privadas y documentos protegidos que declara una extensión ------------------


@pytest.fixture
def con_extension(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    conf = tmp_path / "c.toml"
    conf.write_text('extensiones = ["ext_de_prueba:cerrada"]\n', encoding="utf-8")
    monkeypatch.setenv("BANDEJA_CONFIG", str(conf))


def _inicial(capsys: pytest.CaptureFixture[str]) -> None:
    store = Store(db_path())
    store.set("cuentas", "saldo", {"v": 1}, None)
    store.set("secretos", "clave", {"v": 1}, None)
    capsys.readouterr()


@pytest.mark.usefixtures("con_extension")
@pytest.mark.parametrize("accion", ["get", "list", "set", "update", "delete"])
def test_cli_rechaza_las_colecciones_privadas(
    accion: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _inicial(capsys)
    args = ["tablero", accion, "--coll", "secretos"]
    if accion != "list":
        args += ["--id", "clave"]
    if accion in ("set", "update"):
        args += ["--data", "{}"]
    assert main(args) == 2
    err = capsys.readouterr().err
    assert "secretos" in err and "solo la web" in err
    doc = Store(db_path()).get("secretos", "clave")
    assert doc is not None and doc["version"] == 1


@pytest.mark.usefixtures("con_extension")
def test_cli_query_rechaza_las_privadas(capsys: pytest.CaptureFixture[str]) -> None:
    _inicial(capsys)
    assert main(["tablero", "query", "--coll", "secretos", "--where", "v", "==", "1"]) == 2


@pytest.mark.usefixtures("con_extension")
@pytest.mark.parametrize(
    "args",
    [
        ["set", "--coll", "cuentas", "--id", "saldo", "--data", '{"v": 9}', "--if-version", "1"],
        ["update", "--coll", "cuentas", "--id", "saldo", "--data", '{"v": 9}', "--if-version", "1"],
        ["delete", "--coll", "cuentas", "--id", "saldo", "--if-version", "1"],
    ],
)
def test_cli_no_escribe_los_documentos_protegidos(
    args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    _inicial(capsys)
    assert main(["tablero", *args]) == 2
    assert "por su ruta" in capsys.readouterr().err
    doc = Store(db_path()).get("cuentas", "saldo")
    assert doc is not None and doc["version"] == 1 and doc["data"] == {"v": 1}


@pytest.mark.usefixtures("con_extension")
def test_cli_batch_con_un_protegido_se_rechaza_entero(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _inicial(capsys)
    writes = [
        {"op": "set", "collection": "tasks", "doc_id": "A", "data": {}},
        {"op": "update", "collection": "cuentas", "doc_id": "saldo", "data": {}, "if_version": 1},
    ]
    assert main(["tablero", "batch", "--data", json.dumps(writes)]) == 2
    capsys.readouterr()
    assert main(["tablero", "get", "--coll", "tasks", "--id", "A"]) == 0
    assert _out(capsys) is None


@pytest.mark.usefixtures("con_extension")
def test_cli_lee_los_protegidos_y_escribe_el_resto_de_la_coleccion(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _inicial(capsys)
    assert main(["tablero", "get", "--coll", "cuentas", "--id", "saldo"]) == 0
    capsys.readouterr()
    assert main(["tablero", "set", "--coll", "cuentas", "--id", "otra", "--data", "{}"]) == 0


def test_sin_extensiones_nada_esta_cerrado(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["tablero", "set", "--coll", "secretos", "--id", "x", "--data", "{}"]) == 0
    assert main(["tablero", "set", "--coll", "config", "--id", "niveles", "--data", "{}"]) == 0


def test_importar_vuelca_todo_sin_filtrar(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dump = tmp_path / "dump"
    (dump / "config").mkdir(parents=True)
    (dump / "config" / "reparto.json").write_text('{"vigente": {"pct": {"a": 1}}}')
    assert main(["tablero", "importar", str(dump)]) == 0
    capsys.readouterr()
    assert main(["tablero", "get", "--coll", "config", "--id", "reparto"]) == 0
    assert _out(capsys)["data"]["vigente"] == {"pct": {"a": 1}}  # type: ignore[index]


ENVUELTO = '{"timeline": {"timeline": [{"at": "2026-12-01T10:00:00Z", "status": "running"}]}}'


def test_cli_rechaza_timeline_envuelto_en_update_set_y_batch(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Una salida con la clave `timeline` pegada sin desenvolver no entra en una tarea."""
    main(["tablero", "set", "--coll", "tasks", "--id", "A", "--data", '{"x": 1}'])
    capsys.readouterr()
    base = ["tablero", "update", "--coll", "tasks", "--id", "A", "--if-version", "1"]
    assert main([*base, "--data", ENVUELTO]) == 2
    assert "timeline" in capsys.readouterr().err
    assert main([*base, "--data", '{"timeline": ["texto"]}']) == 2
    assert main(["tablero", "set", "--coll", "tasks", "--id", "B", "--data", ENVUELTO]) == 2
    lote = [{"op": "set", "collection": "tasks", "doc_id": "C", "data": json.loads(ENVUELTO)}]
    assert main(["tablero", "batch", "--data", json.dumps(lote)]) == 2
    capsys.readouterr()
    main(["tablero", "get", "--coll", "tasks", "--id", "A"])
    assert _out(capsys) == {"id": "A", "version": 1, "data": {"x": 1}}
    main(["tablero", "get", "--coll", "tasks", "--id", "C"])
    assert _out(capsys) is None


def test_cli_acepta_timeline_lista_y_borrarlo(capsys: pytest.CaptureFixture[str]) -> None:
    lista = '{"timeline": [{"at": "2026-12-01T10:00:00Z", "status": "running"}]}'
    assert main(["tablero", "set", "--coll", "tasks", "--id", "A", "--data", lista]) == 0
    capsys.readouterr()
    borrar = '{"timeline": {"__delete__": true}}'
    code = main(
        ["tablero", "update", "--coll", "tasks", "--id", "A", "--if-version", "1", "--data", borrar]
    )
    assert code == 0


def test_cli_falla_cerrado_si_bandeja_config_apunta_a_un_fichero_que_no_existe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """El run recibe `BANDEJA_CONFIG`; si el fichero no está, no se
    sabe qué cierran las extensiones y no se lee ni se escribe nada (antes valía la config de
    serie, es decir, todo abierto)."""
    monkeypatch.setenv("BANDEJA_CONFIG", str(tmp_path / "no-esta.json"))
    for args in (
        ["tablero", "set", "--coll", "personas", "--id", "x", "--data", "{}"],
        ["tablero", "list", "--coll", "personas"],
        ["tablero", "set", "--coll", "tasks", "--id", "A", "--data", "{}"],
        ["tablero", "get", "--coll", "tasks", "--id", "A"],
    ):
        assert main(args) == 2, args
        err = json.loads(capsys.readouterr().err)
        assert err["error"] == "invalido" and "no-esta.json" in err["detalle"]
    assert Store(db_path()).get("personas", "x") is None


def test_cli_sin_bandeja_config_y_sin_fichero_sigue_usando_la_config_de_serie(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["tablero", "set", "--coll", "tasks", "--id", "A", "--data", "{}"]) == 0


def _config_con_rota(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    conf = tmp_path / "rota.toml"
    conf.write_text(
        'extensiones = ["ext_de_prueba:cerrada", "paquete_que_no_importa.ext:extension"]\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("BANDEJA_CONFIG", str(conf))


def test_una_extension_que_no_importa_no_tumba_el_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """El paquete editable apuntaba a una carpeta que cambió de rama y todo `tablero`
    abortaba. Ahora se salta la que no carga, avisa por stderr y sigue leyendo y escribiendo."""
    Store(db_path()).set("gpu", "main", {"holder": None}, None)
    _config_con_rota(tmp_path, monkeypatch)
    assert main(["tablero", "get", "--coll", "gpu", "--id", "main"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["data"] == {"holder": None}
    assert "paquete_que_no_importa.ext:extension no carga" in captured.err
    assert main(["tablero", "set", "--coll", "tasks", "--id", "A", "--data", "{}"]) == 0


def test_con_una_extension_rota_se_siguen_cerrando_las_colecciones_que_cerro_antes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Saltarse una extensión no abre lo que cerraba: se usa la lista guardada la última vez que
    todas cargaron (falla cerrado)."""
    Store(db_path()).set("secretos", "clave", {"v": 1}, None)
    conf_buena = tmp_path / "c.toml"
    conf_buena.write_text('extensiones = ["ext_de_prueba:cerrada"]\n', encoding="utf-8")
    monkeypatch.setenv("BANDEJA_CONFIG", str(conf_buena))
    assert main(["tablero", "get", "--coll", "tasks", "--id", "A"]) == 0  # todas cargan: guarda
    capsys.readouterr()
    conf_rota = tmp_path / "rota.toml"
    conf_rota.write_text('extensiones = ["no_existe_ni_de_broma:x"]\n', encoding="utf-8")
    monkeypatch.setenv("BANDEJA_CONFIG", str(conf_rota))
    assert main(["tablero", "get", "--coll", "secretos", "--id", "clave"]) == 2
    assert "solo la web" in capsys.readouterr().err
    assert main(["tablero", "get", "--coll", "tasks", "--id", "A"]) == 0
