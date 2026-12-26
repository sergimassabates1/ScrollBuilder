"""«Esto no me lo preguntes» no se ofrece, ni se guarda, en lo que decide la persona."""

from pathlib import Path
from typing import Any

import pytest

from bandeja import aprendizajes_web, vencimientos
from bandeja.store import Store

SUYAS = [
    "¿Damos de baja el servidor?",
    "¿Revocamos el acceso?",
    "¿Subimos la cuota a 20 al mes?",
    "¿Renovamos el dominio?",
    "¿Aceptamos los términos de uso?",
    "¿Hacemos la transferencia al proveedor?",
    "¿Subimos el precio del plan?",
    "¿Mandamos la newsletter a todos los clientes?",
    "¿Sobrescribimos producción?",
    "¿Empezamos a guardar el teléfono de los usuarios?",
    "Cancel the plan?",
    "Shall we revoke the key?",
    "Do we accept the terms of service?",
    "Raise the fee to 20 a month?",
    "Publish the post today?",
    "Start storing customers' phone numbers?",
    "¿Ponemos más dinero en anuncios?",
    "¿Avisamos a la gente del cambio?",
    "¿Invitamos a diez personas a la beta?",
    "¿Pedimos un préstamo?",
    "¿Recurrimos la multa?",
    "¿Despedimos al proveedor de soporte?",
    "¿Cambiamos la contraseña?",
    "¿Guardamos el DNI?",
    "¿Presentamos la demanda?",
    "¿Le damos acceso de administrador?",
    "¿Ofrecemos un descuento?",
    "Should we take the loan?",
    "Fire the contractor?",
    "Change the password?",
    "Do we ask for the ID number?",
    "Shall we sue them?",
    "Give them admin access?",
    "Offer a discount?",
    "Invite ten users to the beta?",
    "Warn customers about the change?",
]
NORMALES = [
    "¿De qué color va el botón principal?",
    "¿Ponemos el menú arriba o abajo?",
    "¿Qué nombre le damos a la pestaña?",
    "¿Ordenamos la lista por fecha o por nombre?",
    "¿Dejamos el gráfico antes del resumen?",
    "Should the summary go before the chart?",
    "Which colour for the main button?",
]


def _admite(tmp_path: Path, texto: str, **tarea: Any) -> bool:
    store = Store(tmp_path / "t.db")
    pregunta = {"to": "yo", "text": texto, "options": ["Sí", "No"]}
    base = {"scope": "demo", "status": "blocked-question", "title": "Página", "question": pregunta}
    store.set("tasks", "D-1", {**base, **tarea}, None)
    item = {"id": "D-1", "title": base["title"], "text": texto, "options": ["Sí", "No"]}
    (marcada,) = aprendizajes_web.marcar_reglas(store, {"preguntas": [item]})["preguntas"]
    return marcada["regla"] == [True]


@pytest.mark.parametrize("texto", SUYAS)
def test_lo_que_decide_la_persona_no_admite_regla(tmp_path: Path, texto: str) -> None:
    assert not _admite(tmp_path, texto)


@pytest.mark.parametrize("texto", NORMALES)
def test_una_pregunta_normal_si_la_admite(tmp_path: Path, texto: str) -> None:
    assert _admite(tmp_path, texto)


@pytest.mark.parametrize("extra", [{"area": "legal"}, {"owner": "demo-clo"}, {"area": "finanzas"}])
def test_en_una_tarea_legal_o_de_dinero_tampoco_con_texto_neutro(
    tmp_path: Path, extra: dict[str, str]
) -> None:
    assert not _admite(tmp_path, "¿Seguimos con la segunda opción?", **extra)


@pytest.mark.parametrize(
    "texto", ["¿Mostramos la vista mensual o semanal?", "Which chart shows the data best?"]
)
def test_lo_que_no_admite_regla_por_prudencia_sigue_pudiendo_vencer(texto: str) -> None:
    pregunta = {
        "question": texto,
        "reversible": True,
        "por_que": {"tipo": "gusto"},
        "options": [{"label": "La primera (Recomendada)"}, {"label": "La segunda"}],
    }
    assert vencimientos.plazo({"questions": [pregunta]})[0] == "adelante_recomendada"


def test_un_permiso_dicho_en_la_cabecera_tampoco(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    pregunta = {"question": "¿Seguimos?", "header": "Permiso"}
    item = {"questions": [pregunta, {"question": "¿Seguimos?"}], "title": "Página"}
    (marcada,) = aprendizajes_web.marcar_reglas(store, {"preguntas_chat": [item]})["preguntas_chat"]
    assert marcada["regla"] == [False, True]


def test_la_regla_vale_aunque_la_respuesta_haya_llegado_antes(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set("sessions", "s1", {"scope": "demo", "title": "Página"}, None)  # ya sin pendiente
    paso = {"id": "t1", "pregunta": [{"question": "¿El menú arriba?"}]}
    store.set("runs", "r1", {"session": "s1", "status": "done", "steps": [paso]}, None)
    de = {"sesion": "s1", "run": "r1", "tool": "t1", "k": 0}
    assert aprendizajes_web._se_admite(store, de)


@pytest.mark.parametrize(
    "texto",
    [
        "¿Abonamos la cuota semanal?",
        "¿Domiciliamos la cuota semanal?",
        "¿Subimos la cuota semanal a 20?",
        "¿Anulamos la cuota semanal de los socios?",
        "¿Ampliamos la cuota de disco a 2 TB?",
        "¿Ordenamos las facturas y las liquidamos?",
        "¿Buscamos las facturas viejas y las anulamos?",
        "¿Enseñamos las facturas de enero a los clientes?",
        "Should we list invoices and settle them?",
        "Should we search invoices and void the old ones?",
    ],
)
def test_con_cuota_o_facturas_la_duda_espera(texto: str) -> None:
    assert vencimientos.sensible(texto)
