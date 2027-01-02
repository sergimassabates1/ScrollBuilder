"""Actualizarse sola: qué se instala y qué no, cuándo espera y cuándo vuelve atrás. Con systemd,
`git` remoto y servidor de mentira; la vuelta entera de verdad es `tests/real_actualizacion.py`."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from bandeja import actualizacion as act
from bandeja import actualizador, instalar
from bandeja.config import Config
from bandeja.store import Store

# Antes de cambiar HOME: sin la caché de siempre, `uv` tendría que volver a bajarlo todo.
CARPETAS_UV = {
    nombre: subprocess.check_output(["uv", *orden, "dir"], text=True).strip()
    for nombre, orden in (("UV_CACHE_DIR", ["cache"]), ("UV_PYTHON_INSTALL_DIR", ["python"]))
}


@pytest.fixture(autouse=True)
def aislado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANDEJA_BASE", str(tmp_path / "base"))
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    monkeypatch.setenv("UV_TOOL_BIN_DIR", str(tmp_path / "bin"))


def _git(cwd: Path, *args: str) -> None:
    quien = ["-c", "user.name=ci", "-c", "user.email=ci@example.com"]
    subprocess.run(["git", *quien, *args], cwd=cwd, check=True, capture_output=True)


def _clave(ruta: Path) -> str:
    orden = ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(ruta)]
    subprocess.run(orden, check=True)
    return " ".join(ruta.with_suffix(".pub").read_text().split()[:2])


def test_solo_se_instala_la_etiqueta_que_firmo_quien_debe(tmp_path: Path) -> None:
    repo = tmp_path / "origen"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "commit", "-qm", "uno", "--allow-empty")
    buena, ajena = tmp_path / "buena", tmp_path / "ajena"
    publica = _clave(buena)
    _clave(ajena)
    firmantes = tmp_path / "firmantes"
    firmantes.write_text(f'release namespaces="git" {publica}\n')

    def firmar(etiqueta: str, clave: Path) -> None:
        ajustes = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={clave}"]
        _git(repo, *ajustes, "tag", "-s", "-m", etiqueta, etiqueta)

    firmar("v1.0.0", buena)
    firmar("v1.0.1", ajena)
    _git(repo, "tag", "v1.0.2")  # sin firma
    # Una firmada de antes, publicada otra vez con un número más alto.
    _git(repo, "update-ref", "refs/tags/v9.0.0", "refs/tags/v1.0.0")

    actualizador.verificar_firma(repo, "v1.0.0", firmantes)
    for mala in ("v1.0.1", "v1.0.2", "v9.0.0"):
        with pytest.raises(actualizador.Aplazada):
            actualizador.verificar_firma(repo, mala, firmantes)
    firmantes.write_text("# nadie\n")
    with pytest.raises(actualizador.Aplazada):
        actualizador.verificar_firma(repo, "v1.0.0", firmantes)


@pytest.mark.parametrize("tipo", ["PGP SIGNATURE", "SIGNED MESSAGE"])
def test_una_firma_que_no_es_ssh_no_vale(tmp_path: Path, tipo: str) -> None:
    repo = tmp_path / "origen"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "commit", "-qm", "uno", "--allow-empty")
    firmantes = tmp_path / "firmantes"
    firmantes.write_text(f'release namespaces="git" {_clave(tmp_path / "buena")}\n')
    # El verificador de la persona, que daría por buena una clave ajena de su llavero.
    confiado = tmp_path / "gpg"
    confiado.write_text(
        "#!/bin/sh\ncat > /dev/null\n"
        "printf '[GNUPG:] NEWSIG\\n[GNUPG:] GOODSIG 0 x\\n[GNUPG:] TRUST_ULTIMATE 0\\n'\n"
    )
    confiado.chmod(0o755)
    casa = tmp_path / "casa"
    casa.mkdir(exist_ok=True)
    (casa / ".gitconfig").write_text(
        f'[gpg]\n\tprogram = {confiado}\n[gpg "x509"]\n\tprogram = {confiado}\n'
    )
    mensaje = f"v1.0.0\n-----BEGIN {tipo}-----\n\nabc\n-----END {tipo}-----\n"
    _git(repo, "tag", "-a", "-m", mensaje, "v1.0.0")

    with pytest.raises(actualizador.Aplazada):
        actualizador.verificar_firma(repo, "v1.0.0", firmantes)


SHA, PADRE = "a" * 40, "b" * 40


@pytest.mark.parametrize(
    ("ci", "pasos", "local_en", "arbol_padre", "verde"),
    [
        ("success", 0, None, "t", True),
        (None, 0, None, "t", False),  # GitHub no lo ejecutó y nadie comprobó
        (None, 0, SHA, "t", True),
        (None, 0, PADRE, "t", True),  # la unión tiene el mismo código que la rama comprobada
        (None, 0, PADRE, "otro", False),  # otro código
        ("failure", 3, SHA, "t", False),  # salió rojo de verdad: no lo tapa nada
        ("failure", 0, SHA, "t", True),  # ni arrancó (sin presupuesto)
        ("en marcha", 0, SHA, "t", False),  # GitHub aún puede decir que no
        ("cancelled", 0, SHA, "t", False),
        ("timed_out", 0, SHA, "t", False),
    ],
)
def test_main_solo_con_las_comprobaciones_en_verde(
    ci: str | None, pasos: int, local_en: str | None, arbol_padre: str, verde: bool
) -> None:
    def pedir(ruta: str) -> Any:
        if "workflows/ci.yml" in ruta:
            run = {
                "id": 1,
                "event": "push",
                "head_sha": SHA,
                "conclusion": None if ci == "en marcha" else ci,
            }
            return {"workflow_runs": [run] if ci else []}
        if ruta.endswith("/jobs"):
            return {"jobs": [{"conclusion": "failure", "steps": [{}] * pasos}]}
        if ruta.endswith(f"git/commits/{SHA}"):
            return {"tree": {"sha": "t"}, "parents": [{"sha": PADRE}]}
        if ruta.endswith(f"git/commits/{PADRE}"):
            return {"tree": {"sha": arbol_padre}, "parents": []}
        if ruta.endswith("/pulls"):
            return []
        estado = [{"context": "ci-local", "state": "success"}]
        return {"statuses": estado if local_en and f"/{local_en}/" in ruta else []}

    assert actualizador.ci_verde("https://github.com/x/y", SHA, pedir) is verde


NOTA = f"**Fusionado con CI local**, no con GitHub Actions.\n\n- Por qué: … del commit `{PADRE}`."


@pytest.mark.parametrize(
    ("autor", "nota", "fusion", "arbol_padre", "local", "verde"),
    [
        ("OWNER", NOTA, SHA, "t", None, True),
        ("NONE", NOTA, SHA, "t", None, False),  # la puede escribir cualquiera en un repo público
        ("OWNER", NOTA, SHA, "otro", None, False),  # lo probado no es lo que entró
        ("OWNER", NOTA, "c" * 40, "t", None, False),  # nota de otra fusión
        ("OWNER", NOTA.replace(PADRE, "c" * 40), SHA, "t", None, False),  # probó otro commit
        ("OWNER", f"> {NOTA}", SHA, "t", None, False),  # la cita, no es la nota
        ("OWNER", NOTA, SHA, "t", (SHA, "failure"), False),  # las pruebas salieron en rojo
        ("OWNER", NOTA, SHA, "t", (PADRE, "error"), False),
        ("OWNER", NOTA, SHA, "otro", (PADRE, "failure"), False),
    ],
)
def test_main_vale_la_nota_de_fusion_del_dueno_sobre_el_mismo_codigo(
    autor: str,
    nota: str,
    fusion: str,
    arbol_padre: str,
    local: tuple[str, str] | None,
    verde: bool,
) -> None:
    """Si la nota no se leyera, la app no recibiría lo fusionado sin CI de GitHub; si se leyera de
    más, instalaría código que nadie probó."""

    def pedir(ruta: str) -> Any:
        if "workflows/ci.yml" in ruta:
            return {"workflow_runs": []}
        if ruta.endswith(f"git/commits/{SHA}"):
            return {"tree": {"sha": "t"}, "parents": [{"sha": PADRE}]}
        if ruta.endswith(f"git/commits/{PADRE}"):
            return {"tree": {"sha": arbol_padre}, "parents": []}
        if ruta.endswith(f"commits/{SHA}/pulls"):
            return [{"number": 7, "merge_commit_sha": fusion, "head": {"sha": PADRE}}]
        if "issues/7/comments" in ruta:
            return [{"author_association": autor, "body": nota}]
        if local and f"/{local[0]}/" in ruta:
            return {"statuses": [{"context": "ci-local", "state": local[1]}]}
        return {"statuses": []}

    assert actualizador.ci_verde("https://github.com/x/y", SHA, pedir) is verde


class Mundo:
    """Una instalación preparada: la versión `vieja` puesta y un servidor que responde según el
    enlace. `falla` es lo que hace la versión nueva al arrancar de verdad."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.vieja, self.nueva = tmp_path / "vieja", tmp_path / "nueva"
        self.vieja.mkdir()
        self.nueva.mkdir()
        self.cfg = Config.model_validate({"data_dir": str(tmp_path / "datos")})
        Store(self.cfg.store_path).set("tasks", "T-1", {"title": "una"}, if_version=None)
        act.apuntar(act.dir_versiones() / "actual", self.vieja)
        act.guardar_estado(consentimiento="si", canal="main", repo="https://github.com/x/y")
        self.unidad = instalar.ruta_unidad()
        self.unidad.parent.mkdir(parents=True)
        self.unidad.write_text(f"[Service]\nExecStart={act.lanzador()} serve\n")
        self.falla = self.ocupada = self.pierde = False
        self.reinicios = 0
        monkeypatch.setattr(actualizador, "ESPERA_ARRANQUE_S", 0.2)
        monkeypatch.setattr(actualizador.time, "sleep", lambda _: None)
        monkeypatch.setattr(actualizador, "salud", self.salud)
        monkeypatch.setattr(actualizador, "reiniciar", self.reiniciar)
        monkeypatch.setattr(actualizador, "probar", lambda *a: None)
        monkeypatch.setattr(actualizador, "bajar", lambda *a: SHA)
        monkeypatch.setattr(actualizador, "construir", lambda *a: self.nueva)
        monkeypatch.setattr(
            actualizador, "buscar", lambda *a: actualizador.Candidata(SHA, "main", False)
        )

    def puesta(self) -> Path:
        return (act.dir_versiones() / "actual").resolve()

    def salud(self, puerto: int) -> dict[str, Any] | None:
        nueva = self.puesta() == self.nueva.resolve()
        if nueva and self.falla:
            return None
        return {
            "instalacion": actualizador.huella_instalacion(self.cfg.data_dir),
            "commit": SHA if nueva else PADRE,
            "ocupada": self.ocupada,
        }

    def reiniciar(self) -> None:
        self.reinicios += 1
        if self.pierde and self.puesta() == self.nueva.resolve():
            with Store(self.cfg.store_path)._conn() as con:
                con.execute("DELETE FROM docs")

    def pasada(self, verde: bool = True) -> str:
        return actualizador.pasada(self.cfg, None, "1.0.0", verde=lambda *_: verde)


@pytest.fixture
def mundo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mundo:
    return Mundo(tmp_path, monkeypatch)


@pytest.mark.parametrize(
    ("instalado", "verdes", "malas", "de_la_cola", "elegido"),
    [
        ("A", "B", "", False, "B"),  # la punta sin probar no tapa al verde de debajo
        ("A", "BD", "", False, "D"),  # la punta verde, como siempre
        ("A", "ABC", "", False, "C"),  # el verde más reciente
        ("A", "A", "", False, None),  # nada verde por encima del instalado
        ("C", "AB", "", False, None),  # nunca se vuelve atrás
        ("A", "BL", "", False, "B"),  # la rama fusionada no es la línea principal
        ("A", "BC", "C", False, None),  # por debajo de uno que ya falló no se baja
        ("A", "B", "", True, "B"),  # lo que puso la cola ya está en main: no se atasca
        ("X", "B", "", True, None),  # lo de la cola aún no está en main
    ],
)
def test_main_instala_el_ultimo_verde_aunque_la_punta_no_lo_este(
    mundo: Mundo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    instalado: str,
    verdes: str,
    malas: str,
    de_la_cola: bool,
    elegido: str | None,
) -> None:
    """Los cambios subidos directos a `main` no dejan estado: mirando solo la punta, la app no se
    actualizaría mientras haya uno encima."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    quien = ["-c", "user.name=a", "-c", "user.email=a@example.com"]
    shas: dict[str, str] = {}

    def apuntar(nombre: str) -> None:
        orden = ["git", "rev-parse", "HEAD"]
        shas[nombre] = subprocess.check_output(orden, cwd=repo, text=True).strip()

    def commit(nombre: str) -> None:
        _git(repo, *quien, "commit", "-q", "--allow-empty", "-m", nombre)
        apuntar(nombre)

    # A · B · C (fusiona la rama L) · D. X sale de A y no llega a main.
    commit("A")
    _git(repo, "checkout", "-q", "-b", "cola")
    commit("X")
    _git(repo, "checkout", "-q", "main")
    commit("B")
    _git(repo, "checkout", "-q", "-b", "lado")
    commit("L")
    _git(repo, "checkout", "-q", "main")
    _git(repo, *quien, "merge", "-q", "--no-ff", "-m", "C", "lado")
    apuntar("C")
    commit("D")

    act.guardar_estado(repo=str(repo), malas=[shas[m] for m in malas])
    if de_la_cola:
        act.guardar_estado(de_la_cola=shas[instalado])
    monkeypatch.setattr(act, "commit_instalado", lambda: shas[instalado])
    monkeypatch.setattr(
        actualizador, "buscar", lambda *a: actualizador.Candidata(shas["D"], "main", False)
    )
    bajados: list[str] = []
    monkeypatch.setattr(actualizador, "bajar", lambda _, c, *a: bajados.append(c.id) or SHA)

    buenos = {shas[v] for v in verdes}
    actualizador.pasada(mundo.cfg, None, "1.0.0", verde=lambda _, sha: sha in buenos)

    assert bajados == ([shas[elegido]] if elegido else [])


def test_cambia_de_version(mundo: Mundo) -> None:
    mundo.pasada()
    assert mundo.puesta() == mundo.nueva.resolve()
    assert act.leer_estado()["ultimo"]["resultado"] == "actualizada"


@pytest.mark.parametrize("que", ["falla", "pierde"])
def test_si_falla_vuelve_sola_y_no_la_repite(mundo: Mundo, que: str) -> None:
    setattr(mundo, que, True)
    mundo.pasada()
    assert mundo.puesta() == mundo.vieja.resolve()
    assert act.leer_estado()["ultimo"]["resultado"] == "vuelta"
    reinicios = mundo.reinicios
    mundo.pasada()
    assert mundo.reinicios == reinicios


@pytest.mark.parametrize("porque", ["sin permiso", "ci en rojo", "algo abierto", "prueba", "firma"])
def test_no_toca_lo_que_corre(mundo: Mundo, porque: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def fallar(error: Exception) -> Any:
        def fn(*a: Any) -> Any:
            raise error

        return fn

    if porque == "sin permiso":
        act.guardar_estado(consentimiento=None)
    mundo.ocupada = porque == "algo abierto"
    if porque == "prueba":
        monkeypatch.setattr(actualizador, "probar", fallar(actualizador.Fallo("no arranca")))
    if porque == "firma":
        monkeypatch.setattr(actualizador, "bajar", fallar(actualizador.Aplazada("firma")))
    mundo.pasada(verde=porque != "ci en rojo")
    assert mundo.puesta() == mundo.vieja.resolve() and mundo.reinicios == 0


def test_un_no_dado_durante_la_pasada_la_para(
    mundo: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    def decir_que_no(*a: Any) -> None:
        act.guardar_estado(consentimiento="no")

    monkeypatch.setattr(actualizador, "probar", decir_que_no)
    mundo.pasada()
    assert mundo.puesta() == mundo.vieja.resolve() and mundo.reinicios == 0


def test_un_no_mientras_se_copia_la_base_tambien_la_para(
    mundo: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    copiar = actualizador.copiar_base

    def copiar_y_decir_que_no(*a: Any) -> None:
        copiar(*a)
        act.guardar_estado(consentimiento="no")

    monkeypatch.setattr(actualizador, "copiar_base", copiar_y_decir_que_no)
    mundo.pasada()
    assert mundo.puesta() == mundo.vieja.resolve() and mundo.reinicios == 0


@pytest.mark.parametrize("quien", ["_quitar_temporizador", "soltar"])
def test_el_no_queda_escrito_antes_de_tocar_el_servicio(
    mundo: Mundo, quien: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    if quien == "_quitar_temporizador":  # ya actualizada
        nueva = act.dir_versiones() / ("a" * 12)
        nueva.mkdir()
        act.apuntar(act.dir_versiones() / "actual", nueva)
    visto: list[str] = []
    monkeypatch.setattr(act, quien, lambda ejec: visto.append(act.leer_estado()["consentimiento"]))
    act.decidir(False)
    assert visto == ["no"]


@pytest.mark.parametrize("cuando", ["probando", "arrancando", "rearrancado"])
def test_repetir_el_instalador_durante_la_pasada_no_da_la_version_por_mala(
    mundo: Mundo, cuando: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def soltar(*a: Any) -> None:
        mundo.unidad.write_text("[Service]\nExecStart=/x/bin/bandeja serve\n")

    def reiniciar() -> None:
        mundo.reinicios += 1
        mundo.falla = True  # quien responde ya no es la nueva
        if cuando == "arrancando":
            soltar()
        else:  # la app del instalador ya volvió a preparar el enlace
            act.apuntar(act.dir_versiones() / "actual", mundo.vieja)

    if cuando == "probando":
        monkeypatch.setattr(actualizador, "probar", soltar)
    else:
        monkeypatch.setattr(actualizador, "reiniciar", reiniciar)
    mundo.pasada()
    assert mundo.puesta() == mundo.vieja.resolve()
    assert mundo.reinicios == (0 if cuando == "probando" else 1)
    estado = act.leer_estado()
    assert not estado.get("malas") and "en_curso" not in estado and "ultimo" not in estado


@pytest.mark.parametrize("cuando", ["bien", "mal"])
def test_instalar_mientras_se_prueba_no_se_pisa_ni_marca_la_version(
    mundo: Mundo, cuando: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El instalador ya terminó y la app volvió a preparar el lanzador antes de acabar la prueba."""

    def instalar_a_la_vez(*a: Any) -> None:
        act.guardar_estado(soltado=1)
        if cuando == "mal":
            raise actualizador.Fallo("la versión de ahora no podría leer sus datos")

    monkeypatch.setattr(actualizador, "probar", instalar_a_la_vez)
    mundo.pasada()
    assert mundo.puesta() == mundo.vieja.resolve() and mundo.reinicios == 0
    estado = act.leer_estado()
    assert not estado.get("malas") and not estado.get("probada")


def test_instalar_mientras_se_busca_el_verde_no_se_pisa(mundo: Mundo) -> None:
    """Si la foto de lo puesto se tomara después de mirar el CI, se cambiaría encima de lo que
    alguien acaba de instalar."""

    def verde(*a: Any) -> bool:
        act.guardar_estado(soltado=1)
        return True

    actualizador.pasada(mundo.cfg, None, "1.0.0", verde=verde)
    assert mundo.puesta() == mundo.vieja.resolve() and mundo.reinicios == 0
    assert not act.leer_estado().get("probada")


def test_anadir_la_voz_rehace_la_version_que_esperaba(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    construidas: list[str] = []

    def uv_sync(orden: list[str], *a: Any, **k: Any) -> subprocess.CompletedProcess[str]:
        construidas.append(" ".join(orden))
        Path(k["env"]["UV_PROJECT_ENVIRONMENT"]).mkdir(parents=True)
        return subprocess.CompletedProcess(orden, 0, "", "")

    monkeypatch.setattr(actualizador, "_run", uv_sync)
    monkeypatch.setattr(actualizador, "_lleva_el_codigo", lambda *a: True)
    for extras in ([], [], ["voz"]):
        nueva = actualizador.construir(tmp_path, "c" * 40, extras)
    assert len(construidas) == 2 and "--extra voz" in construidas[-1]
    act.apuntar(act.dir_versiones() / "actual", nueva)  # la que corre no se rehace
    assert actualizador.construir(tmp_path, "c" * 40, []) == nueva and len(construidas) == 2


def test_repetir_init_tras_actualizarse_no_se_sale_del_lanzador() -> None:
    config = Path("/x/config.toml")
    de_siempre = instalar.texto_unidad(config, "/usr/bin")
    assert str(act.lanzador()) not in de_siempre
    act.lanzador().parent.mkdir(parents=True)
    act.lanzador().write_text("#!/bin/sh\n")
    act.guardar_estado(orden_original=["/x/bandeja", "serve"])
    unidad = instalar.texto_unidad(config, "/usr/bin")
    assert f"ExecStart={act.lanzador()} --config /x/config.toml serve\n" in unidad
    act.guardar_estado(orden_original=None)  # soltado: el instalador escribe el suyo
    assert instalar.texto_unidad(config, "/usr/bin") == de_siempre


def test_una_pasada_cortada_a_medias_se_termina(mundo: Mundo) -> None:
    act.apuntar(act.dir_versiones() / "actual", mundo.nueva)
    en_curso = {"id": SHA, "desde": str(mundo.vieja), "hacia": str(mundo.nueva), "commit": SHA}
    act.guardar_estado(en_curso=en_curso, consentimiento="no")
    mundo.falla = True
    mundo.pasada()
    assert mundo.puesta() == mundo.vieja.resolve()
    assert "en_curso" not in act.leer_estado()


def test_el_si_pone_temporizador_y_el_no_lo_deja_como_estaba(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unidad = instalar.ruta_unidad()
    unidad.parent.mkdir(parents=True)
    antes = "[Service]\nExecStart=/x/.local/bin/bandeja --config /x/config.toml serve\n"
    unidad.write_text(antes)
    (tmp_path / "bin").mkdir()
    orden = tmp_path / "bin" / "bandeja"
    orden.symlink_to("/x/.local/share/uv/tools/bandeja/bin/bandeja")
    monkeypatch.setattr(act, "motivo_no_disponible", lambda ejec: "")
    llamadas: list[list[str]] = []

    def ejec(argv: Any, timeout: float = 30) -> subprocess.CompletedProcess[str]:
        llamadas.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, "", "")

    assert act.decidir(True, ejec) == ""
    assert f"ExecStart={act.lanzador()} --config /x/config.toml serve" in unidad.read_text()
    assert orden.resolve() == act.lanzador().resolve()
    temporizador = unidad.with_name("bandeja-actualizar.timer")
    assert temporizador.exists()
    assert not any("restart" in x for x in llamadas)  # decir que sí no reinicia nada

    act.decidir(False, ejec)
    assert unidad.read_text() == antes and not temporizador.exists()
    assert orden.readlink() == Path("/x/.local/share/uv/tools/bandeja/bin/bandeja")

    # Desactivar después de actualizarse no vuelve a la versión de partida.
    assert act.decidir(True, ejec) == ""
    nueva = act.dir_versiones() / ("a" * 12)
    nueva.mkdir()
    act.apuntar(act.dir_versiones() / "actual", nueva)
    act.decidir(False, ejec)
    assert not temporizador.exists() and act.leer_estado()["consentimiento"] == "no"
    assert f"ExecStart={act.lanzador()} " in unidad.read_text()
    assert orden.resolve() == act.lanzador().resolve()

    act.soltar(ejec)  # el instalador y desinstalar sí lo dejan como estaba
    assert unidad.read_text() == antes


def test_reinstalar_con_uv_no_deja_la_terminal_en_la_copia_vieja(
    mundo: Mundo, tmp_path: Path
) -> None:
    """`uv tool install` devuelve `bandeja` a su copia: con una vieja, `bandeja cola estado` daba
    «en producción» a lo que aún no estaba instalado."""
    (tmp_path / "bin").mkdir()
    orden, ajena = tmp_path / "bin" / "bandeja", tmp_path / "bin" / "scrollbuilder"
    de_uv = "/x/.local/share/uv/tools/bandeja/bin/bandeja"
    orden.symlink_to(de_uv)
    ajena.symlink_to("/x/otro/scrollbuilder")
    mundo.pasada()
    assert orden.readlink() == act.lanzador()
    assert ajena.readlink() == Path("/x/otro/scrollbuilder")
    assert act.leer_estado()["enlaces"] == {str(orden): de_uv}
    # Soltado por el instalador, el servicio ya no va por el enlace: la orden es la suya.
    act.apuntar(orden, Path(de_uv))
    mundo.unidad.write_text("[Service]\nExecStart=/x/.local/bin/bandeja serve\n")
    mundo.pasada()
    assert orden.readlink() == Path(de_uv)


def test_una_version_sin_modo_de_prueba_no_se_arranca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def arrancar(*a: Any) -> None:
        raise AssertionError("se arrancó")

    monkeypatch.setattr(actualizador, "ensayar", arrancar)
    cfg = Config.model_validate({"data_dir": str(tmp_path / "datos")})
    with pytest.raises(actualizador.Fallo):
        actualizador.probar(tmp_path / "sin-python", tmp_path, cfg, None, SHA)


def test_con_gh_no_se_gasta_el_cupo_sin_cuenta(monkeypatch: pytest.MonkeyPatch) -> None:
    ordenes: list[list[str]] = []

    def run(orden: list[str], *a: Any, **kw: Any) -> subprocess.CompletedProcess[str]:
        ordenes.append(orden)
        return subprocess.CompletedProcess(orden, 0, '{"ok": 1}', "")

    monkeypatch.setattr(actualizador, "_run", run)
    monkeypatch.setattr(actualizador.shutil, "which", lambda _: "/usr/bin/gh")
    assert actualizador._github("x/y/git/commits/abc") == {"ok": 1}
    assert ordenes == [["/usr/bin/gh", "api", "repos/x/y/git/commits/abc"]]


def test_un_websocket_abierto_cuenta_como_ocupada() -> None:
    from starlette.applications import Starlette
    from starlette.routing import WebSocketRoute
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocket

    async def eco(ws: WebSocket) -> None:
        await ws.accept()
        await ws.send_text(str(act.ocupada()))
        await ws.close()

    app = act.Conexiones(Starlette(routes=[WebSocketRoute("/ws", eco)]))
    with TestClient(app).websocket_connect("/ws") as ws:
        assert ws.receive_text() == "True"
    assert not app.hay()


def test_cada_commit_monta_su_codigo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Con `uv` de verdad: dos commits que solo tocan código, en la misma carpeta de descarga."""
    for nombre, valor in CARPETAS_UV.items():
        monkeypatch.setenv(nombre, valor)
    fuente = tmp_path / "fuente"
    paquete = fuente / "src" / "bandeja"
    paquete.mkdir(parents=True)
    (fuente / "pyproject.toml").write_text(
        '[project]\nname = "bandeja"\nversion = "1.0.0"\nrequires-python = ">=3.13"\n'
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
    )
    subprocess.run(["uv", "lock", "--project", str(fuente)], check=True, capture_output=True)
    _git(fuente, "init", "-q")

    def commit(texto: str) -> Path:
        (paquete / "__init__.py").write_text(f"QUE = {texto!r}\n")
        _git(fuente, "add", "-A")
        _git(fuente, "commit", "-qm", texto)
        orden = ["git", "rev-parse", "HEAD"]
        sha = subprocess.check_output(orden, cwd=fuente, text=True).strip()
        return actualizador.construir(fuente, sha, [])

    def montado(entorno: Path) -> str:
        orden = [str(entorno / "bin" / "python"), "-c", "import bandeja; print(bandeja.QUE)"]
        return subprocess.check_output(orden, text=True).strip()

    assert montado(commit("uno")) == "uno"
    segundo = commit("dos")
    assert montado(segundo) == "dos"

    # Una carpeta marcada con el código de otra versión (las que dejó el fallo) se rehace.
    # Con otro tamaño: en el mismo segundo, Python daría por bueno el `.pyc` de «dos».
    viejo = next(segundo.glob("lib/python*/site-packages/bandeja/__init__.py"))
    viejo.write_text("QUE = 'el de antes'\n")
    sha = (segundo / act.MARCA_COMMIT).read_text().strip()
    assert montado(actualizador.construir(fuente, sha, [])) == "dos"
