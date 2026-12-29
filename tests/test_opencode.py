"""OpenCode como motor de los runs: catálogo, errores, agotados, cadenas, adaptador."""

from __future__ import annotations

import fnmatch
import io
import json
import re
import stat
import subprocess
import sys
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import git_proyectos, modelos, opencode, opencode_adapter, permisos
from bandeja.config import Config, GitPermisos
from bandeja.runner import Runner
from bandeja.store import Store, VersionConflict

AHORA = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _modelo(ident: str, tipo: str = "chat", tools: bool = True, **extra: Any) -> dict[str, Any]:
    return {
        "id": ident,
        "name": ident.upper(),
        "type": tipo,
        "capabilities": {"tools": {"supported": tools}},
        "cost": {"text": {"input": {"price": 1.0}, "output": {"price": 2.0}}},
        "limit": {"context": 100000},
        **extra,
    }


# --- catálogo ------------------------------------------------------------------------------------


def test_partir_y_es_opencode() -> None:
    assert opencode.partir("opencode-go/kimi-k3") == ("opencode-go", "kimi-k3")
    assert opencode.partir("opencode/gpt-5.5") == ("opencode", "gpt-5.5")
    for malo in ("sonnet", "openai/gpt-5", "opencode-go/", "opencode/a b", "opencode/../x"):
        assert not opencode.es_opencode(malo)
        with pytest.raises(ValueError):
            opencode.partir(malo)


def test_catalogo_filtra_lo_que_no_sirve_para_programar_y_cachea() -> None:
    llamadas: list[str] = []

    def fetch(url: str, clave: str | None) -> Any:
        llamadas.append(url)
        return {
            "data": [
                _modelo("kimi-k3", go={"monthly_usage": {"go": 15}}),
                _modelo("embed", tipo="embedding"),
                _modelo("sin-tools", tools=False),
                _modelo(
                    "big-pickle", cost={"text": {"input": {"price": 0}, "output": {"price": 0}}}
                ),
            ]
        }

    reloj = [1000.0]
    cat = opencode.Catalogo(fetch, lambda: reloj[0])
    lista = cat.modelos("opencode-go")
    assert [m["ref"] for m in lista] == ["opencode-go/kimi-k3", "opencode-go/big-pickle"]
    assert lista[0]["limiteGoUsd"] == 15 and not lista[0]["gratis"]
    assert lista[1]["gratis"]
    cat.modelos("opencode-go")
    assert len(llamadas) == 1  # caché
    reloj[0] += opencode.CATALOGO_TTL_S + 1
    cat.modelos("opencode-go")
    assert len(llamadas) == 2


def test_catalogo_sin_red_usa_lo_ultimo_o_falla() -> None:
    fallos = {"n": 0}

    def fetch(url: str, clave: str | None) -> Any:
        if fallos["n"]:
            raise urllib.error.URLError("sin red")
        return {"data": [_modelo("a")]}

    reloj = [0.0]
    cat = opencode.Catalogo(fetch, lambda: reloj[0])
    assert len(cat.modelos("opencode")) == 1
    fallos["n"], reloj[0] = 1, 99999.0
    assert len(cat.modelos("opencode")) == 1  # lo último que vio
    with pytest.raises(OSError):
        opencode.Catalogo(fetch).modelos("opencode-go") if fallos["n"] else None
    with pytest.raises(KeyError):
        cat.modelos("otro")


def test_probar_go_usa_el_endpoint_de_uso() -> None:
    def fetch(url: str, clave: str | None) -> Any:
        assert url.endswith("/go/v1/usage") and clave == "k"
        return {"usage": {"monthly": {"status": "ok", "percent": 50}}}

    assert "50 %" in opencode.probar("opencode-go", "k", fetch)


def _http(url: str, codigo: int, cuerpo: dict[str, Any] | None) -> urllib.error.HTTPError:
    import io

    datos = json.dumps(cuerpo).encode() if cuerpo is not None else b"no es json"
    return urllib.error.HTTPError(url, codigo, "x", None, io.BytesIO(datos))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("codigo", "cuerpo", "debe"),
    [
        (
            401,
            {"error": {"type": "authentication_error", "message": "expired"}},
            ["caducado", "expired"],
        ),
        (
            403,
            {
                "type": "error",
                "error": {
                    "type": "EntitlementError",
                    "message": "OpenCode Go subscription required.",
                },
            },
            ["suscripción OpenCode Go", "EntitlementError", "subscription required"],
        ),
        (
            403,
            {"error": {"type": "forbidden", "message": "workspace suspended"}},
            ["rechaza la clave", "workspace suspended"],
        ),
        (403, None, ["rechaza la clave"]),
        (500, {"error": {"message": "boom"}}, ["respondió 500", "boom"]),
    ],
)
def test_uso_go_cuenta_lo_que_dice_opencode(codigo: int, cuerpo: Any, debe: list[str]) -> None:
    def fetch(url: str, clave: str | None) -> Any:
        raise _http(url, codigo, cuerpo)

    with pytest.raises(ValueError) as exc:
        opencode.uso_go("clave-secreta", fetch)
    for trozo in debe:
        assert trozo in str(exc.value)
    assert "clave-secreta" not in str(exc.value)


def test_el_motivo_nunca_lleva_la_clave_ni_tumba_con_cuerpos_raros() -> None:
    import io

    clave = "sk-secreta-12345"

    def con(fp: Any) -> Any:
        def fetch(url: str, k: str | None) -> Any:
            raise urllib.error.HTTPError(url, 403, "x", None, fp)

        return fetch

    # el cuerpo repite la clave: se tapa
    cuerpo = json.dumps({"error": {"type": "forbidden", "message": f"invalid key {clave}"}})
    with pytest.raises(ValueError) as exc:
        opencode.uso_go(clave, con(io.BytesIO(cuerpo.encode())))
    assert clave not in str(exc.value) and "invalid key …" in str(exc.value)
    # sin cuerpo, JSON de 100 000 niveles, HTML enorme y un cuerpo ya leído: mensaje base
    for fp in (None, io.BytesIO(b"[" * 100000), io.BytesIO(b"<html>" * 10**6), io.BytesIO(b"")):
        with pytest.raises(ValueError, match="rechaza la clave"):
            opencode.uso_go(clave, con(fp))
    # en Zen, un 403 de «entitlement» no habla de la suscripción de Go
    zen = json.dumps({"error": {"type": "EntitlementError", "message": "x"}}).encode()
    with pytest.raises(ValueError) as exc:
        opencode.probar("opencode", clave, con(io.BytesIO(zen)))
    assert "suscripción OpenCode Go" not in str(exc.value)


def _ficha(ident: str, entrada: float, salida: float = 1.0, chat: bool = True) -> dict[str, Any]:
    return _modelo(
        ident,
        cost={"text": {"input": {"price": entrada}, "output": {"price": salida}}},
        recommended_api="chat-completions" if chat else "messages",
        api={"chat-completions": {"base_url": f"https://x.test/{ident}"}},
    )


class Red:
    """Un OpenCode de mentira: lista pública de modelos y respuestas de chat a medida."""

    def __init__(self, modelos: list[dict[str, Any]], chat: dict[str, Any] | None = None) -> None:
        self.modelos, self.chat, self.llamadas = modelos, chat or {}, []  # type: ignore[var-annotated]

    def __call__(self, url: str, clave: str | None, cuerpo: dict[str, Any] | None = None) -> Any:
        self.llamadas.append((url, clave, cuerpo))
        if cuerpo is None:
            return {"data": self.modelos}
        resultado = self.chat.get(cuerpo["model"])
        if resultado is None:
            return {"ok": True}
        raise resultado()  # una fábrica: cada respuesta de error trae su propio cuerpo, sin leer


def test_probar_zen_pide_una_respuesta_al_modelo_de_pago_mas_barato() -> None:
    red = Red(
        [
            _ficha("gratis", 0, 0),
            _ficha("caro", 5),
            _ficha("barato", 0.1),
            _ficha("sin-chat", 0.01, chat=False),
        ]
    )
    detalle = opencode.probar("opencode", "k", red)
    assert "BARATO" in detalle and "clave válida" in detalle
    post = [c for c in red.llamadas if c[2] is not None]
    assert len(post) == 1 and post[0][0] == "https://x.test/barato/chat/completions"
    assert post[0][2]["max_tokens"] == 1 and post[0][1] == "k"


def test_probar_zen_distingue_clave_mala_sin_saldo_limite_y_modelos_apagados() -> None:
    def mal() -> urllib.error.HTTPError:
        return _http("u", 401, {"error": {"type": "authentication_error", "message": "expired"}})

    with pytest.raises(ValueError, match="caducado"):
        opencode.probar("opencode", "k", Red([_ficha("a", 1)], {"a": mal}))

    def sin_saldo() -> urllib.error.HTTPError:
        return _http("u", 402, {"error": {"message": "Insufficient balance"}})

    assert "sin saldo" in opencode.probar("opencode", "k", Red([_ficha("a", 1)], {"a": sin_saldo}))

    def limite() -> urllib.error.HTTPError:
        return _http("u", 429, {"error": {"message": "slow down"}})

    assert "límite" in opencode.probar("opencode", "k", Red([_ficha("a", 1)], {"a": limite}))

    def nuevo_apagado() -> urllib.error.HTTPError:
        cuerpo = {"error": {"type": "permission_error", "message": "Model access is disabled."}}
        return _http("u", 403, cuerpo)

    # el primero apagado, el segundo funciona: sigue con el siguiente
    red = Red([_ficha("a", 1), _ficha("b", 2)], {"a": nuevo_apagado})
    assert "B" in opencode.probar("opencode", "k", red).upper()
    # todos apagados: clave válida y aviso, no error
    todos = Red([_ficha("a", 1), _ficha("b", 2)], {"a": nuevo_apagado, "b": nuevo_apagado})
    assert "desactivados en tu workspace" in opencode.probar("opencode", "k", todos)


def test_probar_go_si_el_contador_cae_por_su_lado_valida_con_una_respuesta_minima() -> None:
    def con_uso_caido(destino: Red, codigo: int) -> Any:
        def fetch(url: str, clave: str | None, cuerpo: dict[str, Any] | None = None) -> Any:
            if url.endswith("/usage"):
                raise _http(url, codigo, {"error": {"message": "bad gateway"}})
            return destino(url, clave, cuerpo)

        return fetch

    detalle = opencode.probar("opencode-go", "k", con_uso_caido(Red([_ficha("a", 1)]), 502))
    assert "Conectado" in detalle and "contador de uso" in detalle and "502" in detalle

    # si además la respuesta mínima falla por la clave, es un error de verdad
    def mal() -> urllib.error.HTTPError:
        return _http("u", 401, {"error": {"message": "expired"}})

    with pytest.raises(ValueError, match="caducado"):
        opencode.probar("opencode-go", "k", con_uso_caido(Red([_ficha("a", 1)], {"a": mal}), 502))
    # un 403 del contador NO se esquiva: la clave no tiene Go
    with pytest.raises(ValueError, match=r"rechaza|suscripción"):
        opencode.probar("opencode-go", "k", con_uso_caido(Red([_ficha("a", 1)]), 403))


def test_las_peticiones_no_llevan_la_firma_de_python_que_cloudflare_bloquea(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Con el `User-Agent` de urllib, OpenCode contesta 403 «error 1010» a todo (bug real)."""
    vistas: list[Any] = []

    class Resp:
        def __enter__(self) -> Resp:
            return self

        def __exit__(self, *a: Any) -> None:
            return None

        def read(self) -> bytes:
            return b"{}"

    def abrir(req: Any, timeout: float = 0) -> Resp:
        vistas.append(req)
        return Resp()

    monkeypatch.setattr(opencode.urllib.request, "urlopen", abrir)
    opencode._fetch_http("https://opencode.ai/inference/go/v1/usage", "k")
    opencode._fetch_http(
        "https://opencode.ai/inference/go/openai/v1/chat/completions", "k", {"a": 1}
    )
    for req in vistas:
        assert "Python-urllib" not in req.get_header("User-agent")
        assert req.get_header("User-agent").startswith("bandeja/")
    assert vistas[0].get_method() == "GET" and vistas[1].get_method() == "POST"
    assert vistas[1].get_header("X-opencode-session") and not vistas[0].has_header(
        "X-opencode-session"
    )


# --- agotados y errores -------------------------------------------------------------------------


def test_agotados_caducan_y_se_liberan(tmp_path: Path) -> None:
    ag = opencode.Agotados(tmp_path / "x" / "agotados.json")
    ag.marcar(["opencode-go/a", "opencode-go/b"], AHORA + timedelta(hours=1), "limite: tope")
    assert set(ag.activos(AHORA)) == {"opencode-go/a", "opencode-go/b"}
    assert ag.activos(AHORA + timedelta(hours=2)) == {}
    ag.liberar("opencode-go/a")
    assert set(ag.activos(AHORA)) == {"opencode-go/b"}
    (tmp_path / "x" / "agotados.json").write_text("{roto")
    assert ag.activos(AHORA) == {}


def test_disponibles_respeta_orden_agotados_y_claves() -> None:
    cadena = ["opencode-go/a", "opencode/b", "opencode/big-pickle", "opencode-go/c"]
    assert opencode.disponibles(cadena, {"opencode-go/a": {}}) == cadena[1:]
    # Sin clave de Zen solo cuentan Go y los gratis.
    assert opencode.disponibles(cadena, {}, con_clave=["opencode-go"]) == [
        "opencode-go/a",
        "opencode/big-pickle",
        "opencode-go/c",
    ]


def _err(estado: int | None, mensaje: str = "", cuerpo: str = "") -> dict[str, Any]:
    return {
        "name": "APIError",
        "data": {"statusCode": estado, "message": mensaje, "responseBody": cuerpo},
    }


@pytest.mark.parametrize(
    ("error", "tipo"),
    [
        (_err(429, "Too Many Requests"), "limite"),
        (_err(500, "monthly usage limit reached"), "limite"),
        (_err(402, "pay"), "saldo"),
        (_err(400, "Insufficient credit balance"), "saldo"),
        (_err(401, "This API key has expired"), "clave"),
        # 403: sin suscripción = clave (todo el proveedor); modelo apagado o región = ese modelo
        (_err(403, "OpenCode Go subscription required."), "clave"),
        (_err(403, "forbidden", '{"error":{"type":"EntitlementError"}}'), "clave"),
        (_err(403, "Model access is disabled."), "modelo"),
        (_err(403, "forbidden"), "modelo"),
        (_err(500, "boom"), "otro"),
        # palabras sueltas que NO son un límite ni un saldo
        (_err(500, "No output generated"), "otro"),
        (_err(500, "Failed to generate a response"), "otro"),
        (_err(400, "maximum context length exceeded"), "otro"),
        (_err(502, "upstream load balancer error"), "otro"),
        (_err(500, "You have reached your usage limit"), "limite"),
        (_err(500, "Rate limited, retry later"), "limite"),
        (_err(500, "Insufficient credits"), "saldo"),
        ({"name": "UnknownError", "data": {"message": "Unexpected"}}, "otro"),
        ({}, "otro"),
    ],
)
def test_clasificar(error: dict[str, Any], tipo: str) -> None:
    assert opencode.clasificar(error).tipo == tipo


def test_a_apartar_comparte_la_bolsa_de_go_pero_no_la_de_zen() -> None:
    cadena = ["opencode-go/a", "opencode-go/b", "opencode/c", "opencode/d", "opencode/x-free"]
    lim = opencode.Fallo("limite", "", 429)
    assert opencode.a_apartar(lim, "opencode-go/a", cadena) == ["opencode-go/a", "opencode-go/b"]
    assert opencode.a_apartar(lim, "opencode/c", cadena) == ["opencode/c"]  # límite por modelo
    saldo = opencode.Fallo("saldo", "", 402)
    assert opencode.a_apartar(saldo, "opencode/c", cadena) == ["opencode/c", "opencode/d"]
    assert opencode.a_apartar(saldo, "opencode-go/a", cadena) == ["opencode-go/a"]  # Go no es saldo
    assert opencode.a_apartar(lim, "opencode/x-free", cadena) == ["opencode/x-free"]
    clave = opencode.Fallo("clave", "", 401)  # la clave es del proveedor: todos sus modelos
    assert opencode.a_apartar(clave, "opencode-go/b", cadena) == ["opencode-go/a", "opencode-go/b"]
    modelo = opencode.Fallo("modelo", "", 403)  # un modelo no permitido: solo ese
    assert opencode.a_apartar(modelo, "opencode-go/b", cadena) == ["opencode-go/b"]


def test_hasta_del_limite_toma_la_ventana_agotada_mas_lejana() -> None:
    uso = {
        "rolling": {"status": "rate-limited", "resetsAt": "2026-12-01T15:00:00.000Z"},
        "weekly": {"status": "rate-limited", "resetsAt": "2026-12-07T00:00:00.000Z"},
        "monthly": {"status": "ok", "resetsAt": "2027-01-01T00:00:00.000Z"},
    }
    assert opencode.hasta_del_limite(uso, AHORA) == datetime(2026, 12, 7, tzinfo=UTC)
    assert opencode.hasta_del_limite(None, AHORA) == AHORA + timedelta(hours=1)


def test_auth_json_solo_con_claves_de_opencode() -> None:
    datos = json.loads(opencode.auth_json({"opencode-go": "k1", "opencode": "", "otro": "x"}))
    assert datos == {"opencode-go": {"type": "api", "key": "k1"}}


# --- cadenas en la configuración ----------------------------------------------------------------


def test_guardar_cadenas_valida_ordena_y_conserva_lo_demas(store: Store) -> None:
    modelos.guardar(store, {"codigo": "opus"}, if_version=0)
    v = modelos.leer(store)["version"]
    modelos.guardar_cadenas(
        store, {"codigo": ["opencode-go/a", "opencode/b", "opencode-go/a"]}, if_version=v
    )
    cfg = modelos.leer(store)
    assert cfg["cadenasGuardadas"] == {"codigo": ["opencode-go/a", "opencode/b"]}
    assert cfg["cadenas"]["codigo"] == ["opencode-go/a", "opencode/b"]
    assert cfg["porDefecto"]["codigo"] == "opus"
    assert modelos.cadena_de_tipo(store, "codigo") == ["opencode-go/a", "opencode/b"]
    assert modelos.cadena_de_tipo(store, "resumen") == []
    # guardar() y guardar_proyecto() no pierden las cadenas
    modelos.guardar(store, {"resumen": "sonnet"}, if_version=cfg["version"])
    modelos.guardar_proyecto(
        store, "p", {"codigo": "haiku"}, if_version=modelos.leer(store)["version"]
    )
    assert modelos.leer(store)["cadenasGuardadas"] == {"codigo": ["opencode-go/a", "opencode/b"]}
    # una lista vacía la quita del uso, pero queda guardada: «a Claude» a propósito
    modelos.guardar_cadenas(store, {"codigo": []}, if_version=modelos.leer(store)["version"])
    assert "codigo" not in modelos.leer(store)["cadenas"]
    assert modelos.leer(store)["cadenasGuardadas"] == {"codigo": []}


@pytest.mark.parametrize(
    "cadenas",
    [
        {},
        {"nada": ["opencode/a"]},
        {"codigo": ["sonnet"]},
        {"codigo": "opencode/a"},
        {"codigo": ["opencode/a"] * 1 + [f"opencode/m{i}" for i in range(9)]},
    ],
)
def test_guardar_cadenas_rechaza_lo_invalido(store: Store, cadenas: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        modelos.guardar_cadenas(store, cadenas, if_version=0)


def test_guardar_cadenas_con_version_vieja(store: Store) -> None:
    modelos.guardar_cadenas(store, {"codigo": ["opencode/a"]}, if_version=0)
    with pytest.raises(VersionConflict):
        modelos.guardar_cadenas(store, {"codigo": ["opencode/b"]}, if_version=0)


def test_cadenas_corruptas_en_el_store_se_ignoran(store: Store) -> None:
    store.set(
        "config",
        "modelos",
        {"cadenas": {"codigo": ["sonnet", "opencode/a"], "x": ["opencode/b"], "resumen": "mal"}},
        None,
    )
    assert modelos.leer(store)["cadenasGuardadas"] == {"codigo": ["opencode/a"]}


# --- la propuesta, lo guardado y el historial (rastro de lo configurado) --------------------------


def test_sin_tocar_nada_corre_con_claude_y_opencode_es_opt_in(store: Store) -> None:
    """OpenCode no trae las skills ni las herramientas de la bandeja: de serie no corre ningún tipo."""
    assert modelos.PROPUESTA_CADENAS == {}
    cfg = modelos.leer(store)
    assert cfg["cadenas"] == {} and cfg["cadenasPropias"] == []
    for tipo in modelos.TIPOS:
        assert modelos.cadena_de_tipo(store, tipo) == []
    # solo lo que el usuario guarda en Ajustes activa OpenCode
    modelos.guardar_cadenas(store, {"codigo_ligero": ["opencode/big-pickle"]}, if_version=0)
    assert modelos.cadena_de_tipo(store, "codigo_ligero") == ["opencode/big-pickle"]
    assert modelos.cadena_de_tipo(store, "codigo") == []


def test_tocar_otra_cosa_no_fija_la_propuesta_y_vaciarla_gana(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(
        modelos.PROPUESTA_CADENAS,
        "codigo_ligero",
        ["opencode-go/deepseek-v4.1-flash", "opencode-go/claude-haiku-5-5"],
    )  # el mecanismo de «propuesta» se prueba con una de mentira: la real está apagada
    modelos.guardar(store, {"codigo": "opus"}, if_version=0)
    assert modelos.leer(store)["cadenasGuardadas"] == {}  # la propuesta no se escribió
    v = modelos.leer(store)["version"]
    modelos.guardar_cadenas(store, {"codigo_ligero": []}, if_version=v)
    cfg = modelos.leer(store)
    assert cfg["cadenasPropias"] == ["codigo_ligero"] and "codigo_ligero" not in cfg["cadenas"]
    assert modelos.cadena_de_tipo(store, "codigo_ligero") == []  # a Claude, a propósito
    modelos.guardar_cadenas(
        store, {"codigo_ligero": ["opencode/big-pickle"]}, if_version=cfg["version"]
    )
    assert modelos.cadena_de_tipo(store, "codigo_ligero") == ["opencode/big-pickle"]


def test_el_historial_cuenta_quien_cuando_y_que(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(
        modelos.PROPUESTA_CADENAS,
        "codigo_ligero",
        ["opencode-go/deepseek-v4.1-flash", "opencode-go/claude-haiku-5-5"],
    )  # el mecanismo de «propuesta» se prueba con una de mentira: la real está apagada
    assert modelos.leer(store)["historial"] == []
    modelos.guardar(store, {"codigo": "opus"}, if_version=0, by="yo")
    modelos.guardar_cadenas(
        store,
        {"codigo_ligero": ["opencode-go/glm-5.3", "opencode/big-pickle"]},
        if_version=modelos.leer(store)["version"],
        by="yo",
    )
    modelos.guardar_proyecto(
        store, "p", {"codigo": "haiku"}, if_version=modelos.leer(store)["version"], by="yo"
    )
    h = modelos.leer(store)["historial"]
    assert [e["by"] for e in h] == ["yo", "yo", "yo"]  # lo más nuevo, delante
    assert h[0]["summary"] == "Proyecto p · Código: Haiku"
    assert h[1]["summary"] == (
        "Código ligero: antes deepseek-v4.1-flash (Go) → claude-haiku-5-5 (Go), "
        "ahora glm-5.3 (Go) → big-pickle (Zen)"
    )
    assert h[2]["summary"] == "Código: Sonnet → Opus"
    assert h[0]["at"].endswith("Z") and len(h[0]["at"]) == 20


def test_el_historial_tiene_tope(store: Store) -> None:
    for i in range(modelos.HISTORIAL_MAX + 5):
        v = modelos.leer(store)["version"]
        modelos.guardar(store, {"codigo": "opus" if i % 2 == 0 else "sonnet"}, if_version=v)
    assert len(modelos.leer(store)["historial"]) == modelos.HISTORIAL_MAX


# --- traducción de eventos ----------------------------------------------------------------------


def test_traducir_texto_y_herramienta_al_formato_de_claude() -> None:
    texto = opencode_adapter.traducir(
        {"type": "text", "part": {"type": "text", "text": "hola", "messageID": "m1"}}, "opencode/x"
    )
    assert texto[0]["event"]["delta"] == {"type": "text_delta", "text": "hola"}
    assert texto[1]["message"]["content"] == [{"type": "text", "text": "hola"}]
    herr = opencode_adapter.traducir(
        {
            "type": "tool_use",
            "part": {
                "type": "tool",
                "tool": "write",
                "callID": "c1",
                "state": {
                    "status": "completed",
                    "input": {"filePath": "/a/b", "content": "x"},
                    "output": "ok",
                },
            },
        },
        "opencode/x",
    )
    bloque = herr[0]["message"]["content"][0]
    assert bloque == {
        "type": "tool_use",
        "id": "c1",
        "name": "Write",
        "input": {"file_path": "/a/b", "content": "x"},
    }
    assert herr[1]["message"]["content"][0]["tool_use_id"] == "c1"
    assert opencode_adapter.traducir({"type": "step_start"}, "opencode/x") == []


# --- el adaptador con un `opencode` de mentira --------------------------------------------------

CLAVES = {"opencode": "k", "opencode-go": "k"}
FALSO = """#!{python}
import json, sys
a = sys.argv
m = a[a.index("-m") + 1]
sesion = a[a.index("--session") + 1] if "--session" in a else "ses_1"
def out(o): print(json.dumps(o), flush=True)
if m in {fallan}:
    err = {{"name": "APIError", "data": {{"statusCode": {codigo}, "message": "limit"}}}}
    out({{"type": "error", "sessionID": sesion, "error": err}})
else:
    parte = {{"type": "text", "text": "hecho con " + m}}
    out({{"type": "text", "sessionID": sesion, "part": parte}})
    tokens = {{"input": 10, "output": 5, "cache": {{"read": 1, "write": 0}}}}
    out({{"type": "step_finish", "sessionID": sesion, "part": {{"tokens": tokens, "cost": 0.5}}}})
"""


def _falso(tmp_path: Path, fallan: set[str], codigo: int = 429) -> str:
    f = tmp_path / "opencode"
    f.write_text(FALSO.format(python=sys.executable, fallan=repr(fallan), codigo=codigo))
    f.chmod(f.stat().st_mode | stat.S_IXUSR)
    return str(f)


def _correr(
    tmp_path: Path, cadena: list[str], bin_: str, claves: dict[str, str] | None = None
) -> dict[str, Any]:
    return opencode_adapter.correr(
        "haz algo", session_id="s1", cadena=cadena, estado=tmp_path / "est", cwd=str(tmp_path),
        claves=claves if claves is not None else CLAVES, binario=bin_,
    )  # fmt: skip


def test_adaptador_pasa_al_siguiente_modelo_si_se_agota_y_lo_recuerda(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(opencode_adapter, "_uso_go", lambda clave: None)
    cadena = ["opencode-go/a", "opencode/b"]
    res = _correr(tmp_path, cadena, _falso(tmp_path, {"opencode-go/a"}))
    assert not res["is_error"] and res["result"] == "hecho con opencode/b"
    assert set(res["modelUsage"]) == {"opencode/b"}
    assert res["modelUsage"]["opencode/b"]["costUSD"] == 0.5
    assert "opencode-go/a" in opencode.Agotados(tmp_path / "est" / "agotados.json").activos()
    assert "sigo con opencode/b" in capsys.readouterr().out
    # el siguiente run ni lo intenta
    res2 = _correr(tmp_path, cadena, _falso(tmp_path, set()))
    assert res2["result"] == "hecho con opencode/b"


def test_adaptador_un_limite_de_go_aparta_todos_sus_modelos_de_pago(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(opencode_adapter, "_uso_go", lambda clave: None)
    cadena = ["opencode-go/a", "opencode-go/b", "opencode/big-pickle"]
    res = _correr(tmp_path, cadena, _falso(tmp_path, {"opencode-go/a", "opencode-go/b"}))
    assert res["result"] == "hecho con opencode/big-pickle"
    assert set(opencode.Agotados(tmp_path / "est" / "agotados.json").activos()) == {
        "opencode-go/a",
        "opencode-go/b",
    }


def test_adaptador_sin_modelos_libres_acaba_con_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(opencode_adapter, "_uso_go", lambda clave: None)
    res = _correr(tmp_path, ["opencode-go/a"], _falso(tmp_path, {"opencode-go/a"}))
    assert res["is_error"] and "Se acabaron" in res["result"]
    res = _correr(tmp_path, ["opencode-go/a"], _falso(tmp_path, set()))
    assert res["is_error"] and "agotados" in res["result"]


def test_adaptador_una_clave_mala_aparta_su_proveedor_y_sigue_con_otro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un 401 de Go no corta la tarea ni deja a las nuevas probándolo."""
    monkeypatch.setattr(opencode_adapter, "_uso_go", lambda clave: None)
    cadena = ["opencode-go/a", "opencode-go/b", "opencode/c"]
    res = _correr(tmp_path, cadena, _falso(tmp_path, {"opencode-go/a"}, 401))
    assert not res["is_error"] and res["result"] == "hecho con opencode/c"
    apartados = opencode.Agotados(tmp_path / "est" / "agotados.json").activos()
    assert set(apartados) == {"opencode-go/a", "opencode-go/b"}  # todo Go, no solo el que falló
    assert "clave" in apartados["opencode-go/a"]["motivo"]


def test_adaptador_si_todas_las_claves_fallan_acaba_pidiendo_renovarla(tmp_path: Path) -> None:
    res = _correr(
        tmp_path,
        ["opencode-go/a", "opencode/b"],
        _falso(tmp_path, {"opencode-go/a", "opencode/b"}, 401),
    )
    assert res["is_error"] and "Renuévala" in res["result"]


def test_adaptador_un_403_de_modelo_apagado_solo_aparta_ese_modelo(tmp_path: Path) -> None:
    cadena = ["opencode-go/deepseek", "opencode-go/haiku"]
    res = _correr(tmp_path, cadena, _falso(tmp_path, {"opencode-go/deepseek"}, 403))
    assert not res["is_error"] and res["result"] == "hecho con opencode-go/haiku"
    apartados = opencode.Agotados(tmp_path / "est" / "agotados.json").activos()
    assert set(apartados) == {"opencode-go/deepseek"}
    # y las tareas nuevas ya no lo prueban: salen con lo que queda
    assert opencode.disponibles(cadena, apartados) == ["opencode-go/haiku"]


def test_adaptador_sin_clave_salta_a_lo_gratis(tmp_path: Path) -> None:
    res = _correr(
        tmp_path, ["opencode-go/a", "opencode/big-pickle"], _falso(tmp_path, set()), claves={}
    )
    assert res["result"] == "hecho con opencode/big-pickle"


# --- el entorno del modelo y el prompt grande -----------------------------


def test_entorno_no_lleva_claves_en_variables_y_conserva_la_config_del_usuario(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_config = tmp_path / "home" / ".config"
    (real_config / "gh").mkdir(parents=True)
    (real_config / "gh" / "hosts.yml").write_text("github.com: {}")
    (real_config / "opencode").mkdir()
    (real_config / "bandeja" / "secretos").mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(real_config))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home" / ".local" / "share"))
    monkeypatch.setenv(opencode.ENV_CLAVES, str(tmp_path / "opencode.json"))
    monkeypatch.setenv("OPENCODE_AUTH_CONTENT", "{}")
    env = opencode_adapter.entorno({"opencode-go": "clave-secreta-9"}, tmp_path / "est")
    assert opencode.ENV_CLAVES not in env and "OPENCODE_AUTH_CONTENT" not in env
    assert "clave-secreta-9" not in " ".join(env.values())
    auth = tmp_path / "est" / "data" / "opencode" / "auth.json"
    assert json.loads(auth.read_text()) == {
        "opencode-go": {"type": "api", "key": "clave-secreta-9"}
    }
    assert stat.S_IMODE(auth.stat().st_mode) == 0o600
    # `gh` sigue viendo su sesión; lo de `opencode` del usuario no entra
    config = Path(env["XDG_CONFIG_HOME"])
    assert (config / "gh" / "hosts.yml").read_text() == "github.com: {}"
    assert not (config / "opencode").is_symlink()
    assert not (config / "bandeja").exists()  # las claves de la bandeja no se enlazan
    assert Path(env["XDG_DATA_HOME"]) == tmp_path / "est" / "data"


def test_prompt_enorme_va_en_un_fichero_privado(tmp_path: Path) -> None:
    corto = opencode_adapter.adjuntar_si_largo("hola", tmp_path)
    assert corto is None
    largo = "x" * (opencode_adapter.PROMPT_MAX + 1)
    fichero = opencode_adapter.adjuntar_si_largo(largo, tmp_path)
    assert fichero is not None and fichero.read_text().replace("⤶\n", "") == largo
    assert stat.S_IMODE(fichero.stat().st_mode) == 0o600
    argv = opencode_adapter.argv_opencode("oc", "opencode/x", "/d", None, largo, fichero)
    assert (
        argv[-1].startswith(opencode_adapter.LEER_FICHERO.format(ruta=fichero)) and "--file" in argv
    )
    assert largo not in argv


def test_adaptador_con_un_prompt_enorme_funciona(tmp_path: Path) -> None:
    gordo = "y" * (opencode_adapter.PROMPT_MAX + 10)
    res = opencode_adapter.correr(
        gordo, session_id="s9", cadena=["opencode/big-pickle"], estado=tmp_path / "est",
        cwd=str(tmp_path), claves={}, binario=_falso(tmp_path, set()),
    )  # fmt: skip
    assert not res["is_error"] and not list((tmp_path / "est" / "prompts").iterdir())


# Como OpenCode: del fichero adjunto entran 50 KB y `read` corta cada línea en 2.000 caracteres
# (UTF-16, como JavaScript); el resto solo se lee si su carpeta está abierta.
TRUNCA = """#!{python}
import json, os, pathlib, sys
ruta = pathlib.Path(sys.argv[sys.argv.index("--file") + 1])
reglas = json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])["permission"]["external_directory"]
abiertas = [r for r, v in reglas.items() if v == "allow"]
texto = ruta.read_bytes()
llega = texto if f"{{ruta.parent}}/*" in abiertas else texto[:50_000]
lineas = llega.decode("utf-8", "ignore").split("\\n")
lineas = [x.encode("utf-16-le")[:4000].decode("utf-16-le", "ignore") for x in lineas]
pedido = sys.argv[-1]
pathlib.Path({visto!r}).write_text(json.dumps([lineas, pedido, str(ruta.parent), abiertas]))
print(json.dumps({{"type": "text", "sessionID": "o1", "part": {{"text": "hecho"}}}}))
"""


@pytest.mark.parametrize(
    "gordo",
    [
        "y" * 60_010,  # una sola línea
        "".join(f"[marca {i:03}] " + "dato " * 20 for i in range(700)) + "\n\nfin ⤶",
        "😀" * 3_000 + "\ncorta\r\n" + "z" * 60_000 + "\n",
    ],
)
def test_un_mensaje_largo_llega_entero_y_solo_se_abre_su_carpeta(
    tmp_path: Path, gordo: str
) -> None:
    visto = tmp_path / "visto.json"
    binario = tmp_path / "opencode"
    binario.write_text(TRUNCA.format(python=sys.executable, visto=str(visto)))
    binario.chmod(0o700)
    estado = tmp_path / "est"
    res = opencode_adapter.correr(
        gordo, session_id="s8", cadena=["opencode/big-pickle"], estado=estado,
        cwd=str(tmp_path), claves={}, binario=str(binario),
    )  # fmt: skip
    lineas, pedido, carpeta, abiertas = json.loads(visto.read_text("utf-8"))
    llega = "\n".join(lineas)
    if marca := re.search(r"acaba en «(⤶+)»", pedido):  # se le dice cómo unirlas
        llega = llega.replace(f"{marca[1]}\n", "")
    assert not res["is_error"] and llega == gordo
    assert Path(carpeta).parent == estado / "prompts"  # la de este mensaje, no la de todos
    assert not any(r in abiertas for r in (f"{estado}/*", f"{estado}/prompts/*"))
    assert not Path(carpeta).exists()  # y al acabar se borra


def test_enlazar_quita_los_enlaces_que_ya_no_deben_estar(tmp_path: Path) -> None:
    real, aislada = tmp_path / "real", tmp_path / "aislada"
    (real / "gh").mkdir(parents=True)
    (real / "bandeja").mkdir()
    aislada.mkdir()
    (aislada / "bandeja").symlink_to(real / "bandeja")  # de una versión anterior
    (aislada / "viejo").symlink_to(real / "viejo")  # ya no existe en la real
    opencode_adapter._enlazar(real, aislada, opencode_adapter.PROPIAS)
    assert (aislada / "gh").is_symlink()
    assert not (aislada / "bandeja").is_symlink() and not (aislada / "viejo").is_symlink()


def test_solo_se_limpian_los_prompts_viejos(tmp_path: Path) -> None:
    import os
    import time

    carpeta = tmp_path / "est" / "prompts"
    carpeta.mkdir(parents=True)
    nuevo, viejo = carpeta / "nuevo.md", carpeta / "viejo.md"
    nuevo.write_text("x")
    viejo.write_text("x")
    de_un_run = carpeta / "muerto"
    de_un_run.mkdir()
    (de_un_run / "mensaje.md").write_text("x")
    antes = time.time() - opencode_adapter.PROMPT_VIEJO_S - 60
    os.utime(viejo, (antes, antes))
    os.utime(de_un_run, (antes, antes))
    opencode_adapter.correr(
        "hola", session_id="s7", cadena=["opencode/big-pickle"], estado=tmp_path / "est",
        cwd=str(tmp_path), claves={}, binario=_falso(tmp_path, set()),
    )  # fmt: skip
    assert nuevo.exists() and not viejo.exists()


def test_un_403_que_no_es_de_modelo_apagado_conserva_el_motivo() -> None:
    """El cuerpo se leía dos veces y el motivo se perdía."""

    def sin_suscripcion() -> urllib.error.HTTPError:
        return _http("u", 403, {"error": {"type": "forbidden", "message": "no credits left"}})

    with pytest.raises(ValueError, match="no credits left"):
        opencode.probar("opencode", "k", Red([_ficha("a", 1)], {"a": sin_suscripcion}))

    def entitlement() -> urllib.error.HTTPError:
        return _http("u", 403, {"error": {"type": "EntitlementError", "message": "subscribe"}})

    def fetch(url: str, clave: str | None, cuerpo: dict[str, Any] | None = None) -> Any:
        if url.endswith("/usage"):
            raise _http(url, 502, None)
        return Red([_ficha("a", 1)], {"a": entitlement})(url, clave, cuerpo)

    with pytest.raises(ValueError, match="suscripción OpenCode Go"):
        opencode.probar("opencode-go", "k", fetch)


# --- las claves de OpenCode (formato propio del paquete) ---------------------------------------


def test_claves_se_guardan_en_un_fichero_privado_y_se_leen(tmp_path: Path) -> None:
    ruta = tmp_path / "secretos" / "opencode.json"
    c = opencode.Claves(ruta)
    assert c.claves() == {"opencode-go": "", "opencode": ""} and c.proveedor("opencode") == {}
    c.guardar("opencode-go", "  clave-1  ")
    assert c.claves()["opencode-go"] == "clave-1"
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    assert stat.S_IMODE(ruta.parent.stat().st_mode) == 0o700
    assert opencode_adapter.claves_de(str(ruta)) == {"opencode-go": "clave-1", "opencode": ""}
    c.marcar_prueba("opencode-go", "OpenCode no acepta la clave")
    assert c.proveedor("opencode-go")["error"] == "OpenCode no acepta la clave"
    c.guardar("opencode-go", "clave-2")  # una clave nueva aún no se ha probado
    assert not c.proveedor("opencode-go").get("error")
    c.guardar("opencode-go", "")  # vacía, la borra
    assert c.claves()["opencode-go"] == ""
    with pytest.raises(KeyError):
        c.guardar("otro", "x")
    with pytest.raises(ValueError, match="buena pinta"):
        c.guardar("opencode", "dos palabras")


def test_claves_respeta_lo_que_otros_escriben_en_el_mismo_fichero(tmp_path: Path) -> None:
    ruta = tmp_path / "i.json"
    ruta.write_text(json.dumps({"version": 1, "proveedores": {"otro": {"clave": "z"}}}))
    opencode.Claves(ruta).guardar("opencode", "k")
    datos = json.loads(ruta.read_text())["proveedores"]
    assert datos["otro"] == {"clave": "z"} and datos["opencode"]["clave"] == "k"


def test_claves_sin_fichero_o_roto_no_hay_claves(tmp_path: Path) -> None:
    assert opencode.Claves(None).claves() == {"opencode-go": "", "opencode": ""}
    roto = tmp_path / "roto.json"
    roto.write_text("{no es json")
    assert opencode.Claves(roto).claves()["opencode"] == ""
    assert not any(opencode_adapter.claves_de(None).values())
    with pytest.raises(ValueError, match="no hay dónde guardar"):
        opencode.Claves(None).guardar("opencode", "k")


def test_el_adaptador_no_enlaza_lo_que_el_runner_manda_ocultar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_config = tmp_path / "home" / ".config"
    (real_config / "gh").mkdir(parents=True)
    (real_config / "mi-bandeja" / "secretos").mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(real_config))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home" / ".local" / "share"))
    env = opencode_adapter.entorno({}, tmp_path / "est", ocultar=["mi-bandeja"])
    config = Path(env["XDG_CONFIG_HOME"])
    assert (config / "gh").is_symlink() and not (config / "mi-bandeja").exists()


def test_el_runner_oculta_las_carpetas_con_sus_claves_y_sus_datos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bandeja.config import Config
    from bandeja.runner import Runner

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    cfg = Config.model_validate(
        {
            "data_dir": str(tmp_path / "share" / "mi-bandeja"),
            "auth_path": str(tmp_path / "cfg" / "mi-bandeja" / "auth.json"),
            "opencode_claves": str(tmp_path / "cfg" / "otra" / "secretos" / "oc.json"),
            "runs_dir": str(tmp_path / "estado" / "runs"),
        }
    )
    runner = Runner(Store(tmp_path / "t.db"), cfg, tmp_path)
    assert runner._ocultar_opencode() == ["bandeja", "mi-bandeja", "otra"]  # y el push
    argv = runner._argv_opencode("s1", ["opencode/x"], "/d")
    assert argv[argv.index("--ocultar") + 1] == "bandeja,mi-bandeja,otra"
    assert argv[argv.index("-m") + 1] == "bandeja.opencode_adapter"
    assert runner.estado_opencode() == tmp_path / "estado" / "opencode"


def test_opencode_trabaja_en_las_carpetas_extra_y_no_ve_los_datos_de_la_bandeja(
    tmp_path: Path,
) -> None:
    """Sin esto, un subagente en un worktree moría con «The user rejected permission»."""
    from bandeja.config import Config
    from bandeja.runner import Runner

    datos, arboles = tmp_path / "datos", tmp_path / "_worktrees"
    cfg = Config.model_validate(
        {
            "data_dir": str(datos),
            "store_db": str(datos / "t.db"),
            "auth_path": str(tmp_path / "cfg" / "auth.json"),
            "runs_dir": str(tmp_path / "estado" / "runs"),
            "adjuntos_dir": str(datos / "adjuntos"),
            # las dos últimas llevan dentro el login y las claves de OpenCode: no se abren
            "add_dirs": [str(datos), str(arboles), str(tmp_path / "cfg"), str(tmp_path / "estado")],
            "scratch": str(tmp_path / "scratch"),
        }
    )
    argv = Runner(Store(datos / "t.db"), cfg, datos)._argv_opencode("s1", ["opencode/x"], "/d")
    carpetas = [argv[i + 1] for i, x in enumerate(argv) if x == "--carpeta"]
    assert {str(arboles), str(tmp_path / "scratch"), str(datos / "adjuntos")} <= set(carpetas)
    assert not {str(datos), str(tmp_path / "cfg"), str(tmp_path / "estado")} & set(carpetas)

    env = opencode_adapter.entorno({}, tmp_path / "est", carpetas=[str(arboles)])
    config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    fuera = config["permission"]["external_directory"]
    assert next(iter(fuera.items())) == ("*", "deny")  # en OpenCode gana la última regla que casa
    assert fuera[f"{arboles}/*"] == "allow"
    # sin nadie que conteste, un `ask` corta al agente; se miran los permisos, no las rutas
    acciones = {
        accion
        for regla in config["permission"].values()
        for accion in (regla.values() if isinstance(regla, dict) else [regla])
    }
    assert acciones <= {"allow", "deny"}
    assert "experimental" not in config  # `continue_loop_on_deny` quitaría el freno de bucles


# --- las rutas de Ajustes ------------------------------------------------------------------------


@pytest.fixture
def api(tmp_path: Path) -> Any:
    from starlette.testclient import TestClient

    from bandeja.app import crear_app
    from bandeja.auth import Auth, crear_usuario
    from bandeja.config import Config

    auth_path = tmp_path / "auth.json"
    crear_usuario(auth_path, "ana", "una-contraseña-larga")
    cfg = Config.model_validate(
        {
            "hosts": ["testserver"],
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "visuales_dir": str(tmp_path / "visuales"),
            "opencode_claves": str(tmp_path / "cfg" / "opencode.json"),
        }
    )
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    store = Store(tmp_path / "t.db")
    app = crear_app(store, None, Auth(auth_path), cfg, static_dir=static)  # type: ignore[arg-type]
    c = TestClient(app, base_url="https://testserver")
    csrf = c.post("/login", json={"usuario": "ana", "password": "una-contraseña-larga"}).json()
    return c, {"x-csrf": csrf["csrf"]}, store


def test_api_opencode_pide_sesion_y_csrf(api: Any) -> None:
    c, _h, _ = api
    c.cookies.clear()
    assert c.get("/api/opencode").status_code == 401
    assert c.put("/api/opencode/claves/opencode", json={"clave": "k"}).status_code in (401, 403)


def test_api_opencode_claves_y_cadenas(api: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    c, h, store = api
    # sin red: el catálogo falla y se enseña el error, no se cae
    monkeypatch.setattr(opencode, "_fetch_http", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    d = c.get("/api/opencode").json()
    assert [p["id"] for p in d["proveedores"]] == ["opencode-go", "opencode", "atomic", "ollama"]
    assert not any(p["clave"] for p in d["proveedores"]) and d["instalado"] is False
    assert d["cadenas"] == {} and d["version"] == 0 and "errorModelos" in d["proveedores"][1]
    r = c.put("/api/opencode/claves/opencode", json={"clave": "secreta-123"}, headers=h)
    assert r.status_code == 200
    zen = next(p for p in r.json()["proveedores"] if p["id"] == "opencode")
    assert zen["clave"] is True and zen["conectado"] is True
    assert "secreta-123" not in r.text  # la clave nunca vuelve a la web
    assert c.put("/api/opencode/claves/otro", json={"clave": "x"}, headers=h).status_code == 404
    assert c.put("/api/opencode/claves/opencode", json={}, headers=h).status_code == 400
    # cadenas
    r = c.put(
        "/api/opencode/cadenas",
        json={"if_version": 0, "cadenas": {"codigo": ["opencode/big-pickle"]}},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["cadenas"] == {"codigo": ["opencode/big-pickle"]}
    assert modelos.leer(store)["historial"][0]["by"] == modelos.QUIEN
    r = c.put("/api/opencode/cadenas", json={"if_version": 0, "cadenas": {"codigo": []}}, headers=h)
    assert r.status_code == 409
    r = c.put(
        "/api/opencode/cadenas",
        json={"if_version": 1, "cadenas": {"codigo": ["sonnet"]}},
        headers=h,
    )
    assert r.status_code == 400
    # y los modelos por tipo las traen también
    m = c.get("/api/modelos").json()
    assert m["cadenas"] == {"codigo": ["opencode/big-pickle"]} and m["historial"]


def test_api_opencode_probar_apunta_el_resultado(
    api: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    c, h, _ = api
    assert c.post("/api/opencode/probar/opencode", headers=h).status_code == 400  # sin clave
    c.put("/api/opencode/claves/opencode", json={"clave": "k-1"}, headers=h)
    monkeypatch.setattr(opencode, "probar", lambda p, k: "Conectado · bien.")
    r = c.post("/api/opencode/probar/opencode", headers=h).json()
    assert r == {"ok": True, "detalle": "Conectado · bien."}

    def mal(p: str, k: str) -> str:
        raise ValueError("OpenCode no acepta la clave")

    monkeypatch.setattr(opencode, "probar", mal)
    r = c.post("/api/opencode/probar/opencode", headers=h).json()
    assert r["ok"] is False and "no acepta" in r["detalle"]
    zen = next(p for p in c.get("/api/opencode").json()["proveedores"] if p["id"] == "opencode")
    assert zen["conectado"] is False and zen["clave"] is True  # clave rechazada: no conectado
    assert c.post("/api/opencode/probar/otro", headers=h).status_code == 404


def test_opencode_niega_el_git_que_el_proyecto_no_permite(tmp_path: Path) -> None:
    """OpenCode decide con la última regla que casa: todo lo que negamos tiene que ser `deny`."""
    apagado = permisos.ordenes_git_denegadas(GitPermisos(push=False, pr=False, merge=False))
    conf = opencode_adapter.config_permisos([], tmp_path, apagado)["permission"]["bash"]
    assert set(conf.values()) == {"deny"}
    for orden in ("git push origin rama", "git -C x push", "gh pr create", "gh pr merge 3"):
        assert any(fnmatch.fnmatchcase(orden, p) for p in conf), orden
    encendido = permisos.ordenes_git_denegadas(GitPermisos())
    assert any(fnmatch.fnmatchcase("git push --force origin rama", p) for p in encendido)
    assert not any(fnmatch.fnmatchcase("git push -u origin rama", p) for p in encendido)
    assert not any(fnmatch.fnmatchcase("gh pr merge 3 --squash", p) for p in encendido)
    assert "bash" not in opencode_adapter.config_permisos([], tmp_path)["permission"]
    # y el run lleva lo del proyecto, con lo que se cambió en Ajustes
    cfg = Config.model_validate({"data_dir": str(tmp_path), "store_db": str(tmp_path / "t.db")})
    store = Store(tmp_path / "t.db")
    git_proyectos.guardar(store, "demo", {"merge": False}, if_version=0)
    runner = Runner(store, cfg, tmp_path)
    assert "gh pr merge*" in runner._argv_opencode("s1", ["opencode/x"], "/d", scope="demo")
    assert "gh pr merge*" not in runner._argv_opencode("s1", ["opencode/x"], "/d")


def test_un_run_de_opencode_lleva_las_reglas_que_lleva_claude(tmp_path: Path) -> None:
    """Sin ellas editaba en la carpeta principal, pasaba unos tests y se paraba sin rama ni PR."""
    import bandeja.runner as mod

    for orden in (["init", "-q"], ["remote", "add", "origin", "https://example.com/r.git"]):
        subprocess.run(["git", "-C", str(tmp_path), *orden], check=True)
    reglas = mod.reglas_otros_motores(
        tmp_path, ["PREFERENCIA-1\nenseña con mcp__x__y", "mcp__x__z", ""]
    )
    texto = reglas["opencode"]
    assert texto.startswith(f"{mod.REGLA_RAMA}\n\n{mod.REGLA_ENTREGA}")
    assert "PREFERENCIA-1" in texto and "mcp__" not in texto  # esa herramienta aquí no existe
    # Codex no puede escribir en git: no se le pide una rama, se le pide que lo diga
    idioma = mod.REGLA_IDIOMA_DEL_USUARIO  # las reglas en español no deciden en qué se contesta
    assert reglas["codex"] == f"{mod.REGLA_CODEX_SIN_GIT}\n\nPREFERENCIA-1\n\n{idioma}"
    # sin proyecto no hay código que entregar
    sin = f"P\n\n{idioma}"
    assert mod.reglas_otros_motores(None, ["P"]) == {"opencode": sin, "codex": sin}
    assert mod.reglas_otros_motores(None, []) == {}


def test_opencode_sin_git_o_sin_remoto_no_recibe_la_regla_de_la_rama(tmp_path: Path) -> None:
    import bandeja.runner as mod

    assert mod.reglas_otros_motores(tmp_path, [])["opencode"].startswith(mod.REGLA_SIN_GIT)
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    assert mod.reglas_otros_motores(tmp_path, [])["opencode"].startswith(mod.REGLA_SIN_REMOTO)


def test_las_reglas_llegan_a_opencode_por_su_config(tmp_path: Path) -> None:
    """De la línea del runner al `instructions` de OpenCode, también con un mensaje enorme."""
    visto = tmp_path / "visto.jsonl"
    falso = tmp_path / "opencode"
    falso.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os\n"
        "conf = json.loads(os.environ['OPENCODE_CONFIG_CONTENT'])\n"
        "leidas = [open(r, encoding='utf-8').read() for r in conf.get('instructions', [])]\n"
        f"open({str(visto)!r}, 'a').write(json.dumps(leidas) + '\\n')\n"
        "print(json.dumps({'type': 'text', 'sessionID': 's', 'part': {'text': 'ok'}}))\n",
        encoding="utf-8",
    )
    falso.chmod(0o755)
    como: dict[str, Any] = {
        "session_id": "s1", "cadena": ["opencode/x"], "estado": tmp_path / "estado",
        "cwd": str(tmp_path), "claves": {"opencode": "k"}, "binario": str(falso),
    }  # fmt: skip
    reglas = {"opencode": "Haz A=B 👍", "codex": "otra"}
    for mensaje in ("hola", "x" * (opencode_adapter.PROMPT_MAX + 1)):
        assert not opencode_adapter.correr(mensaje, reglas=reglas, **como)["is_error"]
    opencode_adapter.correr("sin reglas", **como)
    leidas = [json.loads(x) for x in visto.read_text(encoding="utf-8").splitlines()]
    assert leidas == [["Haz A=B 👍"], ["Haz A=B 👍"], []]
    fichero = tmp_path / "estado" / "reglas" / "s1.md"
    assert fichero.stat().st_mode & 0o777 == 0o600


def test_el_runner_pasa_las_reglas_y_el_adaptador_las_lee(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = Config.model_validate({"data_dir": str(tmp_path), "store_db": str(tmp_path / "t.db")})
    runner = Runner(Store(tmp_path / "t.db"), cfg, tmp_path)
    reglas = {"opencode": "una=dos\ntres", "codex": "cuatro"}
    argv = runner._argv_opencode("s1", ["opencode/x"], "/d", reglas=reglas)
    recibido: dict[str, Any] = {}

    def correr(mensaje: str, **kw: Any) -> dict[str, Any]:
        recibido.update(kw)
        return {"is_error": False}

    monkeypatch.setattr(opencode_adapter, "correr", correr)
    entrada = json.dumps({"message": {"content": "hola"}}) + "\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(entrada))
    assert opencode_adapter.main(argv[argv.index("bandeja.opencode_adapter") + 1 :]) == 0
    assert recibido["reglas"] == reglas
