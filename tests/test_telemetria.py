"""Telemetría opt-in: apagada de serie, lista cerrada de eventos, nada de contenido."""

from __future__ import annotations

import http.client
import json
import re
import shutil
import stat
import subprocess
import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import __version__, instalar, telemetria
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store
from bandeja.telemetria import (
    EVENTOS,
    EventoInvalido,
    Responsable,
    Telemetria,
    cargar_responsable,
    validar,
)

PASS = "una-contraseña-larga"
RESP = Responsable(
    nombre="Ana Ejemplo",
    contacto="privacidad@ejemplo.com",
    endpoint="https://telemetria.ejemplo.com",
    encargado="Proveedor de ejemplo",
)
T0 = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


class Reloj:
    def __init__(self, ahora: datetime = T0) -> None:
        self.t = ahora

    def __call__(self) -> datetime:
        return self.t

    def avanza(self, **kw: float) -> None:
        self.t += timedelta(**kw)


class Falso:
    """Un servidor de pega: guarda lo que le llega y puede fallar."""

    def __init__(self) -> None:
        self.envios: list[tuple[str, bytes]] = []
        self.borrados: list[tuple[str, str]] = []
        self.falla = False
        self.falla_ids: set[str] = set()

    def leer(self, url: str) -> bytes:
        if self.falla:
            raise OSError("sin red")
        return json.dumps(
            {"plugins": {"competidores": {"instalaciones": 3, "favoritos": 1}, "ajeno": {}}}
        ).encode()

    def enviar(self, url: str, cuerpo: bytes) -> None:
        if self.falla:
            raise OSError("sin red")
        self.envios.append((url, cuerpo))

    def borrar(self, url: str, id_: str) -> None:
        if self.falla or id_ in self.falla_ids:
            raise OSError("sin red")
        self.borrados.append((url, id_))


def _tel(
    tmp: Path, falso: Falso | None = None, reloj: Reloj | None = None, resp: Responsable = RESP
) -> Telemetria:
    return Telemetria(tmp, responsable=resp, transporte=falso or Falso(), ahora=reloj or Reloj())


# --- apagada de serie ---------------------------------------------------------------------------


def test_el_paquete_trae_responsable_y_destino() -> None:
    """Con el fichero de serie la función existe: responsable, encargado y destino https.
    Sigue apagada hasta que la persona dice que sí."""
    r = cargar_responsable()
    assert r.completo
    assert r.endpoint.startswith("https://") and r.encargado
    assert "@" in r.contacto and r.nombre


def test_sin_destino_no_se_puede_activar_ni_se_pregunta(tmp_path: Path) -> None:
    t = _tel(tmp_path, resp=Responsable())
    assert not t.disponible and t.pregunta() is False
    with pytest.raises(ValueError, match="no trae a dónde enviar"):
        t.activar()
    assert t.estado() == "sin_decidir"


@pytest.mark.parametrize(
    "cambio",
    [
        {"endpoint": "http://telemetria.ejemplo.com"},  # solo https
        {"endpoint": "https://con espacio.com"},
        {"nombre": ""},
        {"contacto": ""},
        {"encargado": ""},
    ],
)
def test_responsable_incompleto_no_vale(cambio: dict[str, str]) -> None:
    r = Responsable(**{**RESP.__dict__, **cambio})
    assert not r.completo


def test_sin_activar_no_sale_nada(tmp_path: Path) -> None:
    falso = Falso()
    t = _tel(tmp_path, falso)
    t.init_paso("python", "ok")
    t.init_fin(True)
    t.primer_chat()
    t.vista("chat")
    assert t.pregunta() is True
    assert t.enviar() == 0
    assert falso.envios == []


def test_si_se_rechaza_se_borra_lo_apuntado_y_no_se_vuelve_a_preguntar(tmp_path: Path) -> None:
    falso = Falso()
    t = _tel(tmp_path, falso)
    t.init_paso("uv", "falla")
    assert t.resumen()["pendientes"] == 1
    t.rechazar()
    assert t.resumen()["pendientes"] == 0 and t.pregunta() is False
    t.init_paso("uv", "ok")  # rechazada: ya no se apunta nada
    t.vista("chat")
    assert t.resumen()["pendientes"] == 0
    assert t.enviar() == 0 and falso.envios == []
    assert t.cuerpo_siguiente()["id"] is None


def test_antes_de_decidir_solo_se_apunta_lo_de_la_instalacion(tmp_path: Path) -> None:
    t = _tel(tmp_path)
    assert t.registrar("init_fin", resultado="ok") is True
    assert (
        t.registrar("activo") is False
        and t.registrar("vistas_dia", dia="2026-12-14", n={"chat": 1}) is False
    )
    t.vista("chat")  # tampoco cuenta vistas
    assert [e["e"] for e in t.cuerpo_siguiente()["eventos"]] == ["init_fin"]


def test_lo_apuntado_antes_de_decidir_caduca_a_los_30_dias(tmp_path: Path) -> None:
    reloj = Reloj()
    t = _tel(tmp_path, reloj=reloj)
    t.init_paso("python", "ok")
    reloj.avanza(days=31)
    t.enviar()
    assert t.resumen()["pendientes"] == 0


# --- activar y enviar ---------------------------------------------------------------------------


def test_activar_crea_un_id_aleatorio_y_envia_lo_de_la_instalacion(tmp_path: Path) -> None:
    falso = Falso()
    t = _tel(tmp_path, falso)
    t.init_paso("python", "ok")
    t.init_paso("claude", "falla")
    t.init_fin(False)
    t.activar()
    assert t.pregunta() is False
    assert t.enviar() >= 3
    ((url, cuerpo),) = falso.envios
    assert url == RESP.endpoint
    datos = json.loads(cuerpo)
    assert set(datos) == {"esquema", "id", "version", "so", "py", "eventos"}
    assert datos["version"] == __version__ and datos["so"] in telemetria.SISTEMAS
    assert re.fullmatch(r"[0-9a-f-]{36}", datos["id"])
    assert [(e["e"], e.get("paso"), e.get("resultado")) for e in datos["eventos"][:3]] == [
        ("init_paso", "python", "ok"),
        ("init_paso", "claude", "falla"),
        ("init_fin", None, "falla"),
    ]
    assert t.resumen()["pendientes"] == 0 and t.resumen()["enviados"] >= 3


def test_el_id_no_sale_de_nada_del_equipo(tmp_path: Path) -> None:
    a, b = _tel(tmp_path / "a"), _tel(tmp_path / "b")
    a.activar()
    b.activar()
    ida, idb = a.cuerpo_siguiente()["id"], b.cuerpo_siguiente()["id"]
    assert ida != idb


def test_el_activo_va_una_vez_al_dia_y_las_vistas_cuando_el_dia_cierra(tmp_path: Path) -> None:
    falso, reloj = Falso(), Reloj()
    t = _tel(tmp_path, falso, reloj)
    t.activar()
    t.vista("chat")
    t.vista("chat")
    t.vista("ajustes")
    t.vista("MiVistaPrivada")  # una vista de extensión: su nombre no sale
    assert t.enviar() == 1  # solo `activo`: el día de las vistas aún no ha cerrado
    assert t.enviar() == 0  # y no se repite el mismo día
    reloj.avanza(days=1)
    assert t.enviar() == 2  # `activo` de hoy y `vistas_dia` de ayer
    eventos = json.loads(falso.envios[-1][1])["eventos"]
    vistas = next(e for e in eventos if e["e"] == "vistas_dia")
    assert vistas["dia"] == "2026-12-15"
    assert vistas["n"] == {"chat": 2, "ajustes": 1, "extension": 1}
    assert b"MiVistaPrivada" not in b"".join(c for _, c in falso.envios)
    assert t.enviar() == 0  # lo de ayer ya salió


def test_un_fallo_de_red_no_pierde_nada(tmp_path: Path) -> None:
    falso = Falso()
    t = _tel(tmp_path, falso)
    t.init_paso("web", "ok")
    t.activar()
    falso.falla = True
    assert t.enviar() == 0 and t.resumen()["pendientes"] == 1
    falso.falla = False
    assert t.enviar() >= 1 and t.resumen()["pendientes"] == 0


def test_ver_lo_que_enviare_es_exactamente_lo_que_se_envia(tmp_path: Path) -> None:
    falso = Falso()
    t = _tel(tmp_path, falso)
    t.init_paso("servicio", "aviso")
    t.activar()
    t.vista("directo")
    previsto = t.cuerpo_siguiente()
    t.enviar()
    assert json.loads(falso.envios[0][1]) == previsto
    assert t.ya_enviado() == previsto["eventos"]


def test_un_envio_en_vuelo_no_se_apunta_si_se_retira_mientras_viaja(tmp_path: Path) -> None:
    class Retira(Falso):
        def enviar(self, url: str, cuerpo: bytes) -> None:
            super().enviar(url, cuerpo)
            t.rechazar()  # la persona retira el consentimiento justo mientras viaja

    t = _tel(tmp_path, Retira())
    t.init_paso("web", "ok")
    t.activar()
    assert t.enviar() == 0
    assert t.estado() == "rechazada" and t.ya_enviado() == []


def test_borrar_con_un_envio_en_vuelo_borra_despues_de_que_llegue(tmp_path: Path) -> None:
    """Si el DELETE adelanta al POST, los eventos se quedan en el servidor y el id ya se olvidó."""
    viaja, llega = threading.Event(), threading.Event()
    orden: list[str] = []

    class Lento(Falso):
        def enviar(self, url: str, cuerpo: bytes) -> None:
            viaja.set()
            assert llega.wait(5)
            orden.append("POST")

        def borrar(self, url: str, id_: str) -> None:
            orden.append("DELETE")

    t = _tel(tmp_path, Lento())
    t.init_paso("web", "ok")
    t.activar()
    envio = threading.Thread(target=t.enviar)
    envio.start()
    assert viaja.wait(5)
    borrado = threading.Thread(target=t.borrar)
    borrado.start()
    borrado.join(0.3)  # con el envío en camino, el borrado espera…
    assert borrado.is_alive() and orden == []
    assert t.estado() == "rechazada"  # …pero el consentimiento ya está retirado
    llega.set()
    envio.join(5)
    borrado.join(5)
    assert orden == ["POST", "DELETE"]
    assert json.loads(t.ruta.read_text())["borrado_pendiente"] == []


@pytest.mark.parametrize("fallo", [OSError("sin red"), http.client.IncompleteRead(b"")])
def test_una_respuesta_rota_no_frena_los_demas_borrados_ni_los_envios(
    tmp_path: Path, fallo: Exception
) -> None:
    """Un id corrupto o una respuesta a medias no puede dejar a los demás sin borrar ni sin salir."""
    roto, sano = str(uuid.uuid4()), str(uuid.uuid4())

    class Rompe(Falso):
        def borrar(self, url: str, id_: str) -> None:
            if id_ == roto:
                raise fallo
            super().borrar(url, id_)

    falso = Rompe()
    t = _tel(tmp_path, falso)
    pendientes = ["con espacio", "../x", roto, sano]
    t.ruta.write_text(json.dumps({"estado": "rechazada", "borrado_pendiente": pendientes}))
    t.activar()
    t.init_paso("web", "ok")
    assert t.enviar() > 0
    assert falso.borrados == [(RESP.endpoint, sano)]
    assert json.loads(t.ruta.read_text())["borrado_pendiente"] == [roto]


# --- primer chat, actualización, init -----------------------------------------------------------


def test_primer_chat_cuenta_minutos_desde_el_init_y_una_sola_vez(tmp_path: Path) -> None:
    reloj = Reloj()
    t = _tel(tmp_path, reloj=reloj)
    t.init_fin(True)
    reloj.avanza(minutes=7, seconds=30)
    t.primer_chat()
    t.primer_chat()
    ev = [e for e in t.cuerpo_siguiente()["eventos"] if e["e"] == "primer_chat"]
    assert [e["min_desde_init"] for e in ev] == [7]


def test_actualizacion_al_cambiar_la_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(telemetria, "__version__", "0.1.0")
    t = _tel(tmp_path)
    t.al_arrancar()
    assert [e for e in t.cuerpo_siguiente()["eventos"] if e["e"] == "actualizacion"] == []
    monkeypatch.setattr(telemetria, "__version__", "0.2.0")
    t.al_arrancar()
    (e,) = [e for e in t.cuerpo_siguiente()["eventos"] if e["e"] == "actualizacion"]
    assert (e["desde"], e["a"]) == ("0.1.0", "0.2.0")


def test_init_apunta_pasos_sin_texto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "datos"))
    cfg = tmp_path / "config.toml"
    cfg.write_text(f'data_dir = "{tmp_path / "datos" / "b"}"\n', encoding="utf-8")
    pasos = [
        instalar.Comprobacion("python", "ok", "3.13.1 /home/ana/.venv"),
        instalar.Comprobacion(
            "claude (sesión)", "falla", "no hay sesión de ana@example.com", "arréglalo"
        ),
        instalar.Comprobacion("claude: sesión", "falla", "sin sesión iniciada"),
        instalar.Comprobacion("arranque automático", "falla", "no arranca"),
        instalar.Comprobacion("algo raro", "aviso", "x"),
    ]
    instalar._apuntar_init(cfg, pasos, ok=False)
    t = _tel(tmp_path / "datos" / "b")
    ev = t.cuerpo_siguiente()["eventos"]
    assert [(e["e"], e.get("paso")) for e in ev] == [
        ("init_paso", "python"),
        ("init_paso", "claude"),
        ("init_paso", "claude"),
        ("init_paso", "servicio"),
        ("init_paso", "otro"),
        ("init_fin", None),
    ]
    texto = json.dumps(ev)
    assert "ana" not in texto and "home" not in texto and "3.13" not in texto


# --- la lista cerrada: nada de contenido --------------------------------------------------------


@pytest.mark.parametrize(
    ("evento", "campos"),
    [
        ("init_paso", {"paso": "/home/ana/proyecto", "resultado": "ok"}),
        ("init_paso", {"paso": "python", "resultado": "ok", "detalle": "texto libre"}),
        ("init_paso", {"paso": "python"}),
        ("init_fin", {"resultado": "ok", "ruta": "/home/ana"}),
        ("primer_chat", {"min_desde_init": "7"}),
        ("primer_chat", {"min_desde_init": True}),
        ("primer_chat", {"min_desde_init": -1}),
        ("actualizacion", {"desde": "0.1.0", "a": "/etc/passwd"}),
        ("actualizacion", {"desde": "0.1.0-rc1 ana", "a": "0.2.0"}),
        ("vistas_dia", {"dia": "2026-13-45", "n": {"chat": 1}}),
        ("vistas_dia", {"dia": "2026-12-14", "n": {"mi-vista-privada": 1}}),
        ("vistas_dia", {"dia": "2026-12-14", "n": {"chat": "muchas"}}),
        ("chat_texto", {"texto": "hola"}),
        ("usuario", {"nombre": "ana"}),
    ],
)
def test_lo_que_no_esta_en_la_lista_cerrada_se_rechaza(evento: str, campos: dict[str, Any]) -> None:
    with pytest.raises(EventoInvalido):
        validar(evento, campos)


def test_ningun_campo_admite_texto_libre() -> None:
    """Cada campo de la lista cerrada es un valor de un conjunto, un número, una fecha o una versión:
    una cadena arbitraria (con rutas, correos o texto de un chat) no pasa por ninguno."""
    cadenas = [
        "/home/ana/proyectos/secreto",
        "C:\\Users\\ana",
        "ana@example.com",
        "hola, ¿me ayudas con mi tesis?",
        "sk-ant-api03-abcdef",
        "mi-proyecto",
        "192.168.1.20",
    ]
    for evento, campos in EVENTOS.items():
        for nombre, ok in campos.items():
            for c in cadenas:
                assert not ok(c), f"{evento}.{nombre} admite {c!r}"
    assert set(EVENTOS) == {
        "plugins",
        "init_paso",
        "init_fin",
        "primer_chat",
        "actualizacion",
        "activo",
        "vistas_dia",
        "uso_dia",
        "errores_dia",
        "respuestas_dia",
    }


def test_un_fichero_tocado_a_mano_no_cuela_contenido(tmp_path: Path) -> None:
    falso = Falso()
    t = _tel(tmp_path, falso)
    t.activar()
    d = json.loads(t.ruta.read_text())
    d["pendientes"] = [
        {"e": "init_paso", "ts": "2026-12-15T10:00Z", "paso": "python", "resultado": "ok"},
        {"e": "init_paso", "ts": "2026-12-15T10:00Z", "paso": "/home/ana", "resultado": "ok"},
        {"e": "chat", "ts": "2026-12-15T10:00Z", "texto": "hola"},
        {"e": "init_fin", "ts": "ayer a las 10", "resultado": "ok"},
    ]
    t.ruta.write_text(json.dumps(d))
    t.enviar()
    enviados = json.loads(falso.envios[0][1])["eventos"]
    assert [e["e"] for e in enviados] == ["init_paso", "activo"]
    todo = b"".join(c for _, c in falso.envios)
    assert b"/home/ana" not in todo and b"hola" not in todo


def test_el_cuerpo_nunca_lleva_rutas_ni_nombres_del_equipo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home-de-ana"))
    falso = Falso()
    t = _tel(tmp_path / "datos-de-ana", falso)
    t.init_paso("config", "ok")
    t.init_fin(True)
    t.activar()
    t.vista("chat")
    t.primer_chat()
    t.enviar()
    assert falso.envios
    cadenas: list[str] = []

    def recoger(x: Any) -> None:
        if isinstance(x, str):
            cadenas.append(x)
        elif isinstance(x, dict):
            for k, v in x.items():
                recoger(k)
                recoger(v)
        elif isinstance(x, list):
            for v in x:
                recoger(v)

    for _, cuerpo in falso.envios:
        recoger(json.loads(cuerpo))
    # Solo palabras de la lista, fechas, versiones y el id: ni espacios, ni barras, ni arrobas.
    assert cadenas and all(re.fullmatch(r"[A-Za-z0-9_.:\-]+", c) for c in cadenas), cadenas
    texto = " ".join(cadenas)
    assert "ana" not in texto and "home" not in texto and "datos" not in texto


# --- borrar y retirar el consentimiento ---------------------------------------------------------


def test_borrar_pide_el_borrado_al_servidor_y_olvida_el_id(tmp_path: Path) -> None:
    falso = Falso()
    t = _tel(tmp_path, falso)
    t.activar()
    id_ = t.cuerpo_siguiente()["id"]
    assert t.borrar() is True
    assert falso.borrados == [(RESP.endpoint, id_)]
    assert t.estado() == "rechazada" and t.cuerpo_siguiente()["id"] is None
    assert id_ not in t.ruta.read_text()
    assert t.enviar() == 0 and falso.envios == []


def test_si_no_hay_red_el_borrado_se_reintenta(tmp_path: Path) -> None:
    falso = Falso()
    t = _tel(tmp_path, falso)
    t.activar()
    id_ = t.cuerpo_siguiente()["id"]
    falso.falla = True
    assert t.borrar() is False
    assert t.estado() == "rechazada" and json.loads(t.ruta.read_text())["borrado_pendiente"] == [
        id_
    ]
    falso.falla = False
    t.enviar()  # cada vuelta reintenta
    assert falso.borrados == [(RESP.endpoint, id_)]
    assert json.loads(t.ruta.read_text())["borrado_pendiente"] == []


def test_desactivar_guarda_el_id_solo_para_borrarlo(tmp_path: Path) -> None:
    """Si desactivar tira el id, «Borrar mis datos» ya no borra nada del servidor; si lo sigue
    usando o pide el borrado solo, se hace algo que la persona no ha pedido."""
    falso, reloj = Falso(), Reloj()
    t = _tel(tmp_path, falso, reloj)
    t.activar()
    id_ = t.cuerpo_siguiente()["id"]
    assert t.enviar() == 1
    t.rechazar()
    t.rechazar()  # pulsar dos veces no lo pierde
    reloj.avanza(days=1)
    t.vista("chat")
    assert t.enviar() == 0 and len(falso.envios) == 1 and falso.borrados == []
    assert t.cuerpo_siguiente()["id"] is None and id_ in t.ruta.read_text()
    assert t.borrar() is True
    assert falso.borrados == [(RESP.endpoint, id_)]
    assert id_ not in t.ruta.read_text()


def test_borrar_alcanza_los_ids_de_cada_activacion(tmp_path: Path) -> None:
    """Si al reactivar solo se recuerda el último id, lo enviado con los anteriores se queda."""
    falso = Falso()
    t = _tel(tmp_path, falso)
    ids = []
    for _ in range(3):
        t.activar()
        ids.append(t.cuerpo_siguiente()["id"])
        t.rechazar()
    t.activar()
    ids.append(t.cuerpo_siguiente()["id"])
    assert t.borrar() is True
    assert len(set(ids)) == 4 and [i for _, i in falso.borrados] == ids


def test_sin_red_no_se_pierde_ningun_borrado_aunque_se_reactive(tmp_path: Path) -> None:
    """Si un fallo de red, o volver a activar, descarta un borrado pendiente, ese id ya no se
    borra nunca."""
    falso = Falso()
    t = _tel(tmp_path, falso)
    t.activar()
    primero = t.cuerpo_siguiente()["id"]
    t.rechazar()
    t.activar()
    segundo = t.cuerpo_siguiente()["id"]
    falso.falla_ids = {primero}
    assert t.borrar() is False  # el otro se confirma y se olvida
    assert falso.borrados == [(RESP.endpoint, segundo)]
    assert segundo not in t.ruta.read_text() and primero in t.ruta.read_text()
    t.activar()
    nuevo = t.cuerpo_siguiente()["id"]
    falso.falla_ids = set()
    t.enviar()
    assert falso.borrados == [(RESP.endpoint, segundo), (RESP.endpoint, primero)]
    assert primero not in t.ruta.read_text() and t.cuerpo_siguiente()["id"] == nuevo


def test_el_borrado_pendiente_de_una_version_anterior_sigue_vivo(tmp_path: Path) -> None:
    """Si el fichero antiguo (un solo id como texto) no carga o activar lo cancela, se pierde un
    borrado que la persona ya pidió."""
    falso, antiguo = Falso(), str(uuid.uuid4())
    t = _tel(tmp_path, falso)
    t.ruta.write_text(json.dumps({"estado": "rechazada", "borrado_pendiente": antiguo}))
    t.activar()
    t.enviar()
    assert falso.borrados == [(RESP.endpoint, antiguo)]


def test_sin_identificador_no_se_dice_que_se_pidio_el_borrado(tmp_path: Path) -> None:
    """Si «no hay id» (desactivó con una versión anterior) cuenta como borrado confirmado, la web
    afirma algo falso."""
    falso = Falso()
    c, h = _app(tmp_path, _tel(tmp_path / "t", falso))
    (tmp_path / "t").mkdir(exist_ok=True)
    (tmp_path / "t" / "telemetria.json").write_text('{"estado": "rechazada", "id": null}')
    r = c.post("/api/telemetria/borrar", headers=h).json()
    assert r["servidor"] is None and falso.borrados == []


@pytest.mark.skipif(not shutil.which("node"), reason="sin Node")
@pytest.mark.parametrize(
    ("servidor", "empieza"),
    [("null", "No hay ningún identificador"), ("true", "Borrado:"), ("false", "Retirado")],
)
def test_la_web_dice_lo_que_paso_con_el_borrado(servidor: str, empieza: str) -> None:
    """Si la pantalla confunde «no había id» con confirmado o fallido, miente a la persona."""
    guion = f"""
const h = (tag, a, ...hijos) => ({{ tag, a: a || {{}}, hijos }});
let vista;
const d = {{ estado: "rechazada", disponible: true, pregunta: false, aviso: {{ se_manda: [], nunca: [], responsable: {{}} }} }};
global.window = {{
  SBN: {{ h, poner: (n, ...x) => {{ vista = x; }}, huecoTarjeta: {{ append() {{}} }}, momentoTarjeta: () => false,
    api: async (ruta) => ruta.endsWith("borrar") ? {{ ...d, servidor: {servidor} }} : d }},
  SBAJ: {{ nodo: {{ append() {{}} }}, montar() {{}} }},
}};
require({json.dumps(str(WEB / "telemetria.js"))});
const todos = (n) => Array.isArray(n) ? n.flatMap(todos) : n && n.hijos ? [n, ...todos(n.hijos)] : [];
(async () => {{
  window.SBAJ.montar();
  await new Promise((r) => setImmediate(r));
  await todos(vista).find((n) => n.hijos[0] === "Borrar mis datos").a.onclick();
  process.stdout.write(todos(vista).find((n) => n.a.class === "pm-aviso").hijos[0]);
}})();
"""
    r = subprocess.run(["node", "-e", guion], capture_output=True, text=True, check=True)
    assert r.stdout.startswith(empieza)


def test_volver_a_activar_tras_borrar_da_otro_id(tmp_path: Path) -> None:
    t = _tel(tmp_path)
    t.activar()
    antes = t.cuerpo_siguiente()["id"]
    t.borrar()
    t.activar()
    assert t.cuerpo_siguiente()["id"] not in (None, antes)


def test_si_cambia_el_aviso_se_vuelve_a_preguntar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = _tel(tmp_path)
    t.activar()
    assert t.pregunta() is False
    monkeypatch.setattr(telemetria, "AVISO_VERSION", telemetria.AVISO_VERSION + 1)
    assert t.pregunta() is True


# --- el fichero ---------------------------------------------------------------------------------


def test_el_fichero_es_privado_y_vive_fuera_del_store(tmp_path: Path) -> None:
    t = _tel(tmp_path)
    t.activar()
    assert stat.S_IMODE(t.ruta.stat().st_mode) == 0o600
    assert t.ruta.name == "telemetria.json"


def test_telemetria_nunca_rompe_a_quien_la_llama(tmp_path: Path) -> None:
    telemetria.apuntar(tmp_path / "no" / "existe" / "\0raro", "primer_chat")  # no lanza
    telemetria.apuntar(tmp_path, "metodo_que_no_existe")  # no lanza


# --- la API -------------------------------------------------------------------------------------


def _app(tmp_path: Path, tel: Telemetria) -> tuple[TestClient, dict[str, str]]:
    crear_usuario(tmp_path / "auth.json", "ana", PASS)
    cfg = Config.model_validate({"hosts": ["testserver"], "data_dir": str(tmp_path / "datos")})
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    app = crear_app(
        Store(tmp_path / "t.db"),
        None,  # type: ignore[arg-type]
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=static,
        registro=Registro(),
        telemetria=tel,
    )
    c = TestClient(app, base_url="https://testserver")
    csrf = c.post("/login", json={"usuario": "ana", "password": PASS}).json()["csrf"]
    return c, {"x-csrf": str(csrf)}


def test_api_pide_sesion_y_csrf(tmp_path: Path) -> None:
    c, _ = _app(tmp_path, _tel(tmp_path / "t"))
    c.cookies.clear()
    assert c.get("/api/telemetria").status_code == 401
    c2, h = _app(tmp_path / "otra", _tel(tmp_path / "otra" / "t"))
    assert c2.post("/api/telemetria/decidir", json={"activar": True}).status_code == 403
    assert c2.post("/api/telemetria/borrar").status_code == 403
    assert c2.post("/api/telemetria/vista", json={"vista": "chat"}).status_code == 403
    assert h


def test_api_pregunta_decide_y_borra(tmp_path: Path) -> None:
    falso = Falso()
    c, h = _app(tmp_path, _tel(tmp_path / "t", falso))
    r = c.get("/api/telemetria").json()
    assert (r["estado"], r["pregunta"], r["disponible"]) == ("sin_decidir", True, True)
    assert r["aviso"]["responsable"]["nombre"] == RESP.nombre
    assert falso.envios == []  # preguntar no envía
    assert c.post("/api/telemetria/decidir", json={"activar": "sí"}, headers=h).status_code == 400
    r = c.post("/api/telemetria/decidir", json={"activar": True}, headers=h).json()
    assert r["estado"] == "activada" and r["pregunta"] is False
    envio = c.get("/api/telemetria/envio").json()
    assert envio["siguiente"]["id"] and "eventos" in envio["siguiente"]
    assert c.post("/api/telemetria/vista", json={"vista": "chat"}, headers=h).status_code == 204
    r = c.post("/api/telemetria/borrar", headers=h).json()
    assert r["estado"] == "rechazada" and r["servidor"] is True
    assert len(falso.borrados) == 1


def test_api_decir_que_no_no_envia_nada(tmp_path: Path) -> None:
    falso = Falso()
    c, h = _app(tmp_path, _tel(tmp_path / "t", falso))
    r = c.post("/api/telemetria/decidir", json={"activar": False}, headers=h).json()
    assert r["estado"] == "rechazada" and r["pregunta"] is False
    assert falso.envios == [] and falso.borrados == []


def test_api_sin_destino_no_deja_activar(tmp_path: Path) -> None:
    c, h = _app(tmp_path, _tel(tmp_path / "t", resp=Responsable()))
    r = c.get("/api/telemetria").json()
    assert (r["disponible"], r["pregunta"]) == (False, False)
    assert c.post("/api/telemetria/decidir", json={"activar": True}, headers=h).status_code == 400
    assert c.get("/api/telemetria").json()["estado"] == "sin_decidir"


# --- la web -------------------------------------------------------------------------------------

WEB = Path(__file__).resolve().parents[1] / "src" / "bandeja" / "web"


def test_la_web_carga_la_tarjeta_y_cuenta_vistas() -> None:
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert index.index("ajustes-permisos.js") < index.index("telemetria.js")  # necesita SBAJ
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "SBTEL.entrar()" in app and "SBTEL.vista(vista)" in app


def test_la_tarjeta_no_empuja_al_si() -> None:
    js = (WEB / "telemetria.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js  # textContent siempre (CSP)
    si = re.search(r'h\("button", \{ ([^}]*)\}, "Sí, quiero ayudar"\)', js)
    no = re.search(r'h\("button", \{ ([^}]*)\}, "No, gracias"\)', js)
    assert si and no
    clase = lambda m: re.search(r'class: "([^"]*)"', m.group(1))  # noqa: E731
    assert clase(si) and clase(no) and clase(si).group(1) == clase(no).group(1)  # type: ignore[union-attr]
    # Sin casilla premarcada ni «Sí» automático: la decisión solo sale de un clic.
    assert "checked" not in js


# --- uso: contadores de skills, herramientas y tokens (solo listas cerradas) ----------------------

PUBLICAS = ("mi-resumen", "mi-revision")


@pytest.fixture(autouse=True)
def _skills_publicas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telemetria, "SKILLS", (*PUBLICAS, "otra"))


TOKENS = {
    "claude-sonnet-5-5": {"input": 10, "output": 400, "cacheRead": 90_000, "cacheWrite": 5_000},
    "claude-opus-5-5": {"input": 2, "output": 100, "cacheRead": 10_000, "cacheWrite": 0},
}


def _uso(t: Telemetria, **kw: Any) -> None:
    t.uso_run(
        kw.get("tokens", TOKENS),
        kw.get("herramientas", {"Bash": 3, "Read": 1}),
        kw.get("skills", {"plugin:mi-resumen": 1}),
        kw.get("ctx", 41_000),
    )


def test_el_uso_solo_se_cuenta_si_esta_activada(tmp_path: Path) -> None:
    t = _tel(tmp_path)
    _uso(t)
    assert t.ruta.exists() is False or json.loads(t.ruta.read_text())["uso"] == {}
    t.rechazar()
    _uso(t)
    assert json.loads(t.ruta.read_text())["uso"] == {}


def test_el_uso_sale_cuando_el_dia_cierra_y_con_las_listas_cerradas(tmp_path: Path) -> None:
    falso, reloj = Falso(), Reloj()
    t = _tel(tmp_path, falso, reloj)
    t.activar()
    _uso(t)
    _uso(
        t,
        herramientas={"mcp__bandeja__mostrar": 2, "MiHerramienta": 1},
        skills={"mi-skill-privada": 4, "mi-revision": 1},
    )
    assert t.enviar() == 1  # solo `activo`: el día de hoy aún no ha cerrado
    reloj.avanza(days=1)
    assert t.enviar() == 2  # `activo` y `uso_dia` de ayer
    uso = next(e for e in json.loads(falso.envios[-1][1])["eventos"] if e["e"] == "uso_dia")
    assert uso["dia"] == "2026-12-15" and uso["runs"] == 2
    assert uso["modelos"]["sonnet"] == {
        "input": 20,
        "output": 800,
        "cacheRead": 180_000,
        "cacheWrite": 10_000,
    }
    assert set(uso["modelos"]) == {"sonnet", "opus"}
    assert uso["herramientas"] == {"Bash": 3 * 1, "Read": 1, "mcp": 2, "otra": 1}
    assert uso["skills"] == {"mi-resumen": 1, "mi-revision": 1, "otra": 4}
    assert uso["ctx_inicio"] == {"40k_60k": 2}
    todo = b"".join(c for _, c in falso.envios)
    assert (
        b"mi-skill-privada" not in todo and b"MiHerramienta" not in todo and b"mostrar" not in todo
    )
    assert t.enviar() == 0  # lo de ayer ya salió y no se repite


@pytest.mark.parametrize(
    ("tokens", "tramo"),
    [
        (1, "lt20k"),
        (19_999, "lt20k"),
        (20_000, "20k_40k"),
        (59_999, "40k_60k"),
        (99_999, "60k_100k"),
        (100_000, "ge100k"),
    ],
)
def test_tramos_de_contexto(tokens: int, tramo: str) -> None:
    assert telemetria.tramo_ctx(tokens) == tramo


def test_de_serie_ninguna_skill_sale_por_su_nombre(monkeypatch: pytest.MonkeyPatch) -> None:
    assert telemetria._cargar_skills() == ("otra",)
    monkeypatch.setattr(telemetria, "SKILLS", telemetria._cargar_skills())
    assert telemetria.clave_skill("plugin:mi-resumen") == "otra"
    se_manda = " ".join(telemetria.aviso(telemetria.Responsable())["se_manda"])
    assert "sin su nombre" in se_manda


def test_una_extension_registra_sus_skills(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telemetria, "SKILLS", ("otra",))
    telemetria.registrar_skills(["mi-resumen", "Con Espacios", "../ruta", "mi-resumen", "otra"])
    assert telemetria.SKILLS == ("mi-resumen", "otra")
    assert telemetria.clave_skill("plugin:mi-resumen") == "mi-resumen"
    assert telemetria.clave_skill("mi-otra") == "otra"
    se_manda = " ".join(telemetria.aviso(telemetria.Responsable())["se_manda"])
    assert "estas skills: mi-resumen (" in se_manda


def test_familia_y_nombres_desconocidos_no_salen() -> None:
    assert telemetria.familia("claude-haiku-5-5") == "haiku"
    assert telemetria.familia("mi-modelo-casero") == "otro"
    assert telemetria.clave_skill("plugin:mi-resumen") == "mi-resumen"
    assert telemetria.clave_skill("otra:cualquiera") == "otra"
    assert telemetria.clave_herramienta("Bash") == "Bash"
    assert telemetria.clave_herramienta("mcp__x__y") == "mcp"
    assert telemetria.clave_herramienta("/home/ana/script") == "otra"


@pytest.mark.parametrize(
    "campos",
    [
        {"runs": 0},  # al menos un chat
        {
            "modelos": {
                "claude-sonnet-5-5": {"input": 1, "output": 1, "cacheRead": 1, "cacheWrite": 1}
            }
        },
        {"modelos": {"sonnet": {"input": 1}}},
        {"skills": {"mi-skill-privada": 1}},
        {"herramientas": {"rm -rf": 1}},
        {"ctx_inicio": {"40000": 1}},
        {"skills": {"mi-revision": -1}},
    ],
)
def test_uso_dia_rechaza_lo_que_no_esta_en_la_lista(campos: dict[str, Any]) -> None:
    ok = {
        "dia": "2026-12-14",
        "runs": 1,
        "modelos": {"sonnet": {"input": 1, "output": 1, "cacheRead": 1, "cacheWrite": 1}},
        "skills": {"mi-revision": 1},
        "herramientas": {"Bash": 1},
        "ctx_inicio": {"lt20k": 1},
    }
    assert validar("uso_dia", ok)
    with pytest.raises(EventoInvalido):
        validar("uso_dia", {**ok, **campos})


def test_un_uso_tocado_a_mano_no_cuela(tmp_path: Path) -> None:
    falso, reloj = Falso(), Reloj()
    t = _tel(tmp_path, falso, reloj)
    t.activar()
    d = json.loads(t.ruta.read_text())
    d["uso"] = {
        "2026-12-14": {
            "runs": 1,
            "modelos": {},
            "skills": {"/home/ana/mi-skill": 3},
            "herramientas": {},
            "ctx_inicio": {},
        }
    }
    t.ruta.write_text(json.dumps(d))
    t.enviar()
    assert b"/home/ana" not in b"".join(c for _, c in falso.envios)


def test_el_aviso_nuevo_vuelve_a_preguntar_a_quien_dijo_que_si(tmp_path: Path) -> None:
    """El uso es una finalidad nueva: quien aceptó el aviso 1 vuelve a decidir con el 2."""
    t = _tel(tmp_path)
    t.activar()
    d = json.loads(t.ruta.read_text())
    d["aviso"] = 1
    t.ruta.write_text(json.dumps(d))
    assert telemetria.AVISO_VERSION == 5 and t.pregunta() is True


def test_de_los_plugins_solo_se_cuentan_los_de_la_bandeja_y_solo_con_el_si(tmp_path: Path) -> None:
    falso = Falso()
    t = _tel(tmp_path, falso)
    t.plugins_estado(["competidores"], [])  # sin decidir: no se guarda
    assert t.cifras_plugins() == {} and not t.ruta.exists()
    t.activar()
    t.plugins_estado(["competidores", "mi-plugin"], ["ana/notas", "competidores"])
    t.enviar()
    [ev] = [e for _, c in falso.envios for e in json.loads(c)["eventos"] if e["e"] == "plugins"]
    assert (ev["instalados"], ev["favoritos"]) == (["competidores"], ["competidores"])
    assert b"mi-plugin" not in falso.envios[-1][1] and b"ana/notas" not in falso.envios[-1][1]
    assert [e["e"] for e in t.cuerpo_siguiente()["eventos"]].count("plugins") == 0  # sin cambios
    assert t.cifras_plugins() == {"competidores": {"instalaciones": 3, "favoritos": 1}}


def test_quien_acepto_el_aviso_anterior_sigue_con_el_uso_pero_no_con_los_plugins(
    tmp_path: Path,
) -> None:
    t = _tel(tmp_path)
    t.activar()
    d = json.loads(t.ruta.read_text())
    d["aviso"] = 2
    t.ruta.write_text(json.dumps(d))
    t.plugins_estado(["competidores"], [])
    t.uso_run({}, {}, {}, None)
    d = json.loads(t.ruta.read_text())
    assert t.pregunta() is True and d["plugins"] is None and d["uso"] and t.cifras_plugins() == {}


def test_lo_de_cloudflare_va_con_el_encargado_del_json_y_no_se_hereda() -> None:
    """Transferencia fuera de la UE e IP, solo si las trae el fichero del responsable."""
    de_serie = telemetria.aviso(telemetria.cargar_responsable())
    assert "puede tratar datos fuera de la UE" in de_serie["encargado"]
    assert "Cloudflare la trata" in " ".join(de_serie["nunca"])
    otra_copia = telemetria.aviso(RESP)
    assert "Cloudflare" not in json.dumps(otra_copia, ensure_ascii=False)
    assert "Tu IP no se guarda con los datos." in " ".join(otra_copia["nunca"])


def test_el_aviso_dice_lo_que_se_cuenta_del_uso() -> None:
    a = telemetria.aviso(RESP)
    todo = json.dumps(a, ensure_ascii=False)
    assert "skill" in todo and "tokens" in todo and "tramos" in todo
    assert "skills" in " ".join(a["nunca"])


def test_pasos_y_uso_dan_solo_nombres_y_recuentos() -> None:
    from bandeja.hilo import Pasos
    from bandeja.runner import Uso

    p = Pasos("/tmp")
    p.herramienta({"id": "a", "name": "Bash", "input": {"command": "cat /home/ana/secreto"}})
    p.herramienta({"id": "b", "name": "Skill", "input": {"skill": "plugin:mi-revision"}})
    p.herramienta(
        {"id": "b", "name": "Skill", "input": {"skill": "plugin:mi-revision"}}
    )  # repetido
    herramientas, skills = p.conteo()
    assert herramientas == {"Bash": 1, "Skill": 1} and skills == {"plugin:mi-revision": 1}
    assert "ana" not in json.dumps([herramientas, skills])
    u = Uso()
    u.ver(
        {"id": "m1", "model": "claude-sonnet-5-5"},
        {"input_tokens": 5, "cache_read_input_tokens": 40_000},
    )
    assert u.ctx_inicio() == 40_005 and u.ctx_inicio() is None  # una sola vez


def test_el_uso_no_cuenta_ni_sale_sin_el_si_al_aviso_actual(tmp_path: Path) -> None:
    """Quien aceptó el aviso 1 sigue con lo suyo, pero el uso (aviso 2) no se apunta ni se manda."""
    falso, reloj = Falso(), Reloj()
    t = _tel(tmp_path, falso, reloj)
    t.activar()
    d = json.loads(t.ruta.read_text())
    d["aviso"] = 1
    t.ruta.write_text(json.dumps(d))
    _uso(t)
    assert json.loads(t.ruta.read_text())["uso"] == {}
    d = json.loads(t.ruta.read_text())  # y si había algo apuntado antes, tampoco sale
    d["uso"] = {
        "2026-12-14": {
            "runs": 1,
            "modelos": {},
            "skills": {},
            "herramientas": {"Bash": 1},
            "ctx_inicio": {},
        }
    }
    t.ruta.write_text(json.dumps(d))
    t.enviar()
    assert all(e["e"] != "uso_dia" for e in json.loads(falso.envios[-1][1])["eventos"])
    t.activar()  # acepta el aviso 2: ahora sí
    reloj.avanza(days=1)
    _uso(t)
    reloj.avanza(days=1)
    t.enviar()
    assert any(e["e"] == "uso_dia" for e in json.loads(falso.envios[-1][1])["eventos"])


def test_el_reenvio_del_uso_es_identico(tmp_path: Path) -> None:
    falso, reloj = Falso(), Reloj()
    t = _tel(tmp_path, falso, reloj)
    t.activar()
    _uso(t)
    reloj.avanza(days=1)
    a = [e for e in t.cuerpo_siguiente()["eventos"] if e["e"] == "uso_dia"]
    reloj.avanza(hours=3)  # la respuesta se perdió y se reintenta horas después
    b = [e for e in t.cuerpo_siguiente()["eventos"] if e["e"] == "uso_dia"]
    assert a == b and a[0]["ts"] == "2026-12-15T23:59Z"


def test_un_envio_enorme_se_parte_en_vez_de_atascarse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    largas = (f"skill-inventada-{n:02d}" for n in range(30))
    monkeypatch.setattr(telemetria, "SKILLS", (*largas, "otra"))
    falso, reloj = Falso(), Reloj()
    t = _tel(tmp_path, falso, reloj)
    t.activar()
    d = json.loads(t.ruta.read_text())
    dia = {
        "runs": 90_000,
        "modelos": {
            f: {"input": 10**11, "output": 10**11, "cacheRead": 10**11, "cacheWrite": 10**11}
            for f in telemetria.FAMILIAS
        },
        "skills": {s: 99_999 for s in telemetria.SKILLS},
        "herramientas": {h: 999_999 for h in telemetria.HERRAMIENTAS},
        "ctx_inicio": {r: 99_999 for r in telemetria.TRAMOS_CTX},
    }
    d["uso"] = {f"2026-11-{n:02d}": dict(dia) for n in range(1, 31)}
    t.ruta.write_text(json.dumps(d))
    reloj.avanza(days=1)
    assert t.enviar() > 0
    assert len(falso.envios[-1][1]) <= telemetria.CUERPO_MAX
    restantes = len(json.loads(t.ruta.read_text())["uso"])
    assert 0 < restantes < 30  # lo que no cupo sale en la vuelta siguiente
    while t.enviar():
        pass
    assert json.loads(t.ruta.read_text())["uso"] == {}


def test_el_peso_de_arranque_no_se_mide_en_una_sesion_reanudada() -> None:
    from bandeja.runner import Uso

    u = Uso()
    u.es_reanudado()
    u.ver(
        {"id": "m1", "model": "claude-sonnet-5-5"},
        {"input_tokens": 5, "cache_read_input_tokens": 300_000},
    )
    assert u.ctx_inicio() is None
