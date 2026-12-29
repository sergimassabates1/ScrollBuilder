"""Web Push de la bandeja: cifrado estándar, VAPID, suscripciones y aviso a tiempo."""

import asyncio
import base64
import json
import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from starlette.testclient import TestClient

from bandeja import bandeja, feed_visto, webpush
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Extension, Registro
from bandeja.store import Store
from bandeja.webpush import Push, avisos_pendientes, b64, desb64

AHORA = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
APPLE = "https://web.push.apple.com/QGaaaaaa"
PASS = "una-contraseña-larga"


def _privada(valor_b64: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(desb64(valor_b64), "big"), ec.SECP256R1())


def _punto(privada: ec.EllipticCurvePrivateKey) -> bytes:
    return webpush._punto(privada.public_key())


def _navegador() -> tuple[ec.EllipticCurvePrivateKey, dict[str, Any]]:
    """Un móvil de mentira: su par de claves y la suscripción que mandaría."""
    privada = ec.generate_private_key(ec.SECP256R1())
    sub = {
        "endpoint": APPLE,
        "keys": {"p256dh": b64(_punto(privada)), "auth": b64(os.urandom(16))},
    }
    return privada, sub


def _descifrar(cuerpo: bytes, ua_privada: ec.EllipticCurvePrivateKey, auth: str) -> bytes:
    """Lo que hace el navegador al recibir el push (RFC 8291, sección 3.4)."""
    sal, largo = cuerpo[:16], cuerpo[20]
    as_publica = cuerpo[21 : 21 + largo]
    registro = cuerpo[21 + largo :]
    ua_publica = _punto(ua_privada)
    compartido = ua_privada.exchange(
        ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_publica)
    )
    ikm = HKDF(
        hashes.SHA256(), 32, desb64(auth), b"WebPush: info\x00" + ua_publica + as_publica
    ).derive(compartido)
    cek = HKDF(hashes.SHA256(), 16, sal, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, sal, b"Content-Encoding: nonce\x00").derive(ikm)
    plano = AESGCM(cek).decrypt(nonce, registro, None)
    assert plano.endswith(b"\x02")
    return plano[:-1]


# --- el protocolo ---------------------------------------------------------------------------


def test_cifrado_coincide_con_el_vector_de_la_rfc_8291() -> None:
    # Apéndice A de la RFC 8291: si esto pasa, cualquier servicio de push lo descifra.
    cuerpo = webpush.cifrar(
        b"When I grow up, I want to be a watermelon",
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg",
        efimera=_privada("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"),
        sal=desb64("DGv6ra1nlYgDCS1FRnbzlw"),
    )
    esperado = (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLo"
        "cInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWL"
        "VWGNWQexSgSxsj_Qulcy4a-fN"
    )
    assert b64(cuerpo) == esperado


def test_el_navegador_descifra_lo_que_cifra_el_nucleo() -> None:
    ua, sub = _navegador()
    carga = "Elige concepto: Bandeja · ñandú ✓".encode()
    cuerpo = webpush.cifrar(carga, sub["keys"]["p256dh"], sub["keys"]["auth"])
    assert _descifrar(cuerpo, ua, sub["keys"]["auth"]) == carga
    assert cuerpo[16:20] == (4096).to_bytes(4, "big")


def test_cifrar_rechaza_claves_de_longitud_incorrecta() -> None:
    with pytest.raises(ValueError, match="longitud"):
        webpush.cifrar(b"x", b64(b"corta"), b64(b"0" * 16))


def test_vapid_firma_un_jwt_que_se_verifica_con_la_clave_publica() -> None:
    privada = ec.generate_private_key(ec.SECP256R1())
    cab = webpush.autorizacion(privada, APPLE + "/ruta", "https://x.test", ahora=1000.0)
    t, k = cab.removeprefix("vapid ").split(", ")
    jwt, clave = t.removeprefix("t="), k.removeprefix("k=")
    assert desb64(clave) == _punto(privada)
    cabecera, cuerpo, firma = jwt.split(".")
    assert json.loads(desb64(cuerpo)) == {
        "aud": "https://web.push.apple.com",
        "exp": 1000 + 12 * 3600,
        "sub": "https://x.test",
    }
    assert json.loads(desb64(cabecera)) == {"typ": "JWT", "alg": "ES256"}
    crudo = desb64(firma)
    assert len(crudo) == 64
    privada.public_key().verify(
        encode_dss_signature(int.from_bytes(crudo[:32], "big"), int.from_bytes(crudo[32:], "big")),
        f"{cabecera}.{cuerpo}".encode(),
        ec.ECDSA(hashes.SHA256()),
    )


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://web.push.apple.com/x",
        "https://127.0.0.1/x",
        "https://evil.example.com/x",
        "https://web.push.apple.com.evil.com/x",
        "https://user@" + "web.push.apple.com/x",
        "https://web.push.apple.com:8443/x",
        None,
    ],
)
def test_endpoints_que_no_son_de_un_servicio_de_push_se_rechazan(endpoint: Any) -> None:
    with pytest.raises(ValueError):
        webpush.endpoint_valido(endpoint)


@pytest.mark.parametrize(
    "endpoint",
    [APPLE, "https://fcm.googleapis.com/fcm/send/abc", "https://wns2.notify.windows.com/x"],
)
def test_endpoints_de_los_servicios_conocidos_valen(endpoint: str) -> None:
    assert webpush.endpoint_valido(endpoint) == endpoint


# --- almacén y envío ---------------------------------------------------------------------------


class Servicio:
    """El servicio de push de mentira: guarda lo recibido y contesta el código que se le diga."""

    def __init__(self) -> None:
        self.recibido: list[tuple[str, bytes, dict[str, str]]] = []
        self.codigo = 201

    def __call__(self, endpoint: str, cuerpo: bytes, cabeceras: dict[str, str]) -> int:
        self.recibido.append((endpoint, cuerpo, cabeceras))
        return self.codigo


@pytest.fixture
def servicio() -> Servicio:
    return Servicio()


@pytest.fixture
def push(tmp_path: Path, servicio: Servicio) -> Push:
    return Push(tmp_path / "secretos" / "webpush.json", sub="https://x.test", enviar=servicio)


def test_claves_vapid_se_crean_una_vez_en_fichero_0600_en_carpeta_0700(push: Push) -> None:
    publica = push.clave_publica()
    assert push.clave_publica() == publica  # estable: cambiarla mataría las suscripciones
    assert len(desb64(publica)) == 65
    assert stat.S_IMODE(os.stat(push.ruta).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(push.ruta.parent).st_mode) == 0o700
    guardado = json.loads(push.ruta.read_text("utf-8"))["vapid"]
    assert guardado["publica"] == publica
    assert _punto(_privada(guardado["privada"])) == desb64(publica)


def test_las_claves_no_pueden_ir_dentro_de_un_repo(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="fuera de repos"):
        Push(tmp_path / "repo" / "webpush.json", sub="x", prohibidas=[tmp_path / "repo"])


def test_suscribir_baja_y_limites(push: Push) -> None:
    _, sub = _navegador()
    push.suscribir(sub, AHORA)
    push.suscribir(sub, AHORA)  # el mismo móvil no se duplica
    assert push.n_suscripciones() == 1
    assert push.baja("https://web.push.apple.com/otro") is False
    assert push.baja(APPLE) is True
    assert push.n_suscripciones() == 0
    with pytest.raises(ValueError, match="suscripción"):
        push.suscribir({"endpoint": APPLE}, AHORA)
    with pytest.raises(ValueError, match="longitud"):
        push.suscribir({"endpoint": APPLE, "keys": {"p256dh": "AAAA", "auth": "AAAA"}}, AHORA)
    for i in range(webpush.SUSCRIPCIONES_MAX):
        s = _navegador()[1]
        s["endpoint"] = f"https://web.push.apple.com/{i}"
        push.suscribir(s, AHORA)
    s = _navegador()[1]
    s["endpoint"] = "https://web.push.apple.com/uno-mas"
    with pytest.raises(ValueError, match="demasiados"):
        push.suscribir(s, AHORA)


def test_avisar_envia_cifrado_con_vapid_y_el_movil_lo_descifra(
    push: Push, servicio: Servicio
) -> None:
    ua, sub = _navegador()
    push.suscribir(sub, AHORA)
    cuenta = push.avisar(
        {"title": "Elige concepto: Landing", "body": "¿Cuál?", "tag": "bandeja-t1"}
    )
    assert cuenta == {"enviados": 1, "fallos": 0, "quitados": 0}
    endpoint, cuerpo, cab = servicio.recibido[0]
    assert endpoint == APPLE
    assert cab["Content-Encoding"] == "aes128gcm" and cab["Urgency"] == "high"
    assert cab["Authorization"].startswith("vapid t=")
    assert cab["Authorization"].endswith(f"k={push.clave_publica()}")
    carga = json.loads(_descifrar(cuerpo, ua, sub["keys"]["auth"]))
    assert carga["title"] == "Elige concepto: Landing" and carga["tag"] == "bandeja-t1"
    assert b"Landing" not in cuerpo  # viaja cifrado: el servicio no lo lee


def test_un_movil_dado_de_baja_por_el_servicio_se_quita(push: Push, servicio: Servicio) -> None:
    push.suscribir(_navegador()[1], AHORA)
    servicio.codigo = 410
    assert push.avisar({"title": "x"}) == {"enviados": 0, "fallos": 0, "quitados": 1}
    assert push.n_suscripciones() == 0


def test_un_fallo_pasajero_no_quita_el_movil(push: Push, servicio: Servicio) -> None:
    push.suscribir(_navegador()[1], AHORA)
    servicio.codigo = 503
    assert push.avisar({"title": "x"})["fallos"] == 1
    assert push.n_suscripciones() == 1


# --- el sondeo -----------------------------------------------------------------------------------


def _tarea(store: Store, tid: str, texto: str) -> None:
    store.set(
        "tasks",
        tid,
        {
            "id": tid,
            "scope": "proy-a",
            "title": f"Tarea {tid}",
            "status": "blocked-question",
            "createdAt": "2026-11-30T10:00:00Z",
            "question": {"text": texto, "to": "yo", "options": ["a", "b"]},
        },
        None,
    )


def _concepto(store: Store, sid: str, tool: str) -> None:
    tarjeta = [
        {
            "question": "¿Qué dirección?",
            "header": "Concepto",
            "multiSelect": False,
            "options": [{"label": "A", "imagen": "a" * 32}],
        }
    ]
    store.set("sessions", sid, {"scope": "proy-a", "title": "Landing"}, None)
    store.set(
        "runs",
        f"run-{sid}",
        {"session": sid, "status": "done", "steps": [{"id": tool, "pregunta": tarjeta}]},
        None,
    )
    doc = store.get("sessions", sid)
    assert doc is not None
    pend = {"run": f"run-{sid}", "tool": tool, "at": "2026-11-30T11:59:00Z"}
    store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def test_lo_que_ya_esperaba_al_activar_no_avisa_y_lo_nuevo_avisa_una_sola_vez(
    push: Push, servicio: Servicio, store: Store
) -> None:
    ua, sub = _navegador()
    push.suscribir(sub, AHORA)
    _tarea(store, "T-1", "¿Publicamos?")
    assert push.revisar(store, AHORA) == []  # línea base: las viejas no se avisan
    assert push.revisar(store, AHORA) == []
    assert servicio.recibido == []
    _concepto(store, "s1", "tool-1")
    assert push.revisar(store, AHORA) == ["Elige concepto: Landing"]
    assert push.revisar(store, AHORA) == []  # no se repite
    assert len(servicio.recibido) == 1
    carga = json.loads(_descifrar(servicio.recibido[0][1], ua, sub["keys"]["auth"]))
    assert carga == {
        "title": "Elige concepto: Landing",
        "body": "¿Qué dirección?",
        "tag": "bandeja-mazo",
        "sesion": "s1",
        "mazo": "c:tool-1",
        "imagen": True,
    }


def test_una_pregunta_de_tarea_nueva_o_con_otro_texto_avisa(
    push: Push, servicio: Servicio, store: Store
) -> None:
    push.suscribir(_navegador()[1], AHORA)
    push.revisar(store, AHORA)
    _tarea(store, "T-2", "¿Pagamos 20 €?")
    assert push.revisar(store, AHORA) == ["Pregunta para ti: Tarea T-2"]
    doc = store.get("tasks", "T-2")
    assert doc is not None
    store.update("tasks", "T-2", {"question": {"text": "¿Y 30 €?", "to": "yo"}}, doc["version"])
    assert push.revisar(store, AHORA) == ["Pregunta para ti: Tarea T-2"]
    assert len(servicio.recibido) == 2


def test_varias_cosas_nuevas_a_la_vez_salen_como_un_solo_aviso_con_los_conceptos_primero(
    push: Push, servicio: Servicio, store: Store
) -> None:
    ua, sub = _navegador()
    push.suscribir(sub, AHORA)
    push.revisar(store, AHORA)
    _tarea(store, "T-3", "¿Sí?")
    _concepto(store, "s2", "tool-2")
    assert push.revisar(store, AHORA) == ["Elige concepto: Landing", "Pregunta para ti: Tarea T-3"]
    assert len(servicio.recibido) == 1
    carga = json.loads(_descifrar(servicio.recibido[0][1], ua, sub["keys"]["auth"]))
    assert carga["title"] == "2 cosas nuevas por decidir" and carga["tag"] == "bandeja-mazo"
    assert carga["body"] == "Elige concepto: Landing · Pregunta para ti: Tarea T-3"
    assert carga["mazo"] == ""  # abre el mazo, sin tarjeta concreta


def test_tres_cosas_nuevas_dicen_tres(push: Push, servicio: Servicio, store: Store) -> None:
    ua, sub = _navegador()
    push.suscribir(sub, AHORA)
    push.revisar(store, AHORA)
    for n in range(3):
        _tarea(store, f"T-{n + 10}", "¿Sí?")
    push.revisar(store, AHORA)
    carga = json.loads(_descifrar(servicio.recibido[0][1], ua, sub["keys"]["auth"]))
    assert carga["title"] == "3 cosas nuevas por decidir"


def test_los_avisos_seguidos_se_agrupan_con_el_mismo_tag_y_pasado_un_rato_vuelven_a_ser_uno(
    push: Push, servicio: Servicio, store: Store
) -> None:
    ua, sub = _navegador()
    push.suscribir(sub, AHORA)
    push.revisar(store, AHORA)

    def cargas() -> list[dict[str, Any]]:
        return [json.loads(_descifrar(c, ua, sub["keys"]["auth"])) for _, c, _ in servicio.recibido]

    _tarea(store, "T-20", "¿Sí?")
    push.revisar(store, AHORA)
    _tarea(store, "T-21", "¿Y esto?")
    push.revisar(store, AHORA + timedelta(seconds=30))  # seguido: el aviso nuevo cuenta las dos
    _tarea(store, "T-22", "¿Y aquello?")
    push.revisar(store, AHORA + timedelta(seconds=60))
    assert [c["title"] for c in cargas()] == [
        "Pregunta para ti: Tarea T-20",
        "2 cosas nuevas por decidir",
        "3 cosas nuevas por decidir",
    ]
    assert {c["tag"] for c in cargas()} == {
        "bandeja-mazo"
    }  # mismo tag: cada uno sustituye al anterior
    _tarea(store, "T-23", "¿Mucho después?")
    push.revisar(store, AHORA + timedelta(minutes=10))  # fuera de la racha: otra vez uno solo
    assert cargas()[-1]["title"] == "Pregunta para ti: Tarea T-23"


def test_una_imagen_por_juzgar_nueva_avisa_y_abre_el_mazo_en_ella(
    push: Push, servicio: Servicio, store: Store
) -> None:
    ua, sub = _navegador()
    push.suscribir(sub, AHORA)
    push.revisar(store, AHORA)
    vid = "b" * 32
    store.set("sessions", "sv", {"scope": "proy-a", "title": "Casa", "lastRun": {"id": "rv"}}, None)
    paso = {"visual": {"id": vid, "clase": "imagen", "titulo": "Fachada", "origen": "generada"}}
    run = {"session": "sv", "status": "done", "endedAt": "2026-11-30T11:55:00Z", "steps": [paso]}
    store.set("runs", "rv", run, None)
    assert push.revisar(store, AHORA) == ["Imagen por juzgar: Fachada"]
    carga = json.loads(_descifrar(servicio.recibido[0][1], ua, sub["keys"]["auth"]))
    assert carga["mazo"] == f"v:{vid}" and carga["tag"] == "bandeja-mazo"


def test_lo_descartado_en_el_mazo_no_avisa(push: Push, servicio: Servicio, store: Store) -> None:
    push.suscribir(_navegador()[1], AHORA)
    push.revisar(store, AHORA)
    _tarea(store, "T-30", "¿Sí?")
    clave = bandeja.items(store, None, AHORA)["preguntas"][0]["key"]
    bandeja.descartar(store, clave, ahora=AHORA)
    assert push.revisar(store, AHORA) == [] and servicio.recibido == []


def test_un_fallo_pasajero_se_reintenta_y_no_se_pierde(
    push: Push, servicio: Servicio, store: Store
) -> None:
    push.suscribir(_navegador()[1], AHORA)
    push.revisar(store, AHORA)
    _tarea(store, "T-4", "¿Sí?")
    servicio.codigo = 503
    assert push.revisar(store, AHORA) == []
    servicio.codigo = 201
    assert push.revisar(store, AHORA) == ["Pregunta para ti: Tarea T-4"]  # el segundo intento llega


def test_un_servicio_caido_no_reintenta_para_siempre(
    push: Push, servicio: Servicio, store: Store
) -> None:
    push.suscribir(_navegador()[1], AHORA)
    push.revisar(store, AHORA)
    _tarea(store, "T-5", "¿Sí?")
    servicio.codigo = 503
    for _ in range(webpush.INTENTOS_MAX + 3):
        push.revisar(store, AHORA)
    assert len(servicio.recibido) == webpush.INTENTOS_MAX


def test_contestada_y_vuelta_a_preguntar_avisa_de_nuevo(
    push: Push, servicio: Servicio, store: Store
) -> None:
    push.suscribir(_navegador()[1], AHORA)
    push.revisar(store, AHORA)
    _tarea(store, "T-6", "¿Sí?")
    push.revisar(store, AHORA)
    doc = store.get("tasks", "T-6")
    assert doc is not None
    store.update("tasks", "T-6", {"status": "running"}, doc["version"])
    push.revisar(store, AHORA)  # ya no espera: sale de la lista de avisadas
    doc = store.get("tasks", "T-6")
    assert doc is not None
    store.update("tasks", "T-6", {"status": "blocked-question"}, doc["version"])
    assert push.revisar(store, AHORA) == ["Pregunta para ti: Tarea T-6"]


def test_sin_dispositivos_no_se_envia_nada_ni_se_acumula(
    push: Push, servicio: Servicio, store: Store
) -> None:
    push.revisar(store, AHORA)
    _tarea(store, "T-7", "¿Sí?")
    assert push.revisar(store, AHORA) == []
    push.suscribir(_navegador()[1], AHORA)
    assert push.revisar(store, AHORA) == []  # al suscribirse no recibe lo de antes
    assert servicio.recibido == []


def test_el_bucle_avisa_en_menos_de_30_s(push: Push, servicio: Servicio, store: Store) -> None:
    """Con el bucle real, la pregunta nueva llega dentro del intervalo."""
    push.suscribir(_navegador()[1], AHORA)
    assert webpush.INTERVALO_S <= 15

    async def prueba() -> None:
        tarea = asyncio.create_task(webpush.bucle(push, store, cada=0.05))
        await asyncio.sleep(0.2)  # línea base
        _concepto(store, "s9", "tool-9")
        for _ in range(100):
            if servicio.recibido:
                break
            await asyncio.sleep(0.05)
        tarea.cancel()

    asyncio.run(prueba())
    assert len(servicio.recibido) == 1


# --- la API ---------------------------------------------------------------------------------------


class Api:
    def __init__(self, tmp_path: Path, servicio: Servicio) -> None:
        self.store = Store(tmp_path / "t.db")
        crear_usuario(tmp_path / "auth.json", "usuario", PASS)
        cfg = Config.model_validate(
            {
                "hosts": ["testserver"],
                "data_dir": str(tmp_path / "datos"),
                "auth_path": str(tmp_path / "auth.json"),
                "push_path": str(tmp_path / "cfg" / "webpush.json"),
                "proyectos": {"proy-a": {"repo": str(tmp_path / "repo"), "name": "N"}},
            }
        )
        static = tmp_path / "web"
        static.mkdir()
        (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
        (static / "sw.js").write_text("self.addEventListener('push', () => {});")
        self.push = Push(tmp_path / "cfg" / "webpush.json", sub="https://x.test", enviar=servicio)
        app = crear_app(
            self.store,
            None,  # type: ignore[arg-type]
            Auth(tmp_path / "auth.json"),
            cfg,
            static_dir=static,
            push=self.push,
        )
        self.c = TestClient(app, base_url="https://testserver")

    def login(self) -> dict[str, str]:
        r = self.c.post("/login", json={"usuario": "usuario", "password": PASS})
        return {"x-csrf": str(r.json()["csrf"])}


@pytest.fixture
def api(tmp_path: Path, servicio: Servicio) -> Api:
    return Api(tmp_path, servicio)


def test_la_api_pide_sesion_y_csrf(api: Api) -> None:
    assert api.c.get("/api/push/clave").status_code == 401
    assert api.c.post("/api/push/suscribir", json={}).status_code == 401
    csrf = api.login()
    assert api.c.post("/api/push/suscribir", json={}).status_code == 403
    assert api.c.get("/api/push/clave").json()["clave"] == api.push.clave_publica()
    assert csrf


def test_suscribir_probar_y_baja_por_la_api(api: Api, servicio: Servicio) -> None:
    ua, sub = _navegador()
    h = api.login()
    r = api.c.post("/api/push/suscribir", json=sub, headers=h)
    assert r.status_code == 200 and r.json()["dispositivos"] == 1
    assert api.c.post("/api/push/probar", headers=h).json()["enviados"] == 1
    carga = json.loads(_descifrar(servicio.recibido[0][1], ua, sub["keys"]["auth"]))
    assert carga["title"] == "Avisos activados"
    r = api.c.post("/api/push/baja", json={"endpoint": APPLE}, headers=h)
    assert r.json() == {"ok": True, "quitada": True}


def test_la_api_rechaza_un_endpoint_ajeno(api: Api) -> None:
    _, sub = _navegador()
    sub["endpoint"] = "https://169.254.169.254/latest"
    r = api.c.post("/api/push/suscribir", json=sub, headers=api.login())
    assert r.status_code == 400


def test_el_service_worker_se_sirve_en_la_raiz_con_alcance_total(api: Api) -> None:
    r = api.c.get("/sw.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.headers["service-worker-allowed"] == "/"
    assert r.headers["cache-control"] == "no-cache"
    assert "push" in r.text


def test_el_service_worker_real_esta_en_la_web_y_maneja_push_y_clic() -> None:
    sw = (Path(__file__).parents[1] / "src/bandeja/web/sw.js").read_text("utf-8")
    assert 'addEventListener("push"' in sw and "notificationclick" in sw
    assert "showNotification" in sw


def test_la_clave_privada_nunca_sale_por_la_api(api: Api) -> None:
    api.login()
    cuerpo = api.c.get("/api/push/clave").text
    privada = json.loads(api.push.ruta.read_text("utf-8"))["vapid"]["privada"]
    assert privada not in cuerpo
    assert base64.urlsafe_b64decode(privada + "==") != b""


# --- avisos de una vez de las extensiones (`Push.extras`) --------------------------------------


def _con_extras(tmp_path: Path, servicio: Servicio, dar: Any) -> Push:
    return Push(
        tmp_path / "secretos" / "webpush.json", sub="https://x.test", enviar=servicio, extras=dar
    )


def test_un_aviso_de_extension_se_manda_una_sola_vez_por_clave(
    tmp_path: Path, servicio: Servicio, store: Store
) -> None:
    ua, sub = _navegador()
    avisos = [("resumen:2026-12-01", {"title": "Resumen", "body": "3 cosas", "vista": "resumen"})]
    push = _con_extras(tmp_path, servicio, lambda _s, _a: avisos)
    push.suscribir(sub, AHORA)
    assert push.revisar(store, AHORA) == ["Resumen"]
    assert push.revisar(store, AHORA) == []  # la misma clave no se repite
    assert len(servicio.recibido) == 1
    carga = json.loads(_descifrar(servicio.recibido[0][1], ua, sub["keys"]["auth"]))
    assert carga["vista"] == "resumen" and carga["body"] == "3 cosas"
    avisos[0] = ("resumen:2026-12-02", avisos[0][1])  # otro día, otra clave: otro aviso
    assert push.revisar(store, AHORA) == ["Resumen"]
    assert len(servicio.recibido) == 2


def test_un_aviso_de_extension_sin_moviles_no_se_anota(
    tmp_path: Path, servicio: Servicio, store: Store
) -> None:
    push = _con_extras(tmp_path, servicio, lambda _s, _a: [("k", {"title": "T"})])
    assert push.revisar(store, AHORA) == []  # ni móviles ni anotado
    push.suscribir(_navegador()[1], AHORA)
    assert push.revisar(store, AHORA) == ["T"]  # al suscribirse el mismo día, avisa


def test_un_aviso_de_extension_reintenta_si_el_servicio_falla_y_acaba_dandolo_por_hecho(
    tmp_path: Path, servicio: Servicio, store: Store
) -> None:
    push = _con_extras(tmp_path, servicio, lambda _s, _a: [("k", {"title": "T"})])
    push.suscribir(_navegador()[1], AHORA)
    servicio.codigo = 500
    for _ in range(webpush.INTENTOS_MAX):
        assert push.revisar(store, AHORA) == []
    assert len(servicio.recibido) == webpush.INTENTOS_MAX  # tercer intento: se da por hecho
    servicio.codigo = 201
    assert push.revisar(store, AHORA) == []
    assert len(servicio.recibido) == webpush.INTENTOS_MAX


def test_sin_extras_la_revision_no_hace_nada_de_mas(push: Push, store: Store) -> None:
    assert push.revisar_extras(store, AHORA) == []


# --- avisos por prioridad y cierre del aviso -----------------------------------------


def _con_prioridades(niveles: dict[str, int]) -> None:
    """El editor del mazo, a lo mínimo: pone a cada pregunta el nivel de prioridad que diga `niveles`
    por id de tarea (las que no salen no llevan prioridad, como una carta que salió cruda)."""

    def editar(store: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
        lista = [
            {**i, "prioridad": {"nivel": niveles[i["id"]]}} if i["id"] in niveles else i
            for i in items["preguntas"]
        ]
        return {**items, "preguntas": lista}

    bandeja.registro_defecto(Registro([Extension(nombre="ed", editar_bandeja=editar)]))


def test_solo_lo_prioritario_avisa_al_momento_y_lo_que_no_tiene_prioridad_tambien(
    push: Push, servicio: Servicio, store: Store
) -> None:
    """Si una carta de nivel 2 o 3 avisara al momento, el móvil sonaría por cosas que pueden
    esperar al resumen; si la cruda (sin prioridad) callara, se perdería un aviso.
    """
    push.suscribir(_navegador()[1], AHORA)
    push.revisar(store, AHORA)
    _con_prioridades({"T-1": 1, "T-2": 2, "T-3": 3})
    for tid in ("T-1", "T-2", "T-3", "T-4"):  # T-4 salió cruda: sin prioridad
        _tarea(store, tid, f"¿{tid}?")
    # Solo T-1 y T-4, en un solo aviso agrupado (T-2 y T-3 esperan al resumen del día).
    assert push.revisar(store, AHORA) == [
        "Pregunta para ti: Tarea T-1",
        "Pregunta para ti: Tarea T-4",
    ]
    assert len(servicio.recibido) == 1
    assert set(avisos_pendientes(store, AHORA)) == {"t:T-1|¿T-1?", "t:T-4|¿T-4?"}


def test_el_aviso_dice_lo_mismo_que_la_carta_redactada(store: Store) -> None:
    """Con «Redactar mejor las cartas», el móvil no puede sonar con la pregunta cruda."""
    red = {"titulo": "Precio del plan", "pasos": [{"pregunta": "¿Cuánto cobramos?"}]}

    def editar(_s: Store, items: dict[str, Any], _a: datetime) -> dict[str, Any]:
        return {**items, "preguntas": [{**i, "redaccion": red} for i in items["preguntas"]]}

    bandeja.registro_defecto(Registro([Extension(nombre="ed", editar_bandeja=editar)]))
    _tarea(store, "T-1", "Fijar pricing.tier_basic")
    (aviso,) = avisos_pendientes(store, AHORA).values()
    assert aviso["title"] == "Pregunta para ti: Precio del plan"
    assert aviso["body"] == "¿Cuánto cobramos?"


def test_una_carta_que_sube_a_prioridad_1_avisa_entonces(
    push: Push, servicio: Servicio, store: Store
) -> None:
    """Si una carta que sube a nivel 1 no avisara al subir, lo que ya bloquea trabajo se quedaría
    sin sonar.
    """
    push.suscribir(_navegador()[1], AHORA)
    push.revisar(store, AHORA)
    _con_prioridades({"T-1": 2})
    _tarea(store, "T-1", "¿Publicamos?")
    assert push.revisar(store, AHORA) == [] and servicio.recibido == []
    _con_prioridades({"T-1": 1})  # el editor la sube (llevaba 7 días esperando)
    assert push.revisar(store, AHORA) == ["Pregunta para ti: Tarea T-1"]


def test_al_dejar_de_esperar_una_carta_avisada_se_manda_el_cierre_de_su_aviso(
    push: Push, servicio: Servicio, store: Store
) -> None:
    """Si al retirar una carta no se mandara el cierre de su aviso, el usuario tocaría una
    notificación
    de algo que ya no existe; y si se mandara más de una vez, gastaría pushes.
    """
    ua, sub = _navegador()
    push.suscribir(sub, AHORA)
    push.revisar(store, AHORA)
    _con_prioridades({"T-1": 1})
    _tarea(store, "T-1", "¿Publicamos?")
    assert push.revisar(store, AHORA) == ["Pregunta para ti: Tarea T-1"]
    clave = bandeja.items(store, None, AHORA)["preguntas"][0]["key"]
    assert push.revisar(store, AHORA) == [] and len(servicio.recibido) == 1  # sigue esperando

    bandeja.descartar(store, clave, ahora=AHORA)  # el editor la retira, el usuario la aparta...
    assert push.revisar(store, AHORA) == []  # el cierre no es un aviso nuevo
    assert len(servicio.recibido) == 2
    cierre = json.loads(_descifrar(servicio.recibido[1][1], ua, sub["keys"]["auth"]))
    assert cierre["cierra"] == [clave] and cierre["tag"] == "sb-cierre"
    push.revisar(store, AHORA)
    assert len(servicio.recibido) == 2  # el cierre se manda una sola vez


def test_el_cierre_no_sale_de_una_carta_de_la_que_no_se_avisó(
    push: Push, servicio: Servicio, store: Store
) -> None:
    """Si se mandara un cierre de una carta que nunca avisó, el móvil recibiría un push vacío sin
    motivo.
    """
    push.suscribir(_navegador()[1], AHORA)
    push.revisar(store, AHORA)
    _con_prioridades({"T-1": 3})
    _tarea(store, "T-1", "¿Publicamos?")
    push.revisar(store, AHORA)
    clave = bandeja.items(store, None, AHORA)["preguntas"][0]["key"]
    bandeja.descartar(store, clave, ahora=AHORA)
    push.revisar(store, AHORA)
    assert servicio.recibido == []


def test_un_cierre_que_falla_se_reintenta(push: Push, servicio: Servicio, store: Store) -> None:
    """Si un fallo del servicio perdiera el cierre, el aviso se quedaría en la pantalla; y si se
    reintentara sin tope, se golpearía al servicio sin parar.
    """
    push.suscribir(_navegador()[1], AHORA)
    push.revisar(store, AHORA)
    _con_prioridades({"T-1": 1})
    _tarea(store, "T-1", "¿Publicamos?")
    push.revisar(store, AHORA)
    bandeja.descartar(store, bandeja.items(store, None, AHORA)["preguntas"][0]["key"], ahora=AHORA)
    servicio.codigo = 500
    push.revisar(store, AHORA)
    servicio.codigo = 201
    push.revisar(store, AHORA)
    assert len(servicio.recibido) == 3  # aviso, cierre fallido, cierre bueno


def test_un_cierre_que_siempre_falla_se_da_por_hecho_tras_INTENTOS_MAX(
    push: Push, servicio: Servicio, store: Store
) -> None:
    """Si el cierre se reintentara sin tope, un servicio caído recibiría un push cada sondeo para
    siempre."""
    push.suscribir(_navegador()[1], AHORA)
    push.revisar(store, AHORA)
    _con_prioridades({"T-1": 1})
    _tarea(store, "T-1", "¿Publicamos?")
    push.revisar(store, AHORA)
    bandeja.descartar(store, bandeja.items(store, None, AHORA)["preguntas"][0]["key"], ahora=AHORA)
    servicio.codigo = 500
    for _ in range(webpush.INTENTOS_MAX + 2):
        push.revisar(store, AHORA)
    assert len(servicio.recibido) == 1 + webpush.INTENTOS_MAX  # el aviso y los intentos del cierre


def test_al_contestar_una_de_un_aviso_agrupado_el_cierre_no_quita_la_que_sigue_esperando(
    push: Push, servicio: Servicio, store: Store
) -> None:
    """Si el aviso agrupado solo llevara las claves de la última tanda (no las de la racha
    anterior), al retirar B el cierre quitaría el agrupado y A (prioridad 1, aún esperando) se
    quedaría sin aviso."""
    ua, sub = _navegador()
    push.suscribir(sub, AHORA)
    push.revisar(store, AHORA)
    _con_prioridades({"T-1": 1, "T-2": 1})
    _tarea(store, "T-1", "¿A?")
    push.revisar(store, AHORA)
    _tarea(store, "T-2", "¿B?")
    push.revisar(store, AHORA + timedelta(seconds=30))  # seguido: el agrupado cubre A y B
    claves = {i["id"]: i["key"] for i in bandeja.items(store, None, AHORA)["preguntas"]}
    agrupado = json.loads(_descifrar(servicio.recibido[-1][1], ua, sub["keys"]["auth"]))
    assert set(agrupado["claves"]) == {claves["T-1"], claves["T-2"]}
    bandeja.descartar(store, claves["T-2"], ahora=AHORA)
    push.revisar(store, AHORA + timedelta(seconds=40))
    cierre = json.loads(_descifrar(servicio.recibido[-1][1], ua, sub["keys"]["auth"]))
    assert cierre["cierra"] == [claves["T-2"]]  # A no se cierra: el agrupado la cubría
    # y el agrupado sigue vivo mientras A espere: el service worker solo lo cierra si se van todas.
    assert claves["T-1"] in agrupado["claves"]


def test_el_service_worker_cierra_los_avisos_de_las_cartas_retiradas() -> None:
    """Si `sw.js` perdiera el manejo de `cierra` (no hay otro test del service worker), los avisos
    de cartas retiradas se quedarían en la pantalla del móvil."""
    sw = (Path(__file__).parents[1] / "src/bandeja/web/sw.js").read_text("utf-8")
    assert "d.cierra" in sw and "getNotifications" in sw and ".close()" in sw
    assert "claves" in sw  # un aviso agrupado se cierra solo si todas sus cartas se fueron


def test_un_aviso_agrupado_se_cierra_aunque_sus_cartas_se_contesten_en_sondeos_distintos(
    push: Push, servicio: Servicio, store: Store
) -> None:
    """Si el cierre de la última carta no repitiera las ya cerradas, el service worker (que exige
    todas las claves del agrupado en un mismo cierre) dejaría el aviso en la pantalla para siempre.
    """
    ua, sub = _navegador()
    push.suscribir(sub, AHORA)
    push.revisar(store, AHORA)
    _con_prioridades({"T-1": 1, "T-2": 1})
    _tarea(store, "T-1", "¿A?")
    push.revisar(store, AHORA)
    _tarea(store, "T-2", "¿B?")
    push.revisar(store, AHORA + timedelta(seconds=30))
    claves = {i["id"]: i["key"] for i in bandeja.items(store, None, AHORA)["preguntas"]}
    agrupado = json.loads(_descifrar(servicio.recibido[-1][1], ua, sub["keys"]["auth"]))
    bandeja.descartar(store, claves["T-2"], ahora=AHORA)
    push.revisar(store, AHORA + timedelta(seconds=40))  # sondeo 1: se va B
    bandeja.descartar(store, claves["T-1"], ahora=AHORA)
    push.revisar(store, AHORA + timedelta(seconds=50))  # sondeo 2: se va A
    cierre = json.loads(_descifrar(servicio.recibido[-1][1], ua, sub["keys"]["auth"]))
    assert cierre["tag"] == "sb-cierre"
    assert set(agrupado["claves"]) <= set(cierre["cierra"])


def test_una_pregunta_vista_en_el_feed_cierra_su_aviso_y_no_suena_otra_vez(
    push: Push, servicio: Servicio, store: Store
) -> None:
    ua, sub = _navegador()
    push.suscribir(sub, AHORA)
    push.revisar(store, AHORA)
    _tarea(store, "T-1", "¿A?")
    push.revisar(store, AHORA)
    (clave,) = [i["key"] for i in bandeja.items(store, None, AHORA)["preguntas"]]
    feed_visto.apuntar(store, [clave], [clave])
    push.revisar(store, AHORA + timedelta(seconds=10))
    cierre = json.loads(_descifrar(servicio.recibido[-1][1], ua, sub["keys"]["auth"]))
    assert cierre["cierra"] == [clave]
    # La siguiente, dentro de la misma racha, sale sola: la vista ya no suma.
    _tarea(store, "T-2", "¿B?")
    assert push.revisar(store, AHORA + timedelta(seconds=20)) == ["Pregunta para ti: Tarea T-2"]
    aviso = json.loads(_descifrar(servicio.recibido[-1][1], ua, sub["keys"]["auth"]))
    assert "cosas nuevas" not in aviso["title"]
    antes = len(servicio.recibido)
    push.revisar(store, AHORA + timedelta(minutes=5))
    assert len(servicio.recibido) == antes


def test_la_web_apunta_lo_visto_y_solo_lo_que_hay_en_el_feed(api: Api) -> None:
    cab = api.login()
    api.push._feed_mirado = AHORA
    r = api.c.post("/api/feed/visto", json={"claves": ["no-existe"]}, headers=cab)
    assert (r.status_code, r.json()) == (200, {"visto": []})
    assert api.push._feed_mirado is None  # el próximo sondeo cierra ya los avisos
    assert api.c.get("/api/bandeja").json()["feed_visto"] == []
    malas = api.c.post("/api/feed/visto", json={"claves": "x"}, headers=cab)
    assert malas.status_code == 400
