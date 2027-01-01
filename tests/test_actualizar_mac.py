"""Actualizarse sola en macOS, con launchd simulado. Sin un Mac: `sys.platform` se finge y
`launchctl` es un doble que, como el de verdad, sigue usando la definición que cargó hasta que se
descarga y se vuelve a cargar el servicio."""

from __future__ import annotations

import plistlib
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from bandeja import actualizacion as act
from bandeja import actualizador, instalar
from bandeja.config import Config
from bandeja.store import Store

NUEVO, VIEJO = "a" * 40, "b" * 40
BAJAR, BUSCAR = actualizador.bajar, actualizador.buscar  # las de verdad


class Launchd:
    """Lo cargado en launchd: `etiqueta → definición`, tal como estaba el plist al cargarlo."""

    def __init__(self) -> None:
        self.cargados: dict[str, dict[str, Any]] = {}
        self.llamadas: list[list[str]] = []
        self.al_cargar: list[str] = []  # etiquetas, cada vez que se carga una
        self.ocupado = 0  # veces que `bootstrap` contesta que el `bootout` no ha acabado
        self.procesos = ""  # lo que contesta `ps`
        self.ps_falla = False

    def __call__(
        self, argv: Sequence[str], timeout: float = 30.0
    ) -> subprocess.CompletedProcess[str]:
        orden = list(argv)
        self.llamadas.append(orden)
        rc, salida, error = 0, "", ""
        if orden[0] == "ps":
            rc, salida = (1, "") if self.ps_falla else (0, self.procesos)
        elif orden[:2] == ["launchctl", "bootstrap"]:
            datos = plistlib.loads(Path(orden[3]).read_bytes())
            if self.ocupado:
                self.ocupado -= 1
                rc, error = 37, "Operation already in progress"
            elif datos["Label"] in self.cargados:
                rc, error = 5, "Input/output error"
            else:
                self.cargados[datos["Label"]] = datos
                self.al_cargar.append(datos["Label"])
        elif orden[:2] in (["launchctl", "bootout"], ["launchctl", "print"]):
            etiqueta = orden[2].rpartition("/")[2]
            if etiqueta not in self.cargados:
                rc, error = 3, "No such process"
            elif orden[1] == "bootout":
                del self.cargados[etiqueta]
        return subprocess.CompletedProcess(orden, rc, salida, error)


@pytest.fixture(autouse=True)
def mac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Launchd:
    monkeypatch.setenv("BANDEJA_BASE", str(tmp_path / "base"))
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    monkeypatch.setenv("UV_TOOL_BIN_DIR", str(tmp_path / "bin"))
    monkeypatch.delenv("BANDEJA_UNIDAD", raising=False)
    launchd = Launchd()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(instalar, "ejecutar", launchd)
    monkeypatch.setattr(act, "commit_instalado", lambda: VIEJO)
    monkeypatch.setattr(act, "repositorio", lambda: "https://github.com/x/y")
    monkeypatch.setattr(act.shutil, "which", lambda n: f"/usr/bin/{n}")
    monkeypatch.setattr(actualizador.time, "sleep", lambda _: None)
    return launchd


def _servicio_instalado(launchd: Launchd, tmp_path: Path) -> bytes:
    """Como lo deja `bandeja init` en un Mac."""
    plist = instalar.ruta_plist()
    plist.parent.mkdir(parents=True, exist_ok=True)
    contenido = instalar.texto_plist(tmp_path / "config.toml", "/usr/bin", tmp_path / "log")
    plist.write_bytes(contenido)
    launchd(["launchctl", "bootstrap", "gui/501", str(plist)])
    return contenido


def _programa(plist: Path) -> list[str]:
    orden: list[str] = plistlib.loads(plist.read_bytes())["ProgramArguments"]
    return orden


def test_nace_apagado_aunque_todo_lo_demas_este(mac: Launchd, tmp_path: Path) -> None:
    antes = _servicio_instalado(mac, tmp_path)
    assert "Mac" in act.motivo_no_disponible(mac)
    assert act.decidir(True, mac) == act.motivo_no_disponible(mac)
    act.al_arrancar(mac)
    resumen = act.resumen("1.0.0", mac)
    assert not resumen["disponible"] and not resumen["pregunta"]
    assert instalar.ruta_plist().read_bytes() == antes
    assert not act.ruta_temporizador().exists()
    assert act.config_del_servicio() is None and not act.por_lanzador()


def test_sin_el_servicio_cargado_no_se_puede(mac: Launchd, tmp_path: Path) -> None:
    _servicio_instalado(mac, tmp_path)
    act.guardar_estado(en_mac=True)
    assert act.motivo_no_disponible(mac) == ""
    mac.cargados.clear()
    assert "arranque automático" in act.motivo_no_disponible(mac)


def test_el_si_deja_el_servicio_por_el_enlace_y_un_agente_que_pasa(
    mac: Launchd, tmp_path: Path
) -> None:
    antes = _servicio_instalado(mac, tmp_path)
    act.guardar_estado(en_mac=True)
    assert act.decidir(True, mac) == ""

    servicio = _programa(instalar.ruta_plist())
    assert servicio == [str(act.lanzador()), "--config", str(tmp_path / "config.toml"), "serve"]
    # Decir que sí no reinicia: el servicio cargado sigue siendo el de antes.
    assert mac.al_cargar.count(instalar.ETIQUETA) == 1

    agente = mac.cargados[instalar.ETIQUETA_ACTUALIZAR]
    assert agente["ProgramArguments"][0] == str(act.lanzador())
    assert agente["ProgramArguments"][-2:] == ["actualizar", "pasada"]
    assert agente["StartInterval"] == 600 and "PATH" in agente["EnvironmentVariables"]
    # Repetirlo no descarga un agente que ya está: podría estar a media pasada.
    assert act.preparar(mac) == ""
    assert mac.al_cargar.count(instalar.ETIQUETA_ACTUALIZAR) == 1

    act.decidir(False, mac)
    assert instalar.ruta_plist().read_bytes() == antes
    assert not act.ruta_temporizador().exists()
    assert instalar.ETIQUETA_ACTUALIZAR not in mac.cargados


def test_el_lanzador_sigue_el_enlace_sin_readlink_f(mac: Launchd, tmp_path: Path) -> None:
    """`readlink -f` no está en los macOS anteriores al 12.3."""
    version = tmp_path / "con espacios" / "v"
    (version / "bin").mkdir(parents=True)
    python = version / "bin" / "python"
    python.write_text('#!/bin/sh\necho "$0 $*"\n')
    python.chmod(0o755)
    act.apuntar(act.dir_versiones() / "actual", version)
    act._escribir_lanzador()
    assert "readlink" not in act.lanzador().read_text()
    salida = subprocess.check_output([str(act.lanzador()), "serve"], text=True).strip()
    assert salida == f"{python.resolve()} -m bandeja serve"


def test_desinstalar_no_deja_restos(mac: Launchd, tmp_path: Path) -> None:
    antes = _servicio_instalado(mac, tmp_path)
    (tmp_path / "bin").mkdir()
    orden = tmp_path / "bin" / "bandeja"
    orden.symlink_to("/x/.local/share/uv/tools/bandeja/bin/bandeja")
    act.guardar_estado(en_mac=True)
    assert act.decidir(True, mac) == ""
    act.soltar(mac)
    assert instalar.ruta_plist().read_bytes() == antes
    assert orden.readlink() == Path("/x/.local/share/uv/tools/bandeja/bin/bandeja")
    assert list(instalar.ruta_plist().parent.iterdir()) == [instalar.ruta_plist()]
    assert set(mac.cargados) == {instalar.ETIQUETA}


def test_soltar_durante_una_pasada_no_la_mata(mac: Launchd, tmp_path: Path) -> None:
    """`bootout` mata el proceso: a media pasada dejaría el cambio sin comprobar ni deshacer."""
    _servicio_instalado(mac, tmp_path)
    act.guardar_estado(en_mac=True)
    assert act.decidir(True, mac) == ""
    with actualizador._turno() as libre:
        assert libre
        act.decidir(False, mac)
    assert instalar.ETIQUETA_ACTUALIZAR in mac.cargados
    assert not act.ruta_temporizador().exists()


def test_reiniciar_vuelve_a_cargar_el_servicio_aunque_launchd_tarde(
    mac: Launchd, tmp_path: Path
) -> None:
    _servicio_instalado(mac, tmp_path)
    nueva = ["/nuevo", "serve"]
    act.guardar_estado(en_mac=True)
    act._cambiar_servicio(nueva, mac)
    mac.ocupado = 3
    actualizador.reiniciar()
    assert mac.cargados[instalar.ETIQUETA]["ProgramArguments"] == nueva


class Mundo:
    """Una instalación con el sí dado y un servidor que responde con lo que launchd tenga cargado:
    sin volver a cargar el plist, seguiría contestando la versión de antes."""

    def __init__(self, launchd: Launchd, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.launchd = launchd
        # Como de verdad: la de partida fuera y las que pone el actualizador en `versiones/`.
        self.vieja, self.nueva = tmp_path / "vieja", act.dir_versiones() / "nueva"
        self.vieja.mkdir()
        self.nueva.mkdir(parents=True)
        self.cfg = Config.model_validate({"data_dir": str(tmp_path / "datos")})
        Store(self.cfg.store_path).set("tasks", "T-1", {"title": "una"}, if_version=None)
        self.antes = _servicio_instalado(launchd, tmp_path)
        monkeypatch.setattr(sys, "prefix", str(self.vieja))
        act.guardar_estado(en_mac=True, canal="main")
        assert act.decidir(True, launchd) == ""
        self.falla = False
        monkeypatch.setattr(actualizador, "ESPERA_ARRANQUE_S", 0.2)
        monkeypatch.setattr(actualizador, "salud", self.salud)
        monkeypatch.setattr(actualizador, "probar", lambda *a: None)
        monkeypatch.setattr(actualizador, "bajar", lambda *a: NUEVO)
        monkeypatch.setattr(actualizador, "construir", lambda *a: self.nueva)
        monkeypatch.setattr(
            actualizador, "buscar", lambda *a: actualizador.Candidata(NUEVO, "main", False)
        )

    def corre(self) -> Path:
        programa = self.launchd.cargados[instalar.ETIQUETA]["ProgramArguments"][0]
        if programa != str(act.lanzador()):  # la definición de antes: sigue la de partida
            return self.vieja.resolve()
        return (act.dir_versiones() / "actual").resolve()

    def salud(self, puerto: int) -> dict[str, Any] | None:
        nueva = self.corre() == self.nueva.resolve()
        if nueva and self.falla:
            return None
        return {
            "instalacion": actualizador.huella_instalacion(self.cfg.data_dir),
            "commit": NUEVO if nueva else VIEJO,
        }

    def pasada(self) -> str:
        return actualizador.pasada(self.cfg, None, "1.0.0", verde=lambda *_: True)


@pytest.fixture
def mundo(mac: Launchd, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mundo:
    return Mundo(mac, tmp_path, monkeypatch)


def test_pasa_a_la_version_nueva(mundo: Mundo) -> None:
    assert mundo.corre() == mundo.vieja.resolve()
    mundo.pasada()
    assert mundo.corre() == mundo.nueva.resolve()
    assert act.leer_estado()["ultimo"]["resultado"] == "actualizada"


def test_si_la_nueva_no_arranca_vuelve_a_la_anterior(mundo: Mundo) -> None:
    mundo.falla = True
    mundo.pasada()
    assert mundo.corre() == mundo.vieja.resolve()
    assert act.leer_estado()["ultimo"]["resultado"] == "vuelta"


@pytest.mark.parametrize("apagado", [False, True])
def test_reinstalar_tras_actualizarse_sola_devuelve_el_servicio(
    mundo: Mundo, tmp_path: Path, apagado: bool
) -> None:
    """Con el ajuste ya apagado (`mac no`) también: si no, el servicio seguiría en la versión de
    `versiones/` y el instalador diría que actualizó sin haber cambiado nada."""
    from bandeja import cli

    config = tmp_path / "config.toml"
    config.write_text(f'data_dir = "{mundo.cfg.data_dir}"\n')
    base = ["--config", str(config), "actualizar"]
    mundo.pasada()
    assert mundo.corre() == mundo.nueva.resolve()
    if apagado:
        assert cli.main([*base, "mac", "no"]) == 0
        assert mundo.corre() == mundo.nueva.resolve()  # apagar no vuelve atrás por su cuenta
    assert cli.main([*base, "soltar"]) == 0
    actualizador.reiniciar()  # lo que hace el instalador: volver a cargar el plist
    assert mundo.corre() == mundo.vieja.resolve()  # donde `uv` deja la que acaba de instalar
    assert instalar.ruta_plist().read_bytes() == mundo.antes


def _git(cwd: Path, *args: str) -> None:
    quien = ["-c", "user.name=ci", "-c", "user.email=ci@example.com"]
    subprocess.run(["git", *quien, *args], cwd=cwd, check=True, capture_output=True)


def _clave(ruta: Path) -> str:
    orden = ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(ruta)]
    subprocess.run(orden, check=True)
    return " ".join(ruta.with_suffix(".pub").read_text().split()[:2])


@pytest.mark.parametrize("quien", ["quien debe", "otra clave", "nadie"])
def test_solo_pasa_a_una_version_con_firma_valida(
    mundo: Mundo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quien: str
) -> None:
    """Con el `git` de verdad, de la etiqueta publicada a la instalada."""
    origen = tmp_path / "origen"
    origen.mkdir()
    _git(origen, "init", "-q")
    _git(origen, "commit", "-qm", "uno", "--allow-empty")
    buena, ajena = tmp_path / "buena", tmp_path / "ajena"
    publica = _clave(buena)
    _clave(ajena)
    firmantes = tmp_path / "firmantes"
    firmantes.write_text(f'release namespaces="git" {publica}\n')
    if quien == "nadie":
        _git(origen, "tag", "v1.0.1")
    else:
        clave = buena if quien == "quien debe" else ajena
        ajustes = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={clave}"]
        _git(origen, *ajustes, "tag", "-s", "-m", "v1.0.1", "v1.0.1")

    monkeypatch.setattr(actualizador, "bajar", BAJAR)
    monkeypatch.setattr(actualizador, "buscar", BUSCAR)
    monkeypatch.setattr(act, "firmantes", lambda: firmantes)
    monkeypatch.setattr(act, "repositorio", lambda: str(origen))
    orden = ["git", "rev-parse", "HEAD"]
    sha = subprocess.check_output(orden, cwd=origen, text=True).strip()
    salud = mundo.salud
    monkeypatch.setattr(
        actualizador,
        "salud",
        lambda p: (v := salud(p)) and {**v, "commit": sha if v["commit"] == NUEVO else VIEJO},
    )
    act.guardar_estado(canal="publicadas")
    mundo.pasada()
    if quien == "quien debe":
        assert mundo.corre() == mundo.nueva.resolve()
        assert act.leer_estado()["ultimo"]["version"] == "v1.0.1"
    else:
        assert mundo.corre() == mundo.vieja.resolve()
        assert act.leer_estado()["ultimo"]["resultado"] == "aplazada"


def test_no_borra_una_version_que_usa_algo_en_marcha(mac: Launchd) -> None:
    carpeta = act.dir_versiones()
    for n in range(actualizador.GUARDADAS + 2):
        (carpeta / f"v{n}").mkdir(parents=True)
        (carpeta / f"v{n}" / act.MARCA_COMMIT).write_text("x")
    todas = sorted(p.name for p in carpeta.glob("v*"))
    mac.ps_falla = True  # sin saber qué corre no se borra nada
    actualizador.podar()
    assert sorted(p.name for p in carpeta.glob("v*")) == todas
    mac.ps_falla = False
    mac.procesos = "\n".join(f"{carpeta}/{n}/bin/python -m algo" for n in todas)
    actualizador.podar()
    assert sorted(p.name for p in carpeta.glob("v*")) == todas
    mac.procesos = ""
    actualizador.podar()
    assert len(list(carpeta.glob("v*"))) == actualizador.GUARDADAS


@pytest.mark.parametrize(("sistema", "cuenta"), [("darwin", True), ("linux", False)])
def test_en_mac_una_conversacion_en_marcha_cuenta_como_ocupada(
    monkeypatch: pytest.MonkeyPatch, sistema: str, cuenta: bool
) -> None:
    """En Mac un reinicio la cortaría; en Linux sigue en su scope de systemd."""
    monkeypatch.setattr(sys, "platform", sistema)
    monkeypatch.setattr(act, "OCUPANTES", [])
    act.ocupan_los_runs(lambda: True)
    assert act.ocupada() is cuenta


def test_la_orden_para_encenderlo_en_mac(
    mac: Launchd, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from bandeja import cli

    antes = _servicio_instalado(mac, tmp_path)
    config = tmp_path / "config.toml"
    config.write_text(f'data_dir = "{tmp_path / "datos"}"\n')
    base = ["--config", str(config), "actualizar"]
    assert cli.main([*base, "mac", "si"]) == 0
    assert act.leer_estado()["en_mac"] is True
    assert cli.main([*base, "activar"]) == 0
    assert act.ruta_temporizador().exists()
    assert cli.main([*base, "mac", "no"]) == 0
    assert instalar.ruta_plist().read_bytes() == antes
    assert not act.ruta_temporizador().exists() and "en_mac" not in act.leer_estado()
    assert cli.main([*base, "mac"]) != 0
    assert cli.main([*base, "canal", "si"]) != 0
