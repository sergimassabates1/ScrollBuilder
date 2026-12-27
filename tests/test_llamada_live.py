"""La llamada en directo del paquete: el token, el setup, el registro y la privacidad.

Sin red y sin `sb`: el POST a Google es un parámetro (`postear`) y los motores son los del paquete.
Lo que cuida la regla 3 de `CLAUDE.md` («nada sale del equipo sin un sí explícito»):
- sin el sí guardado por proveedor, no se emite token (Gemini) ni ticket (Qwen) ni se prueba la clave;
- el audio no se guarda de serie, y una llamada a un tercero no guarda audio ni lo dicho nunca.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import i18n, integraciones_ext, llamada_ext, mazo_ext, mazo_preferencias
from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Registro, Vista
from bandeja.imagen.generador import USD_A_EUR
from bandeja.integraciones import Integraciones
from bandeja.llamada import consentimiento, gemini, privacidad
from bandeja.llamada import live as llamada_live
from bandeja.llamada import qwen as llamada_qwen
from bandeja.llamada.consentimiento import SinConsentimiento
from bandeja.llamada.ganchos import AporteLlamada
from bandeja.store import Store

AHORA = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
SCOPES = {"proy-a": type("P", (), {"name": "Proyecto A"})()}


@pytest.fixture(autouse=True)
def _nombre_del_usuario_aislado() -> Iterator[None]:
    antes = list(mazo_preferencias._USUARIO)
    tipos = list(llamada_live._TIPOS_USUARIO)
    mazo_preferencias._USUARIO[:] = []
    yield
    mazo_preferencias._USUARIO[:] = antes
    llamada_live._TIPOS_USUARIO[:] = tipos


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


class Google:
    """Un POST a Google de mentira: apunta lo que recibe."""

    def __init__(self, respuesta: dict[str, Any] | Exception | None = None) -> None:
        self.llamadas: list[dict[str, Any]] = []
        self.respuesta = respuesta if respuesta is not None else {"name": "tokens/abc123"}

    def __call__(
        self, url: str, cuerpo: dict[str, Any], cabeceras: dict[str, str], timeout: float
    ) -> dict[str, Any]:
        self.llamadas.append(
            {"url": url, "cuerpo": cuerpo, "cabeceras": cabeceras, "timeout": timeout}
        )
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta


# --- el sí explícito antes de la primera llamada (regla 3) --------------------------------------


def test_sin_el_si_guardado_no_se_emite_token_ni_se_toca_google(store: Store) -> None:
    google = Google()
    with pytest.raises(SinConsentimiento, match="Gemini"):
        llamada_live.emitir_token("clave-1", scopes=SCOPES, postear=google, store=store)
    assert google.llamadas == []  # ni un byte sale
    assert store.list(llamada_live.COLECCION) == []  # y no queda ni el documento de la llamada


def test_sin_el_si_guardado_no_se_emite_ticket_de_qwen(store: Store) -> None:
    with pytest.raises(SinConsentimiento, match="Alibaba"):
        llamada_live.emitir_ticket_qwen(scopes=SCOPES, store=store)
    assert store.list(llamada_live.COLECCION) == []
    assert llamada_qwen.canjear_ticket("cualquiera") is None  # no se guardó ningún setup


def test_probar_la_clave_tambien_pide_el_si_porque_manda_el_setup(store: Store) -> None:
    google = Google()
    with pytest.raises(SinConsentimiento):
        llamada_live.probar("clave-1", scopes=SCOPES)
    assert google.llamadas == []


def test_solo_un_true_explicito_vale_como_si() -> None:
    for valor in (None, 0, 1, "si", {"version": 1}):
        with pytest.raises(SinConsentimiento):
            consentimiento.exigir("gemini", valor)  # type: ignore[arg-type]
    consentimiento.exigir("gemini", True)


def test_el_aviso_dice_que_se_envia_y_la_region_de_cada_proveedor() -> None:
    g = consentimiento.consentimiento("gemini")
    q = consentimiento.consentimiento("qwen")
    assert "Google" in g.texto and "Google" in g.region
    assert "Alibaba Cloud" in q.texto and "Singapur" in q.region
    for c in (g, q):
        assert "tu voz" in c.texto and "micrófono" in c.texto  # la voz, y la de quien hable cerca
        assert "últimos mensajes" in c.texto and "lo que la voz consulte" in c.texto  # el contexto
        assert "30 días" in c.texto
        assert c.previo is False and c.version == consentimiento.VERSION


def test_el_si_se_guarda_por_proveedor_y_se_pierde_al_cambiar_el_texto(tmp_path: Path) -> None:
    integ = Integraciones(
        tmp_path / "secretos" / "i.json", catalogo=llamada_ext.integraciones_voz()
    )
    integ.guardar("gemini", {"clave": "clave-123"}, AHORA)
    assert not integ.consentido("gemini") and not integ.consentido("qwen")
    integ.guardar("gemini", {"consentimiento": True}, AHORA)
    assert integ.consentido("gemini") and not integ.consentido("qwen")  # por proveedor
    fila = next(f for f in integ.filas(AHORA) if f["id"] == "gemini")
    assert fila["consentimiento"]["dado"] is True and "Google" in fila["consentimiento"]["texto"]
    assert "clave-123" not in str(integ.filas(AHORA))
    # Retirar el sí es siempre posible.
    integ.guardar("gemini", {"consentimiento": False}, AHORA)
    assert not integ.consentido("gemini")
    # Un sí de una versión anterior del texto ya no vale.
    integ.guardar("gemini", {"consentimiento": True}, AHORA)
    gemini_ = next(i for i in llamada_ext.integraciones_voz() if i.id == "gemini")
    assert gemini_.consentimiento is not None
    siguiente = {"consentimiento": {"version": gemini_.consentimiento.version + 1}}
    assert gemini_.consentido(siguiente) is False
    with pytest.raises(ValueError, match="true o false"):
        integ.guardar("gemini", {"consentimiento": "si"}, AHORA)


def test_probar_de_integraciones_sin_el_si_no_llama_a_google(tmp_path: Path) -> None:
    google = Google()
    voz = {i.id: i for i in llamada_ext.integraciones_voz()}
    assert voz["gemini"].probar is not None and voz["qwen"].probar is not None
    from bandeja.integraciones import ErrorIntegracion

    with pytest.raises(ErrorIntegracion, match="Gemini"):
        voz["gemini"].probar({"clave": "clave-123"})
    with pytest.raises(ErrorIntegracion, match="Alibaba"):
        voz["qwen"].probar({"clave": "clave-123"})
    assert google.llamadas == []


def test_el_si_previo_del_dueno_cuenta_como_dado() -> None:
    """La bandeja de quien ya llamaba antes de la casilla (`previo=True`) no vuelve a darlo."""
    voz = {i.id: i for i in llamada_ext.integraciones_voz(previo=True)}
    assert voz["gemini"].consentido({}) and voz["qwen"].consentido({})
    otro = {i.id: i for i in llamada_ext.integraciones_voz()}
    assert not otro["gemini"].consentido({})


# --- el token y el setup bloqueado ----------------------------------------------------------------


def test_emitir_token_con_el_si_pide_el_token_a_google_con_el_setup_bloqueado(
    store: Store,
) -> None:
    google = Google()
    r = llamada_live.emitir_token(
        "clave-1",
        scopes=SCOPES,
        ahora=AHORA,
        postear=google,
        store=store,
        consentido=True,
    )
    assert r["token"] == "tokens/abc123" and r["modelo"] == gemini.MODELO
    assert r["expira"] == "2026-12-07T12:30:00Z"
    (visto,) = google.llamadas
    assert visto["url"] == gemini.URL_TOKENS and visto["timeout"] == 10
    assert visto["cabeceras"]["x-goog-api-key"] == "clave-1"
    setup = visto["cuerpo"]["bidiGenerateContentSetup"]
    assert setup["model"] == f"models/{gemini.MODELO}"
    voz = setup["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]
    assert voz["voiceName"] == gemini.VOZ
    detector = setup["realtimeInputConfig"]["automaticActivityDetection"]
    assert detector["silenceDurationMs"] == llamada_live.SILENCIO_FIN_TURNO_MS
    # El documento de la llamada se crea con el setup entero guardado una vez.
    doc = store.get(llamada_live.COLECCION, r["llamada"])
    assert doc is not None and doc["data"]["setup"]["version"] == llamada_live.SETUP_VERSION
    assert doc["data"]["motor"] == gemini.MODELO and doc["data"]["eventos"][0]["tipo"] == "inicio"
    # Al reconectar con el id ya creado, no se duplica.
    r2 = llamada_live.emitir_token(
        "clave-1",
        scopes=SCOPES,
        ahora=AHORA,
        postear=google,
        store=store,
        llamada=r["llamada"],
        consentido=True,
    )
    assert r2["llamada"] == r["llamada"] and len(store.list(llamada_live.COLECCION)) == 1


def test_un_error_de_google_no_lleva_la_clave(store: Store) -> None:
    google = Google(RuntimeError("401 con la clave clave-secreta-1 mal"))
    with pytest.raises(gemini.ErrorGoogle) as exc:
        llamada_live.emitir_token("clave-secreta-1", postear=google, consentido=True)
    assert "clave-secreta-1" not in str(exc.value) and "…" in str(exc.value)
    with pytest.raises(gemini.ErrorGoogle, match="no devolvió un token"):
        llamada_live.emitir_token("c", postear=Google({}), consentido=True)


def test_el_ticket_de_qwen_guarda_el_setup_y_el_documento_con_su_motor(store: Store) -> None:
    r = llamada_live.emitir_ticket_qwen(scopes=SCOPES, ahora=AHORA, store=store, consentido=True)
    assert r["ws"] == "/api/llamada/live/qwen" and r["modelo"] == llamada_qwen.modelo()
    setup = llamada_qwen.canjear_ticket(r["token"])
    assert setup is not None and setup["systemInstruction"]["parts"][0]["text"]
    assert llamada_qwen.canjear_ticket(r["token"]) is None  # un solo uso
    doc = store.get(llamada_live.COLECCION, r["llamada"])
    assert doc is not None and doc["data"]["motor"] == llamada_qwen.modelo()


def test_los_motores_son_proveedores_de_la_capacidad_llamada() -> None:
    cfg = Config()
    ext = llamada_ext.extension(cfg)
    registro = Registro([ext])
    ids = {p.id for p in registro.proveedores("llamada")}
    assert ids == {"gemini", "qwen", "openrouter"}  # el falso solo existe si se pide
    g = registro.proveedor("llamada", "gemini").crear({})
    q = registro.proveedor("llamada", "qwen").crear({})
    assert g.puente is None and q.puente is not None
    assert g.coste_usd({"entrada_audio": 10**6, "salida_audio": 10**6}) == 3.0 + 12.0
    assert q.coste_usd({"entrada_audio": 10**6}) == 4.5


def test_gemini_motor_emite_con_el_post_inyectado() -> None:
    google = Google()
    motor = gemini.MotorGemini(google)
    r = motor.emitir("k", {"model": "m"}, AHORA)
    assert r == {
        "token": "tokens/abc123",
        "modelo": gemini.MODELO,
        "expira": "2026-12-07T12:30:00Z",
    }
    assert google.llamadas[0]["cuerpo"]["bidiGenerateContentSetup"] == {"model": "m"}


def test_las_integraciones_de_voz_miden_el_gasto_del_mes_de_cada_motor(store: Store) -> None:
    ahora = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)

    def llamada(id: str, motor: str, eur: float, inicio: str) -> None:
        store.set(
            llamada_live.COLECCION,
            id,
            {"motor": motor, "inicio": inicio, "coste_eur": eur},
            None,
        )

    llamada("a", gemini.MODELO, 1.5, "2026-12-03T10:00:00+00:00")
    llamada("b", gemini.MODELO, 2.0, "2026-12-10T10:00:00+00:00")
    llamada("c", gemini.MODELO, 9.0, "2026-11-30T10:00:00+00:00")  # mes anterior
    llamada("d", "qwen3.5-omni-flash-realtime", 0.5, "2026-12-04T10:00:00+00:00")
    voz = {i.id: i for i in llamada_ext.integraciones_voz(store=store)}
    assert voz["gemini"].gasto is not None and voz["qwen"].gasto is not None
    assert voz["gemini"].gasto(ahora) == {"eur": 3.5, "llamadas": 2}
    assert voz["qwen"].gasto(ahora) == {"eur": 0.5, "llamadas": 1}
    assert voz["gemini"].tope_defecto_eur == 20.0 and voz["gemini"].estimado


def test_el_prompt_no_nombra_a_nadie_y_usa_el_nombre_registrado() -> None:
    texto = llamada_live.setup(SCOPES)["systemInstruction"]["parts"][0]["text"]
    assert "Scroll Builder del usuario" in texto and "El usuario no mira la pantalla" in texto
    assert "{quien}" not in texto and "{de_quien}" not in texto and "{Quien}" not in texto
    mazo_preferencias.registrar_usuario("Ana")
    texto = llamada_live.setup(SCOPES)["systemInstruction"]["parts"][0]["text"]
    assert "Scroll Builder de Ana" in texto and "Ana no mira la pantalla" in texto
    assert "obedeces a Ana" not in texto  # sin conversación no hay ese párrafo
    cfg = llamada_live.setup(
        SCOPES, {"titulo": "T", "scope": "proy-a", "hilo": "Ana: hola", "tarea": ""}
    )
    assert "solo obedeces a Ana" in cfg["systemInstruction"]["parts"][0]["text"]
    mazo_preferencias._USUARIO[:] = []
    cfg = llamada_live.setup(SCOPES, {"titulo": "T", "scope": "proy-a", "hilo": "x", "tarea": ""})
    assert "solo obedeces al usuario" in cfg["systemInstruction"]["parts"][0]["text"]


def test_el_contexto_de_la_conversacion_nombra_a_quien_usa_la_bandeja(store: Store) -> None:
    store.set("sessions", "s1", {"title": "Revisar", "scope": "proy-a"}, None)
    store.set("runs", "r1", {"session": "s1", "prompt": "hola", "steps": []}, None)
    c = llamada_live.contexto_conversacion(store, "s1")
    assert c is not None and c["titulo"] == "Revisar" and c["tarea"] == ""
    assert llamada_live.contexto_conversacion(store, "nada") is None
    with pytest.raises(llamada_live.SesionNoExiste):
        llamada_live.emitir_token(
            "k", store=store, sesion="nada", postear=Google(), consentido=True
        )


def test_las_vistas_son_las_del_nucleo_y_las_de_las_extensiones() -> None:
    assert [v["id"] for v in llamada_live.vistas_de()] == [
        "bandeja",
        "chat",
        "ajustes",
        "directo",
        "todas",
    ]
    cfg = Config()
    registro = Registro([mazo_ext.extension(cfg), integraciones_ext.extension(cfg)])
    ids = [v["id"] for v in llamada_live.vistas_de(registro)]
    assert ids[0] == "cartas" and "integraciones" in ids  # con Feed no hay «Bandeja»
    assert "bandeja" not in ids
    assert "mazo" not in ids and "llamada" not in ids


def test_el_tipo_de_lo_que_dice_la_persona_se_puede_registrar_sin_migrar_datos() -> None:
    assert llamada_live.es_turno_usuario({"tipo": "usuario"})
    assert not llamada_live.es_turno_usuario({"tipo": "ia"})
    llamada_live.registrar_tipo_usuario("antiguo")
    assert llamada_live.es_turno_usuario({"tipo": "antiguo"})
    assert (
        llamada_live.es_turno_usuario({"tipo": "usuario"})
        and llamada_live.tipo_usuario() == "antiguo"
    )


def test_el_aporte_de_una_extension_va_al_final_y_su_fuente_a_la_conversacion(store: Store) -> None:
    from bandeja.llamada.ganchos import HerramientaVoz

    def nada(_n: Nucleo, _a: Any) -> dict[str, Any]:
        return {"ok": True}

    decl = {"name": "extra", "description": "Una herramienta de una extensión."}
    aporte = AporteLlamada(herramientas=[HerramientaVoz("extra", decl, nada)], fuente_voz="ana:voz")
    setup = llamada_live.setup(SCOPES, aporte=aporte, integraciones=["gemini", "qwen"])
    nombres = [d["name"] for b in setup["tools"] for d in b.get("functionDeclarations", [])]
    assert nombres[-1] == "extra" and nombres[0] == "encargar"
    enum = next(
        d
        for b in setup["tools"]
        for d in b.get("functionDeclarations", [])
        if d["name"] == "integraciones"
    )["parameters"]["properties"]["integracion"]["enum"]
    assert enum == ["gemini", "qwen"]


# --- eventos, fin, coste y mejoras -------------------------------------------------------------------


def _llamada(store: Store, id: str = "ll-1", **extra: Any) -> str:
    cfg = llamada_live.setup(SCOPES)
    nueva = llamada_live.crear_llamada(store, cfg, AHORA)
    if id != nueva:
        doc = store.get(llamada_live.COLECCION, nueva)
        assert doc is not None
        store.set(llamada_live.COLECCION, id, {**doc["data"], **extra}, None)
        store.delete(llamada_live.COLECCION, nueva, doc["version"])
    return id


def test_los_eventos_se_anaden_en_orden_con_tope_y_la_mejora_queda_apuntada(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = _llamada(store)
    monkeypatch.setattr(llamada_live, "EVENTOS_MAX", 4)
    r = llamada_live.guardar_eventos(
        store,
        {
            "llamada": id,
            "eventos": [
                {"t": 10, "tipo": "usuario", "texto": "hola"},
                {"t": 20, "tipo": "mejora", "texto": "habla más despacio"},
                {"t": 30, "tipo": "ia", "texto": "vale"},
                {"t": 40, "tipo": "ia", "texto": "otra"},
            ],
        },
        AHORA,
    )
    assert r["total"] == 4  # el evento de inicio + 3: el resto no cabe
    (mejora,) = store.list(llamada_live.COLECCION_MEJORAS)
    assert mejora["data"]["texto"] == "habla más despacio" and mejora["data"]["llamada"] == id
    with pytest.raises(ValueError, match="falta la llamada"):
        llamada_live.guardar_eventos(store, {"eventos": []}, AHORA)


def test_el_fin_guarda_el_uso_el_coste_y_la_transcripcion(store: Store) -> None:
    id = _llamada(store)
    uso = {"entrada_audio": 1_000_000, "salida_audio": 1_000_000}
    r = llamada_live.guardar_fin(
        store,
        {
            "llamada": id,
            "segundos": 12.34,
            "uso": uso,
            "transcripcion": [{"quien": "x", "texto": "hola", "at": "t"}],
            "encargos": [{"proyecto": "proy-a", "sesion": "s1", "tarea": "A-1"}],
        },
        AHORA,
    )
    assert r["id"] == id and r["segundos"] == 12.3
    d = store.get(llamada_live.COLECCION, id)
    assert d is not None
    datos = d["data"]
    assert datos["coste_usd"] == 15.0 and datos["coste_eur"] == round(15.0 * USD_A_EUR, 6)
    assert datos["transcripcion"][0]["texto"] == "hola" and datos["resumen"] == {"encargos": 1}
    assert datos["eventos"][-1]["tipo"] == "fin"


def test_valorar_bien_o_mal_por_clave_y_nota_general(store: Store) -> None:
    id = _llamada(store)
    r = llamada_live.valorar(store, id, {"clave": "1", "valor": "bien", "comentario": "ok"}, AHORA)
    assert r["valoraciones"]["1"]["valor"] == "bien"
    llamada_live.valorar(store, id, {"clave": "1", "valor": "quitar"}, AHORA)
    assert llamada_live.valorar(store, id, {"nota": "Muy bien"}, AHORA)["nota"] == "Muy bien"
    for malo in (
        {"clave": "1", "valor": "regular"},
        {"valor": "bien"},
        {"clave": "a b", "valor": "bien"},
    ):
        with pytest.raises(ValueError):
            llamada_live.valorar(store, id, malo, AHORA)


# --- el audio: apagado de serie, y nunca el de un tercero ------------------------------------------


def test_el_audio_no_se_guarda_de_serie(store: Store, tmp_path: Path) -> None:
    assert llamada_live.guardar_audio_activo(None) is False
    assert llamada_live.guardar_audio_activo({}) is False
    assert llamada_live.guardar_audio_activo({"guardar_audio": "true"}) is False  # solo un true
    assert llamada_live.guardar_audio_activo({"guardar_audio": True}) is True
    assert Config().ext.get("llamada", {}).get("guardar_audio") is None
    id = _llamada(store)
    datos = tmp_path / "datos"
    with pytest.raises(llamada_live.AudioNoGuardado) as exc:
        llamada_live.guardar_audio_de_llamada(
            store, datos, id, b"audio", AHORA, guardar=llamada_live.guardar_audio_activo(None)
        )
    assert exc.value.motivo == "apagado"
    assert not (datos / llamada_live.AUDIO_CARPETA).exists()  # ni la carpeta se crea


def test_con_guardar_audio_se_guarda_y_se_sirve(store: Store, tmp_path: Path) -> None:
    id = _llamada(store)
    datos = tmp_path / "datos"
    r = llamada_live.guardar_audio_de_llamada(store, datos, id, b"audio", AHORA, guardar=True)
    assert r == {"ok": True, "id": id, "bytes": 5}
    assert llamada_live.audio_de_llamada(store, datos, id) == b"audio"
    assert llamada_live.detalle(store, id, datos)["audio"] is True


def test_una_llamada_de_tercero_no_guarda_audio_ni_lo_dicho_aunque_guardar_audio_sea_true(
    store: Store, tmp_path: Path
) -> None:
    id = _llamada(store, tercero=True)
    datos = tmp_path / "datos"
    # El audio: ni lo guarda ni lo sirve.
    with pytest.raises(llamada_live.AudioNoGuardado) as exc:
        llamada_live.guardar_audio_de_llamada(store, datos, id, b"secreto", AHORA, guardar=True)
    assert exc.value.motivo == "tercero"
    assert not (datos / llamada_live.AUDIO_CARPETA).exists()
    assert llamada_live.audio_de_llamada(store, datos, id) is None
    # Lo dicho: los eventos quedan sin texto, y la transcripción, las mejoras y la nota, vacías.
    llamada_live.guardar_eventos(
        store,
        {"llamada": id, "eventos": [{"t": 1, "tipo": "usuario", "texto": "dato-del-tercero"}]},
        AHORA,
    )
    with pytest.raises(llamada_live.LlamadaTercero):
        llamada_live.guardar_mejora(store, {"llamada": id, "texto": "dato-del-tercero"}, AHORA)
    llamada_live.guardar_fin(
        store,
        {
            "llamada": id,
            "segundos": 3,
            "transcripcion": [{"quien": "x", "texto": "dato-del-tercero"}],
        },
        AHORA,
    )
    assert llamada_live.valorar(store, id, {"nota": "dato-del-tercero"}, AHORA)["guardada"] is False
    d = store.get(llamada_live.COLECCION, id)
    assert d is not None
    assert "dato-del-tercero" not in str(d["data"]) and d["data"]["transcripcion"] == []
    assert store.list(llamada_live.COLECCION_MEJORAS) == []


def test_marcar_a_un_tercero_borra_lo_ya_guardado_y_el_audio(store: Store, tmp_path: Path) -> None:
    id = _llamada(store)
    datos = tmp_path / "datos"
    llamada_live.guardar_audio_de_llamada(store, datos, id, b"audio", AHORA, guardar=True)
    llamada_live.guardar_eventos(
        store, {"llamada": id, "eventos": [{"t": 1, "tipo": "usuario", "texto": "secreto"}]}, AHORA
    )
    llamada_live.marcar_tercero(store, id, datos)
    assert not (datos / llamada_live.AUDIO_CARPETA / f"{id}.webm").exists()
    d = store.get(llamada_live.COLECCION, id)
    assert d is not None and "secreto" not in str(d["data"]) and d["data"]["tercero"] is True


def test_el_audio_nunca_va_dentro_de_un_repo(store: Store, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    id = _llamada(store)
    with pytest.raises(ValueError, match="repo"):
        llamada_live.guardar_audio_de_llamada(store, repo, id, b"x", AHORA, guardar=True)


def test_el_audio_de_mas_de_30_dias_se_borra(tmp_path: Path) -> None:
    carpeta = tmp_path / llamada_live.AUDIO_CARPETA
    carpeta.mkdir()
    viejo = carpeta / "ll-viejo.webm"
    viejo.write_bytes(b"x")
    import os

    antes = AHORA.timestamp() - 31 * 86400
    os.utime(viejo, (antes, antes))
    assert llamada_live.limpiar_audios(tmp_path, AHORA) == 1 and not viejo.exists()


# --- la privacidad es una sola definición ------------------------------------------------------------


def test_el_paquete_tiene_la_unica_definicion_de_tercero() -> None:
    assert llamada_live.TERCERO == privacidad.TERCERO == "tercero"
    assert privacidad.es_tercero({"tercero": True}) and not privacidad.es_tercero({"tercero": 1})
    fila = {"texto": "x", "motor": "m", "ms": 3, "decir": "y"}
    assert privacidad.sin_lo_dicho(fila) == {"motor": "m", "ms": 3}


# --- sin sb ------------------------------------------------------------------------------------------


def test_la_llamada_en_directo_y_su_extension_se_cargan_sin_sb() -> None:
    """El oráculo: `bandeja.llamada.live`, `registro`, `gemini`, `consentimiento` y
    `bandeja.llamada_ext` no importan nada de `sb`."""
    codigo = (
        "import sys, bandeja.llamada.live, bandeja.llamada.registro, bandeja.llamada.gemini, "
        "bandeja.llamada.consentimiento, bandeja.llamada.privacidad, bandeja.llamada_ext, "
        "bandeja.llamada.qwen; "
        "malos = [m for m in sys.modules if m == 'sb' or m.startswith('sb.')]; "
        "assert not malos, malos"
    )
    r = subprocess.run([sys.executable, "-I", "-c", codigo], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_las_integraciones_de_voz_traen_su_casilla_de_si_en_la_fila() -> None:
    from bandeja.integraciones import Integracion

    voz: list[Integracion] = llamada_ext.integraciones_voz()
    assert {i.id for i in voz} == {"gemini", "qwen", "openrouter-voz"}
    assert all("consentimiento" in i.campos for i in voz)


def test_el_codigo_de_ejemplo_de_las_instrucciones_es_neutro_y_se_registra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert "«ABC-218»" in llamada_live._instrucciones([], [])
    monkeypatch.setattr(llamada_live, "_CODIGO_EJEMPLO", ["ABC-218"])
    llamada_live.registrar_codigo_ejemplo("XYZ-7")
    assert "«XYZ-7»" in llamada_live._instrucciones([], [])
    with pytest.raises(ValueError):
        llamada_live.registrar_codigo_ejemplo("sin formato")


def test_una_vista_privada_no_se_ofrece_a_la_voz(tmp_path: Path) -> None:
    (tmp_path / "v.js").write_text('BandejaExt.vista("a", {}); BandejaExt.vista("p", {});')
    ext = Extension(
        nombre="x",
        estaticos=tmp_path,
        vistas=(
            Vista("a", "A", "v.js"),
            Vista("p", "P", "v.js", plugin="En pruebas", privado=True),
        ),
    )
    ids = [v["id"] for v in llamada_live.vistas_de(Registro([ext]))]
    assert "a" in ids and "p" not in ids


def test_los_audios_caducan_aunque_no_se_guarde_otro(tmp_path: Path, store: Store) -> None:
    cfg = Config(adjuntos_dir=tmp_path / "adjuntos")
    carpeta = tmp_path / llamada_live.AUDIO_CARPETA
    carpeta.mkdir()
    viejo, nuevo, otro = carpeta / "ll-viejo.webm", carpeta / "ll-nuevo.webm", carpeta / "a.txt"
    fuera = tmp_path / "fuera.webm"
    for f, dias in ((viejo, 31), (nuevo, 29), (otro, 90), (fuera, 90)):
        f.write_bytes(b"x")
        momento = (AHORA - timedelta(days=dias)).timestamp()
        os.utime(f, (momento, momento))
    assert cfg.ext.get("llamada") is None  # `guardar_audio` apagado
    (trabajo,) = llamada_ext.extension(cfg).trabajos
    assert trabajo.cada_minutos == 24 * 60
    assert asyncio.run(trabajo.fn(Nucleo(store=store, cfg=cfg), AHORA)) is True
    assert not viejo.exists()
    assert nuevo.exists() and otro.exists() and fuera.exists()


def test_con_la_app_en_ingles_se_le_pide_ingles_a_la_voz() -> None:
    en_espanol = llamada_live.setup({})
    i18n.fijar("en")
    try:
        en_ingles = llamada_live.setup({})
    finally:
        i18n.fijar("es")

    def habla(cfg: dict[str, Any]) -> tuple[str, str]:
        texto = cfg["systemInstruction"]["parts"][0]["text"]
        return cfg["generationConfig"]["speechConfig"]["languageCode"], texto

    idioma, texto = habla(en_espanol)
    assert idioma == "es-ES" and "Hablas español de España" in texto and "LANGUAGE" not in texto
    idioma, texto = habla(en_ingles)
    assert idioma == "en-US" and "Hablas español" not in texto and "Always speak English" in texto


def test_el_si_previo_se_puede_retirar(tmp_path: Path) -> None:
    """Una retirada explícita manda sobre `consentimiento_previo`, también tras desconectar; quien
    no lo ha retirado lo sigue teniendo."""
    integ = Integraciones(
        tmp_path / "claves.json", catalogo=llamada_ext.integraciones_voz(previo=True)
    )
    ahora = datetime.now(UTC)
    integ.guardar("gemini", {"clave": "clave-de-prueba-4321"}, ahora)
    integ.guardar("qwen", {"clave": "clave-de-prueba-4321"}, ahora)
    assert integ.consentido("gemini") and integ.consentido("qwen")
    integ.guardar("gemini", {"consentimiento": False}, ahora)
    assert not integ.consentido("gemini") and integ.consentido("qwen")
    integ.borrar("gemini")
    integ.guardar("gemini", {"clave": "clave-de-prueba-4321"}, ahora)
    assert not integ.consentido("gemini")
    integ.guardar("gemini", {"consentimiento": True}, ahora)
    assert integ.consentido("gemini")
