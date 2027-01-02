"""Ajustes → Modelos en un navegador, a 390 y 1280 px. Playwright para Node; sin él, se salta."""

from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import modelos, modelos_web, opencode, suscripciones
from bandeja.store import Store

pytestmark = requiere_playwright


def test_elegir_la_secundaria_para_todo_cambiar_una_y_deshacer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si un desplegable no guarda lo que dice o la caja no cabe, nadie termina de configurarlo."""
    go = [
        {"ref": f"opencode-go/m{i}", "nombre": f"DeepSeek V{i} Flash", "detalle": ""}
        for i in range(7)
    ]
    grupos = [
        modelos_web._grupo("claude", "suscripcion", [], nombre="Claude"),
        modelos_web._grupo("opencode-go", "suscripcion", go),
        modelos_web._grupo("ollama", "local", [{"ref": "ollama/q", "nombre": "q", "detalle": ""}]),
    ]
    monkeypatch.setattr(modelos_web, "catalogo_de_chat", lambda *a, **k: {"grupos": grupos})
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        v = guion("modelos_navegador.js", url, carpeta_capturas(tmp_path))
    assert v["errores"] == []
    for ancho in ("390", "1280"):
        o = v[ancho]
        assert o["filas"] == 4 and not o["desborda"] and o["abajo"] <= o["alto"], o
        assert o["opciones"] == 4 + 4 + 1 + 1  # Claude, cuatro de Go, el local y «Ver más»
        assert o["todo"] == ["opencode-go/m0"] * 4
        assert o["una"] == "opencode-go/m6" and o["deshecho"] == "opencode-go/m0"
        assert o["local"] == ["ollama/q", ""]  # lo del equipo no hereda una secundaria de la nube
        assert o["misma"] == "opencode-go"  # las dos de Go: el general no enseña otra cosa
    par = modelos.orden(modelos.leer(store))
    assert par["codigo"] == ["sonnet", None] and par["resumen"] == ["haiku", None]


def test_el_selector_del_chat_carga_todo_a_la_vez_con_su_grafico_y_su_esfuerzo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si Claude saliera antes que los demás, el menú saltaría al llegar el resto; si el esfuerzo
    no viajara con el mensaje, el control no haría nada."""
    niveles = opencode.ESFUERZOS_CLAUDE
    fichas = [
        ("glm-5.4", "GLM 5.4"),
        ("minimax-m4", "MiniMax M4"),
        ("kimi-k3.2-flash", "Kimi K3.2"),
        ("deepseek-v4.1-flash", "DeepSeek V4.1 Flash"),
    ]
    go = [modelos_web._ficha(f"opencode-go/{i}", n, "", ("low", "high", "max")) for i, n in fichas]
    zen = [
        modelos_web._ficha("opencode/x", "GPT X", "2 / 10 $ por M"),
        modelos_web._ficha("opencode/deepseek-v4.1-flash-free", "DeepSeek V4.1 Flash Free"),
    ]
    sol = [modelos_web._ficha("codex/gpt-6.2-sol", "GPT-6.2 Sol")]
    claude = [modelos_web._ficha(m, m, "", niveles) for m in modelos.MODELOS]
    grupos = [
        modelos_web._grupo("claude", "suscripcion", claude, nombre="Claude"),
        modelos_web._grupo("codex", "suscripcion", sol, nombre="Codex"),
        modelos_web._grupo("opencode-go", "suscripcion", go),
        modelos_web._grupo("opencode", "api", zen, "Créditos aparte."),
    ]

    monkeypatch.setattr(modelos_web, "catalogo_de_chat", lambda *a, **k: {"grupos": grupos})
    cuotas = {"claude": 0.78, "codex": 0.5, "opencode-go": 0.31}
    subs = [
        {"id": s, "ventanas": [{"id": "seven_day", "nombre": "Semana", "utilization": u}]}
        for s, u in cuotas.items()
    ]
    monkeypatch.setattr(
        suscripciones.Suscripciones, "estado", lambda *a, **k: {"suscripciones": subs}
    )
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        v = guion("selector_navegador.js", url, carpeta_capturas(tmp_path))
    assert v["errores"] == []
    for ancho in ("390", "1280"):
        o = v[ancho]
        assert o["antes"] == {"cargador": True, "modelos": 0}, o  # nada a medias
        assert o["paradas"] == ["Básico", "Mínimo", "Rápido", "Medio", "Alto", "Máximo"]
        assert o["curva"] == {
            "on": "medio",
            "tarjetas": ["opencode-go/kimi-k3.2-flash", "codex/gpt-6.2-sol", "opus"],
            "puesta": "opencode-go/kimi-k3.2-flash",  # Claude va por el 78 %
            "cabe": True,
            "dentro": True,
        }
        # Kimi se midió en «max» y Opus en bajo no es como se midió: aquí no hay ningún número.
        texto = o["textoMedio"]
        assert "Kimi K3.2 · Bajo" in texto and "Opus · Bajo" in texto
        assert not {"1780", "1771", "1756", "Índice"} & set(texto.replace(":", " ").split()), texto
        filas = ["Kimi K3.2 · Bajo", "GPT-6.2 Sol", "Opus · Bajo", "Sonnet", "MiniMax M4"]
        assert o["globo"]["filas"] == filas
        assert o["globo"]["logos"] == 5 and o["globo"]["dentro"] and o["sinGlobo"]
        assert o["maximo"].endswith("· Muy alto")
        assert "Opus · Muy alto" in o["textoMaximo"]  # 1853 se midió en «high»
        assert "1853" not in o["textoMaximo"] and "Índice" not in o["textoMaximo"]
        assert "Opus · Alto" in o["textoAlto"] and "Índice 1853" in o["textoAlto"]
        assert "Índice: Arena WebDev · CC BY 4.0" in o["textoAlto"].splitlines()
        assert o["pasos"] == 6 and (ancho == "1280" or o["bajaDeslizador"]), o
        assert o["deslizado"] == {"nivel": "maximo", "tarjeta": "Opus · Bajo", "abierta": True}
        assert o["desplegado"] == {"cerrados": 0, "logos": 4, "comparar": False, "puntos": 0}
        assert o["tirador"] == 1
        assert o["arrastre"] == {"abierta": True, "tirador": 0, "encoge": False}
        cerrada = {"abierta": False, "chat": True}
        assert o["equis"] == cerrada and o.get("atras", cerrada) == cerrada
        assert o["escape"] == {"globo": False, "menu": True}
        assert o["alto"] == "Opus · Claude · Alto"
        assert o["cerrado"] == {
            "texto": "kimi-k3.2-flash-de-nombre-larguísimo",
            "color": "rgb(59, 130, 214)",
            "logo": "OpenCode Go",
            "pintado": True,
            "fila": True,
        }
        assert o["gratis"] == 1 and o["nota"].startswith("Va por la que más cuota")
        assert o["unica"] == "Solo una de tus suscripciones llega a este nivel."
        assert ancho == "1280" or o["baja"], o
        assert o["grupos"] == ["Claude", "Codex", "OpenCode Go", "OpenCode Zen"]
        assert o["accesos"][0] == "Incluido en tu suscripción" and len(o["accesos"]) == 2
        assert o["puntos"] == 9 and "$" not in o["grafico"]  # Zen no gasta suscripción
        assert o["dentro"] and o["lista"] and not o["desborda"] and o["pisadas"] == 0, o
        assert o["elegido"] == "opencode-go/glm-5.4" and o["abierto"]
        assert o["niveles"] == ["auto", "low", "high", "max"]
        assert o["boton"].endswith("· Alto") and o["otro"] == "auto"
        assert o["enviado"] == {
            "model": "opencode-go/glm-5.4",
            "effort": {"opencode-go/glm-5.4": "high"},
        }


def test_la_hoja_del_modelo_deja_un_solo_paso_atras(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si su entrada del historial se queda huérfana, «atrás» no hace nada o lleva a otra charla."""
    fichas = [modelos_web._ficha(m, m, "", opencode.ESFUERZOS_CLAUDE) for m in modelos.MODELOS]
    claude = modelos_web._grupo("claude", "suscripcion", fichas, nombre="Claude")
    monkeypatch.setattr(modelos_web, "catalogo_de_chat", lambda *a, **k: {"grupos": [claude]})
    store = Store(tmp_path / "t.db")
    for i, titulo in (("a1", "Charla uno"), ("a2", "Charla dos")):
        ficha = {"scope": "demo", "title": titulo, "owner": "ana", "model": "opus", "started": True}
        store.set("sessions", i, ficha, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        v = guion("selector_historial_navegador.js", url, carpeta_capturas(tmp_path))
    lista = [None, False]
    assert v == {
        "errores": [],
        "recargar": [["a1", False], lista],
        "cambiar": [["a2", False], ["a2", False], ["a1", False], lista],
        "volver": [lista, 1],
        "vista": [["a1", False], lista],
        "enviar": [False, lista],
        "raton": [0, False],
    }


def test_el_deslizador_de_esfuerzo_con_el_dedo_y_el_raton_guarda_y_no_miente(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el paso que ya marca el tirador no se puede elegir, o la hoja enseña un esfuerzo que no se
    guardó, la conversación corre con otro del que se ve."""
    fichas = [modelos_web._ficha(m, m, "", opencode.ESFUERZOS_CLAUDE) for m in modelos.MODELOS]
    claude = modelos_web._grupo("claude", "suscripcion", fichas, nombre="Claude")
    sol = modelos_web._ficha("codex/gpt-6.2-sol", "GPT-6.2 Sol", "", ("low", "medium", "high"))
    codex = modelos_web._grupo("codex", "suscripcion", [sol], nombre="Codex")
    monkeypatch.setattr(
        modelos_web, "catalogo_de_chat", lambda *a, **k: {"grupos": [claude, codex]}
    )
    store = Store(tmp_path / "t.db")
    for ancho in ("390", "1280"):  # cada ancho, su conversación: la otra ya queda con esfuerzo
        ficha = {"scope": "demo", "title": f"Charla {ancho}", "owner": "ana", "model": "opus"}
        store.set("sessions", f"a{ancho}", {**ficha, "started": True}, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        v = guion("selector_esfuerzo_navegador.js", url, carpeta_capturas(tmp_path))
    assert v["errores"] == []
    for ancho in ("390", "1280"):
        o = v[ancho]
        assert o["auto"] == ["alto", "Auto", "Opus · Auto"], o
        assert o["medio"] == ["alto", "Medio", "Opus · Medio"], o
        assert o["parche"] == {"effort": {"opus": "medium"}}
        assert o["fallo"] == o["antes"] == ["alto", "Alto", "Opus · Alto"], o
        assert o["boton"].endswith("· Alto")
        assert o["tarjeta"] == "medio" and o["hueco"] == "", o
