"""Conversaciones e integraciones por voz del paquete, sin
nada de quien lo empezó: la herramienta devuelve el plan (la petición a una ruta que ya existe, su
deshacer, la espera) y aquí se ejecuta de verdad contra esas rutas del paquete, como hace la web.
Nada de claves en lo que lee la voz. La composición real (la llamada de una instalación concreta)
se prueba en esa instalación."""

import subprocess
import sys
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import mazo_preferencias
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.busqueda import Buscador
from bandeja.config import Config
from bandeja.extensiones import Extension, Registro
from bandeja.imagen.catalogo import integraciones_imagen
from bandeja.imagen_ext import extension as imagenes
from bandeja.integraciones import Integracion, Integraciones
from bandeja.integraciones_ext import extension as integraciones_ext
from bandeja.llamada import gestion
from bandeja.llamada.ganchos import AporteLlamada, HerramientaVoz
from bandeja.llamada.gestion import Gestion
from bandeja.store import Store

PASS = "una-contraseña-larga"
CLAVE = "fal-clave-secreta-4321"
AHORA = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
# Una integración de «voz» de mentira: de modelos, con tope y sin «activar».
VOZ_FALSA = Integracion(
    id="voz-ext",
    nombre="Voz de prueba",
    tipo="modelos",
    ficha={"categoria": "Modelos de IA", "logo": "uno.svg", "descripcion": "De prueba", "alta": []},
    tope_defecto_eur=20.0,
    gasto=lambda _ahora: {"eur": 1.5, "llamadas": 3},
)


class Mundo:
    """Una bandeja de verdad (sesiones, runs, Integraciones) y la herramienta de voz sobre ella."""

    def __init__(self, tmp_path: Path) -> None:
        self.store = Store(tmp_path / "t.db")
        crear_usuario(tmp_path / "auth.json", "ana", PASS)
        ruta = tmp_path / "cfg" / "integraciones.json"
        cfg = Config.model_validate(
            {
                "hosts": ["testserver"],
                "data_dir": str(tmp_path / "datos"),
                "opencode_claves": str(ruta),
            }
        )
        static = tmp_path / "web"
        static.mkdir()
        (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
        propia = Extension(nombre="voz", integraciones=lambda _n: [VOZ_FALSA])
        app = crear_app(
            self.store,
            None,  # type: ignore[arg-type]
            Auth(tmp_path / "auth.json"),
            cfg,
            static_dir=static,
            usuario="ana",
            registro=Registro([propia, imagenes(cfg), integraciones_ext(cfg)]),
        )
        self.c = TestClient(app, base_url="https://testserver")
        r = self.c.post("/login", json={"usuario": "ana", "password": PASS})
        assert r.status_code == 200
        self.c.headers["x-csrf"] = r.json()["csrf"]
        # La que lee la voz: el mismo fichero de claves que la web.
        registro = Integraciones(ruta, catalogo=[*integraciones_imagen(), VOZ_FALSA])
        self.gestion = Gestion(
            self.store,
            ahora=lambda: AHORA,
            filas=lambda: gestion.filas_integraciones(self.store, registro, AHORA),
            buscador=Buscador(),
            scopes={"proy-a": SimpleNamespace(name="Proyecto A")},
        )

    def conv(self, **cuerpo: Any) -> dict[str, Any]:
        return self.gestion.conversaciones(cuerpo)

    def integ(self, **cuerpo: Any) -> dict[str, Any]:
        return self.gestion.integraciones(cuerpo)

    def filas(self) -> dict[str, dict[str, Any]]:
        r = self.c.get("/api/integraciones")
        assert r.status_code == 200, r.text
        return {f["id"]: f for f in r.json()["proveedores"]}


@pytest.fixture(autouse=True)
def _nombre_limpio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mazo_preferencias, "_USUARIO", [])


@pytest.fixture
def mundo(tmp_path: Path) -> Mundo:
    return Mundo(tmp_path)


def _sesion(store: Store, sid: str, titulo: str, minutos: int, **extra: Any) -> None:
    ahora = datetime.now(UTC) - timedelta(minutes=minutos)
    store.set(
        "sessions",
        sid,
        {"scope": "proy-a", "title": titulo, "createdAt": ahora.isoformat(), **extra},
        None,
    )


def _hacer(m: Mundo, p: dict[str, Any]) -> Any:
    """Lo que hace la web con un plan: la petición exacta a la ruta que ya existe."""
    h = p["http"]
    r = m.c.request(h["metodo"], h["url"], json=h["cuerpo"])
    assert r.status_code == 200, r.text
    return r.json()


def _deshacer(m: Mundo, p: dict[str, Any]) -> None:
    for q in p["deshacer"]:
        r = m.c.request(q["metodo"], q["url"], json=q["cuerpo"])
        assert r.status_code == 200, r.text


def _doc(store: Store, sid: str) -> dict[str, Any]:
    d = store.get("sessions", sid)
    assert d is not None
    return d["data"]


def _con_clave(m: Mundo, nombre: str = "fal", **extra: Any) -> None:
    r = m.c.post(f"/api/integraciones/{nombre}", json={"clave": CLAVE, **extra})
    assert r.status_code == 200, r.text


# --- conversaciones -------------------------------------------------------------------------


def test_fijar_se_hace_con_la_ruta_de_siempre_y_se_deshace(mundo: Mundo) -> None:
    _sesion(mundo.store, "aaaa1111-0000", "Lista de espera", 30)
    p = mundo.conv(accion="fijar", ref="espera")
    assert p["plan"] and p["espera_s"] == 0 and not p.get("confirmar")  # N1: al momento
    assert p["http"] == {
        "url": "/api/sesiones/aaaa1111-0000",
        "metodo": "PATCH",
        "cuerpo": {"pinned": True},
    }
    assert "fijada" in p["texto"]
    _hacer(mundo, p)
    assert _doc(mundo.store, "aaaa1111-0000").get("pinnedAt")
    _deshacer(mundo, p)
    assert not _doc(mundo.store, "aaaa1111-0000").get("pinnedAt")
    # Ya fijada: no hace nada y lo dice.
    _hacer(mundo, p)
    assert mundo.conv(accion="fijar", ref="espera").get("plan") is None


def test_esta_es_la_conversacion_abierta(mundo: Mundo) -> None:
    _sesion(mundo.store, "aaaa1111-0000", "Lista de espera", 30)
    _sesion(mundo.store, "bbbb2222-0000", "Entrenar el modelo", 5)
    p = mundo.conv(accion="ocultar", actual="aaaa1111-0000")
    assert p["http"]["url"] == "/api/sesiones/aaaa1111-0000"
    assert p["http"]["cuerpo"] == {"hidden": True}
    _hacer(mundo, p)
    assert _doc(mundo.store, "aaaa1111-0000").get("hiddenAt")
    # Sin decir cuál y sin ninguna abierta: pregunta, no adivina.
    assert mundo.conv(accion="ocultar")["ok"] is False
    # Volver a mostrarla.
    _hacer(mundo, mundo.conv(accion="mostrar", ref="espera"))
    assert not _doc(mundo.store, "aaaa1111-0000").get("hiddenAt")


def test_ocultar_una_fijada_y_deshacerlo_la_deja_fijada(mundo: Mundo) -> None:
    _sesion(mundo.store, "aaaa1111-0000", "Lista de espera", 30)
    _hacer(mundo, mundo.conv(accion="fijar", ref="espera"))
    p = mundo.conv(accion="ocultar", ref="espera")
    _hacer(mundo, p)
    d = _doc(mundo.store, "aaaa1111-0000")
    assert d.get("hiddenAt") and not d.get("pinnedAt")
    _deshacer(mundo, p)
    d = _doc(mundo.store, "aaaa1111-0000")
    assert d.get("pinnedAt") and not d.get("hiddenAt")  # exacto: como estaba


def test_fijar_una_oculta_y_deshacerlo_la_deja_oculta(mundo: Mundo) -> None:
    _sesion(mundo.store, "aaaa1111-0000", "Lista de espera", 30, hiddenAt="2026-12-01T10:00:00Z")
    p = mundo.conv(accion="fijar", ref="espera")
    _hacer(mundo, p)
    d = _doc(mundo.store, "aaaa1111-0000")
    assert d.get("pinnedAt") and not d.get("hiddenAt")
    _deshacer(mundo, p)
    d = _doc(mundo.store, "aaaa1111-0000")
    assert d.get("hiddenAt") and not d.get("pinnedAt")


def test_una_orden_ambigua_o_sin_coincidencia_no_cambia_nada(mundo: Mundo) -> None:
    _sesion(mundo.store, "aaaa1111-0000", "Plan de precios", 30)
    _sesion(mundo.store, "bbbb2222-0000", "Plan de lanzamiento", 5)
    p = mundo.conv(accion="fijar", ref="plan")
    assert p["ok"] is False and "Hay varias" in p["texto"] and "http" not in p
    p = mundo.conv(accion="fijar", ref="ballenas")
    assert p["ok"] is False and "No encuentro" in p["texto"]
    assert not _doc(mundo.store, "aaaa1111-0000").get("pinnedAt")


def test_renombrar_y_deshacer(mundo: Mundo) -> None:
    _sesion(mundo.store, "aaaa1111-0000", "Lista de espera", 30)
    p = mundo.conv(accion="renombrar", ref="espera", texto="Plazas de aparcamiento")
    _hacer(mundo, p)
    assert _doc(mundo.store, "aaaa1111-0000")["title"] == "Plazas de aparcamiento"
    _deshacer(mundo, p)
    assert _doc(mundo.store, "aaaa1111-0000")["title"] == "Lista de espera"
    assert mundo.conv(accion="renombrar", ref="espera")["ok"] is False


def test_buscar_da_titulos_con_su_id_y_no_los_de_sistema(mundo: Mundo) -> None:
    _sesion(mundo.store, "aaaa1111-0000", "Lista de espera", 30)
    _sesion(mundo.store, "cccc3333-0000", "Lista de compra", 1, auto=True)
    p = mundo.conv(accion="buscar", texto="espera")
    assert p["total"] == 1 and p["resultados"] == [{"id": "aaaa1111", "titulo": "Lista de espera"}]
    assert "Lista de compra" not in p["texto"] and "plan" not in p
    vacio = mundo.conv(accion="buscar", texto="ballenas azules")
    assert vacio["total"] == 0 and "No he encontrado" in vacio["texto"]
    assert mundo.conv(accion="buscar")["ok"] is False


def test_nueva_pide_proyecto_y_primer_mensaje_y_se_retiene(mundo: Mundo) -> None:
    p = mundo.conv(accion="nueva", proyecto="proy-a", texto="Quiero hablar del precio")
    assert p["plan"] and p["espera_s"] == gestion.ESPERA_S  # gasta cuota: N1 con 10 s
    assert p["http"] == {
        "url": "/api/sesiones",
        "metodo": "POST",
        "cuerpo": {"scope": "proy-a", "texto": "Quiero hablar del precio"},
    }
    assert p["resultado"] == "nueva" and "cancela" in p["texto"] and "deshaz" not in p["texto"]
    assert mundo.conv(accion="nueva", proyecto="proy-a")["ok"] is False  # sin mensaje
    assert mundo.conv(accion="nueva", texto="hola")["ok"] is False  # sin proyecto


def test_parar_pide_si_y_solo_si_hay_algo_en_marcha(mundo: Mundo) -> None:
    _sesion(mundo.store, "aaaa1111-0000", "Lista de espera", 30)
    vacio = mundo.conv(accion="parar", actual="aaaa1111-0000")
    assert "http" not in vacio and "no está haciendo nada" in vacio["texto"]
    mundo.store.set(
        "runs", "r1", {"session": "aaaa1111-0000", "status": "running", "createdAt": "x"}, None
    )
    p = mundo.conv(accion="parar", actual="aaaa1111-0000")
    assert p["confirmar"] is True and p["espera_s"] == 0  # N2: «sí» explícito
    assert p["http"]["url"] == "/api/sesiones/aaaa1111-0000/parar" and p["deshacer"] is None
    assert "Dime «sí»" in p["texto"]


# --- integraciones --------------------------------------------------------------------------


def test_el_estado_cuenta_gasto_y_tope_pero_nunca_la_clave(mundo: Mundo) -> None:
    _con_clave(mundo, "fal", activo=True)
    todo = mundo.integ(accion="estado")
    texto = todo["texto"] + " ".join(todo["integraciones"])
    assert CLAVE not in texto and "4321" not in texto and "…" not in texto
    assert todo["total"] >= 6 and "sin clave" in texto
    assert any("activa" in x and "conectada" in x for x in todo["integraciones"])
    una = mundo.integ(accion="estado", integracion="fal")
    assert "tope de 30 €" in una["texto"] and CLAVE not in str(una)
    assert "conectada" in una["texto"]
    assert mundo.integ(accion="estado", integracion="claude")["ok"] is True
    # Una integración que suma una extensión sale con su gasto del mes.
    voz = mundo.integ(accion="estado", integracion="voz-ext")
    assert "1,5 € de un tope de 20 €" in voz["texto"]


def test_una_integracion_que_no_existe_o_es_ambigua_no_hace_nada(mundo: Mundo) -> None:
    p = mundo.integ(accion="probar", integracion="opencode")
    assert p["ok"] is False and "Hay varias" in p["texto"]
    assert mundo.integ(accion="activar")["ok"] is False
    assert "No conozco" in mundo.integ(accion="estado", integracion="slack")["texto"]


def test_activar_y_desactivar_conservan_la_clave_y_se_deshacen(mundo: Mundo) -> None:
    _con_clave(mundo, "fal")
    _con_clave(mundo, "openrouter", activo=True)
    p = mundo.integ(accion="activar", integracion="fal")
    assert p["espera_s"] == 0 and not p.get("confirmar")  # N1: al momento, con «deshaz»
    assert p["http"] == {
        "url": "/api/integraciones/fal",
        "metodo": "POST",
        "cuerpo": {"activo": True},
    }
    assert "OpenRouter queda desactivada" in p["texto"]
    _hacer(mundo, p)
    filas = mundo.filas()
    assert filas["fal"]["activo"] is True and filas["openrouter"]["activo"] is False
    _deshacer(mundo, p)  # exacto: vuelve OpenRouter
    filas = mundo.filas()
    assert filas["openrouter"]["activo"] is True and filas["fal"]["activo"] is False

    off = mundo.integ(accion="desactivar", integracion="openrouter")
    _hacer(mundo, off)
    filas = mundo.filas()
    assert filas["openrouter"]["activo"] is False
    assert "la clave se conserva" in off["texto"]
    assert filas["openrouter"]["estado"] == "conectado"  # la clave sigue ahí
    _deshacer(mundo, off)
    assert mundo.filas()["openrouter"]["activo"] is True
    # Ya como estaba: no hay nada que hacer.
    assert "ya está activa" in mundo.integ(accion="activar", integracion="openrouter")["texto"]


def test_activar_sin_clave_lleva_a_la_pantalla_y_no_cambia_nada(mundo: Mundo) -> None:
    p = mundo.integ(accion="activar", integracion="fal")
    assert p["ok"] is False and p["pantalla"] == "ajustes" and "http" not in p
    p = mundo.integ(accion="probar", integracion="fal")
    assert p["pantalla"] == "ajustes" and "http" not in p
    # Las que no son de imagen no se activan.
    assert "solo las de imagen" in mundo.integ(accion="activar", integracion="voz-ext")["texto"]


def test_conectar_y_desconectar_son_solo_pantalla(mundo: Mundo) -> None:
    _con_clave(mundo, "fal")
    for accion in ("conectar", "desconectar"):
        p = mundo.integ(accion=accion, integracion="fal")
        assert p["pantalla"] == "ajustes" and "http" not in p and "plan" not in p
        assert CLAVE not in str(p)
    # La voz no borra claves, solo ofrece desactivar.
    assert (
        "No borro claves por voz" in mundo.integ(accion="desconectar", integracion="fal")["texto"]
    )
    assert mundo.filas()["fal"]["estado"] == "conectado"


def test_el_tope_es_dinero_y_pide_si_antes(mundo: Mundo) -> None:
    _con_clave(mundo, "fal")
    p = mundo.integ(accion="tope", integracion="fal", importe=50)
    assert p["confirmar"] is True and p["espera_s"] == 0  # N2
    assert "50 €" in p["texto"] and "30 €" in p["texto"] and "Dime «sí»" in p["texto"]
    assert p["http"]["cuerpo"] == {"topeEur": 50.0}
    _hacer(mundo, p)
    assert mundo.filas()["fal"]["topeEur"] == 50.0
    _deshacer(mundo, p)
    assert mundo.filas()["fal"]["topeEur"] == 30.0
    # Un importe imposible no llega a la ruta.
    for malo in (0, -5, 5000):
        assert mundo.integ(accion="tope", integracion="fal", importe=malo)["ok"] is False
    assert mundo.integ(accion="tope", integracion="fal")["ok"] is False
    assert "no tiene tope" in mundo.integ(accion="tope", integracion="claude", importe=5)["texto"]


def test_probar_es_inmediato_salvo_opencode_que_gasta_un_token(mundo: Mundo) -> None:
    _con_clave(mundo, "fal")
    p = mundo.integ(accion="probar", integracion="fal")
    assert p["espera_s"] == 0 and p["resultado"] == "probar"
    assert p["http"] == {"url": "/api/integraciones/fal/probar", "metodo": "POST", "cuerpo": {}}
    assert "solo de lectura" in mundo.integ(accion="probar", integracion="claude")["texto"]


def test_lo_que_espera_se_cancela_y_lo_hecho_se_deshace(mundo: Mundo) -> None:
    """Lo pendiente se cancela (como el botón «Cancelar»); «deshaz» solo lo hecho."""
    p = mundo.conv(accion="nueva", proyecto="proy-a", texto="hola")
    assert p["espera_s"] and "«cancela»" in p["texto"] and "deshaz" not in p["texto"].lower()
    texto = " ".join(d["description"] for d in gestion.declaraciones([]))
    assert "«cancela»" in texto and "«deshaz» (lo ya hecho)" in texto


def test_lo_que_devuelve_una_prueba_no_deja_pasar_nada_parecido_a_una_clave() -> None:
    assert (
        gestion.sin_secretos("Falla: sk-" + "abcdefghijklmnopqrstuvwxyz123456 no vale")
        == "Falla: … no vale"
    )
    assert "api.proveedor.com/v1" not in gestion.sin_secretos(
        "https://api.proveedor.com/v1/models/abcdefgh"
    )
    assert len(gestion.sin_secretos("a " * 200)) <= 120


# --- lo que declara la voz ---------------------------------------------------------------------------


def test_las_declaraciones_no_nombran_a_nadie_y_usan_el_nombre_registrado() -> None:
    texto = " ".join(d["description"] for d in gestion.declaraciones([]))
    assert "cuando el usuario diga «sí»" in texto and "mensaje del usuario en `texto`" in texto
    mazo_preferencias.registrar_usuario("Ana")
    texto = " ".join(d["description"] for d in gestion.declaraciones([]))
    assert "cuando Ana diga «sí»" in texto and "mensaje de Ana en `texto`" in texto


def test_las_integraciones_que_elige_la_voz_salen_del_catalogo_de_la_pantalla() -> None:
    """Las mismas, y en el mismo orden, que enseña `Integraciones.filas`; una extensión suma las suyas
    sin que el paquete las conozca."""
    base = gestion.ids_integraciones()
    assert base == [
        "claude",
        "openrouter",
        "fal",
        "openai",
        "local",
        "opencode-go",
        "opencode",
        "gmail",
    ]
    con_voz = gestion.ids_integraciones([VOZ_FALSA])
    assert con_voz == [*base[:-1], "voz-ext", "gmail"]  # entre OpenCode y el correo
    decl = {d["name"]: d for d in gestion.declaraciones([], con_voz)}
    props = decl["integraciones"]["parameters"]["properties"]
    assert props["integracion"]["enum"] == con_voz
    # Ninguna declaración tiene un campo para una clave: no se puede dictar por aquí.
    assert "clave" not in props


def test_las_filas_siguen_el_orden_de_ids_integraciones(mundo: Mundo) -> None:
    filas = gestion.filas_integraciones(mundo.store, None, AHORA)
    assert [f["id"] for f in filas] == ["claude"] and filas[0]["soloLectura"] is True
    registro = Integraciones(
        mundo.store.path.parent / "x.json", catalogo=[*integraciones_imagen(), VOZ_FALSA]
    )
    ids = [f["id"] for f in gestion.filas_integraciones(mundo.store, registro, AHORA)]
    assert ids == gestion.ids_integraciones([VOZ_FALSA])


def test_las_herramientas_de_las_extensiones_van_al_final() -> None:
    def hola(_n: Any, _a: Mapping[str, Any]) -> Mapping[str, Any]:
        return {"ok": True, "texto": "Hola."}

    ext = HerramientaVoz("saludar", {"name": "saludar", "description": "Saluda."}, hola)
    nombres = [
        d["name"] for d in gestion.declaraciones_de_voz([], AporteLlamada(herramientas=[ext]))
    ]
    assert nombres[-3:] == ["conversaciones", "integraciones", "saludar"]
    assert nombres[0] == "mazo" and "preferencia" in nombres
    assert [d["name"] for d in gestion.declaraciones_de_voz([])][-2:] == [
        "conversaciones",
        "integraciones",
    ]


def test_el_paquete_no_importa_sb() -> None:
    codigo = (
        "import sys, bandeja.llamada.gestion;"
        "print([m for m in sys.modules if m == 'sb' or m.startswith('sb.')])"
    )
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, check=True)
    assert r.stdout.strip() == "[]"
