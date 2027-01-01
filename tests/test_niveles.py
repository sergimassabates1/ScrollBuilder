"""El reparto por nivel: qué suscripción se gasta. Si falla, se agota una mientras otra sobra."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from bandeja import modelos, modelos_web, niveles

LOGOS = Path(modelos_web.__file__).with_name("integraciones_web") / "logos"
LOGO = {"claude": "claude-c"}  # como en `web/niveles.js`
AHORA = datetime(2026, 12, 27, 12, tzinfo=UTC)


def _grupos() -> list[dict[str, Any]]:
    def fichas(
        *refs: str, tope: str = "max", medio: tuple[str, ...] = ("medium",)
    ) -> list[dict[str, Any]]:
        return [modelos_web._ficha(r, r, "", ("low", *medio, "high", tope)) for r in refs]

    go = ("kimi-k3.2-flash", "deepseek-v4.1-flash", "gemini-4-argon", "minimax-m4")
    gratis = ("opencode/deepseek-v4.1-flash-free", "opencode/muse-ember-1.1-free")
    codex = ("codex/gpt-6.3-astra", "codex/gpt-6.2-astra", "codex/gpt-6.2-sol", "codex/gpt-6-luna")
    return [
        modelos_web._grupo(
            "claude",
            "suscripcion",
            fichas(*modelos.MODELOS, medio=("medium", "xhigh")),
            nombre="Claude",
        ),
        modelos_web._grupo("codex", "suscripcion", fichas(*codex, tope="xhigh"), nombre="Codex"),
        modelos_web._grupo(
            "opencode-go", "suscripcion", fichas(*(f"opencode-go/{m}" for m in go), medio=())
        ),
        modelos_web._grupo("opencode", "api", fichas(*gratis)),
    ]


def _ventana(vid: str, uso: float, horas: float) -> dict[str, Any]:
    fin = (AHORA + timedelta(hours=horas)).isoformat()
    return {"id": vid, "nombre": vid, "utilization": uso, "resetsAt": fin}


def _niveles(**ventanas: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    ids = ("claude", "codex", "opencode-go")
    subs = [{"id": s, "ventanas": ventanas.get(s.replace("-", "_"), [])} for s in ids]
    lista = niveles.calcular(_grupos(), {"suscripciones": subs}, AHORA)
    return {n["id"]: n for n in lista}


def _refs(nivel: dict[str, Any]) -> list[str]:
    return [o["ref"] for o in nivel["opciones"]]


def test_cada_nivel_lleva_el_modelo_equivalente_de_cada_suscripcion() -> None:
    n = _niveles()
    assert list(n) == ["basico", "minimo", "rapido", "medio", "alto", "maximo"]
    baratos = {"haiku", "codex/gpt-6-luna"}
    assert {(o["ref"], o["esfuerzo"]) for o in n["basico"]["opciones"]} == {
        (r, "low") for r in baratos
    }
    # Sin uno por encima de Haiku y Luna, Mínimo es el mismo modelo pensando más.
    assert {(o["ref"], o["esfuerzo"]) for o in n["minimo"]["opciones"]} == {
        (r, "medium") for r in baratos
    }
    # Claude y Codex no tienen uno intermedio: Sonnet y Sol, pensando poco.
    assert {(o["ref"], o["esfuerzo"]) for o in n["rapido"]["opciones"]} == {
        ("sonnet", "low"),
        ("codex/gpt-6.2-sol", "low"),
        ("opencode-go/deepseek-v4.1-flash", "low"),
    }
    # Astra 6.2 tiene la nota de Sol, pero gasta cuatro veces más: no es equivalente.
    medio = {"opus", "codex/gpt-6.2-sol", "opencode-go/kimi-k3.2-flash"}
    assert set(_refs(n["medio"])) == medio
    assert set(_refs(n["alto"])) == {"opus", "codex/gpt-6.3-astra"}  # Go no llega
    assert {o["esfuerzo"] for o in n["maximo"]["opciones"]} == {"xhigh"}
    # El que no admite «medium» se queda en el mayor por debajo, sin pasarse.
    assert {o["ref"]: o["esfuerzo"] for o in n["medio"]["opciones"]}[
        "opencode-go/kimi-k3.2-flash"
    ] == "low"
    assert n["rapido"]["gratis"]["ref"] == "opencode/deepseek-v4.1-flash-free"
    assert n["maximo"]["gratis"] is None


def test_el_globo_dice_todos_los_que_entran_con_su_marca_y_sin_repetir() -> None:
    n = _niveles()
    marcas = {m["ref"]: m["marca"] for m in n["alto"]["modelos"]}
    assert marcas == {"opus": "claude", "fable": "claude", "codex/gpt-6.3-astra": "openai"}
    medio = [m["ref"] for m in n["medio"]["modelos"]]
    assert len(medio) == len(set(medio)) and "opencode-go/minimax-m4" in medio
    for ref in (m for g in _grupos() for m in (f["ref"] for f in g["modelos"])):
        assert (LOGOS / f"{LOGO.get(niveles.marca(ref), niveles.marca(ref))}.svg").is_file(), ref


def test_gana_la_que_mas_cuota_tiene_para_el_plazo_que_le_queda() -> None:
    igual = _niveles(
        claude=[_ventana("seven_day", 0.78, 84)], codex=[_ventana("seven_day", 0.31, 84)]
    )
    assert _refs(igual["maximo"])[0] == "codex/gpt-6.3-astra"
    # Con un 22 % libre que se renueva en 6 h, lo que no se gaste en Claude se pierde.
    acaba = _niveles(
        claude=[_ventana("seven_day", 0.78, 6)], codex=[_ventana("seven_day", 0.31, 160)]
    )
    assert _refs(acaba["maximo"])[0] == "opus"


def test_con_casi_nada_libre_no_se_empieza_aunque_se_renueve_pronto() -> None:
    n = _niveles(claude=[_ventana("seven_day", 0.96, 2)], codex=[_ventana("seven_day", 0.5, 160)])
    assert _refs(n["maximo"])[0] == "codex/gpt-6.3-astra"
    solo_sesion = _niveles(claude=[_ventana("five_hour", 0.5, 2)])
    assert solo_sesion["maximo"]["opciones"][0]["libre"] == 0.5


def test_una_ventana_agotada_o_solo_de_un_modelo() -> None:
    n = _niveles(
        claude=[_ventana("seven_day", 0.1, 84), _ventana("seven_day_opus", 0.99, 84)],
        codex=[_ventana("five_hour", 0.6, 1), _ventana("seven_day", 0.6, 84)],
    )
    assert _refs(n["maximo"]) == ["codex/gpt-6.3-astra", "opus"]
    assert n["maximo"]["opciones"][1]["agotada"]
    assert _refs(n["medio"])[0] == "sonnet"  # el tope de Opus no aparta a Sonnet
    assert n["medio"]["opciones"][-1]["libre"] is None  # sin dato, la última y sin inventar el %


def test_cada_nota_dice_con_que_esfuerzo_se_midio_y_la_heredada_no_dice_ninguno() -> None:
    """Si no, la tarjeta enseñaría como suyo el número de otro modelo o de otro esfuerzo."""
    con = {r: modelos_web._ficha(r, r)["medidoCon"] for r in ("opus", "sonnet", "haiku")}
    assert con == {"opus": "high", "sonnet": "", "haiku": ""}
    assert modelos_web._ficha("opencode-go/kimi-k3.2-flash", "Kimi")["medidoCon"] == "max"


def test_medio_de_claude_es_opus_en_bajo_aunque_su_nota_pase_del_tope() -> None:
    esfuerzos = ["low", "medium", "high"]
    fichas = [
        {"ref": "sonnet", "calidad": 1750, "gasto": 1.0, "esfuerzos": esfuerzos},
        {"ref": "opus", "calidad": 1850, "gasto": 2.0, "esfuerzos": esfuerzos},
    ]
    medio = next(n for n in niveles.NIVELES if n[0] == "medio")
    assert niveles._elegido(fichas, medio) == (fichas[1], "low")
