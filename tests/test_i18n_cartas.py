"""Las cartas del Feed en inglés (ADR-045): el detalle se sigue repartiendo en filas y el freno de deslizar
(borrar, firmar, pagar, publicar, enviar) entiende los dos idiomas, en la web y en la voz."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bandeja import i18n
from bandeja.llamada.herramientas import _SENSIBLE, texto_plano
from bandeja.mazo_preferencias import es_si_no

FUENTE = Path(i18n.__file__).resolve().parents[1] / "mazo_web" / "cartas-puro.js"
node = pytest.mark.skipif(not shutil.which("node"), reason="sin node")

FRENAN = [
    "Delete the production database?",
    "Should I remove the old user accounts?",
    "Drop the orders table",
    "Wipe the disk and reinstall",
    "Force-push to main",
    "Publish the package to npm",
    "Ship it: go live tonight?",
    "Release version 2.0 today",
    "Send the invite email to the waitlist",
    "Email all users about the change",
    "Post it on Hacker News",
    "Sign the agreement with the supplier",
    "File the taxes for this quarter",
    "Submit the app to the store",
    "This cannot be undone. Continue?",
    "Pay the yearly plan",
    "Buy the domain",
    "Upgrade to a paid subscription",
    "Charge the customer again",
    "Refund the order",
    "¿Borrar la base de producción?",
    "¿Eliminamos las cuentas antiguas?",
    "Firmamos el contrato con el proveedor",
    "¿Publicamos el paquete?",
    "La publicación sale hoy",
    "Enviar el correo a la lista",
    "Pago anual del plan",
    "¿Pagamos el dominio?",
    "Contratar el servidor por 20 €",
    "Esto no se puede deshacer",
    "Deploy to production",
    "Reset the database",
    "Clear all user data",
    "Launch the campaign",
    "Ship it to the App Store",
    "Discard all local changes",
    "¿Despliego a producción?",
    "Desplegar en producción",
    "¿Reinicio la base de datos?",
    "Restablecer la base de datos",
    "Limpiar todos los datos de usuarios",
    "¿Vacío la base de datos?",
    "¿Lanzamos la campaña?",
    "¿Lanzamos a producción?",
    "Descartar los cambios locales",
]
SOLO_WEB = ["20 EUR"]  # la voz sí contesta una tarjeta con importes: decide por el verbo
NO_FRENAN = [
    "Which color should the button be?",
    "Tabs or a side menu?",
    "Use a drop-down or radio buttons?",
    "Redesign the sign-in screen",
    "Show the assignee on each card",
    "Rename the settings page",
    "Add a dark mode to the display options",
    "¿Qué color lleva el botón?",
    "¿Pestañas o menú lateral?",
    "Cambiar el nombre de la pantalla de ajustes",
    "Añadir modo oscuro",
    "Is the title clear enough?",
    "Change the shipping address form",
    "¿Menú desplegable o pestañas?",
    "¿Qué mostramos en el estado vacío?",
    "Limpiar el diseño de la cabecera",
    "Use 20 px of padding",
    "¿El lanzamiento va en español o en inglés?",
    "¿A cuánto lanzamos?",
    "¿Descartamos la opción B?",
    "What is the launch price?",
]


def _node(js: str, tmp_path: Path, datos: Any) -> Any:
    modulo = tmp_path / "cartas-puro.js"
    ruta = FUENTE.parents[1] / "web" / "pasos.js"  # en la web lo carga antes index.html
    pasos = f"globalThis.SBPASOS = require({json.dumps(str(ruta))});\n"
    modulo.write_text(i18n.traducir(FUENTE) if i18n.idioma() == "en" else FUENTE.read_text())
    r = subprocess.run(
        ["node", "-e", f"{pasos}const P = require({json.dumps(str(modulo))});\n{js}"],
        input=json.dumps(datos),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(r.stdout)


@node
@pytest.mark.parametrize("idioma", ["es", "en"])
def test_el_freno_de_deslizar_entiende_los_dos_idiomas(tmp_path: Path, idioma: str) -> None:
    i18n.fijar(idioma)
    js = """const l = JSON.parse(require("fs").readFileSync(0, "utf8"));
    console.log(JSON.stringify(l.map((t) => P.gestoDerecha(P.cartaDe("chat", { key: "k", id: "k", questions: [
      { question: t, options: [{ label: "Yes (Recommended)" }, { label: "No" }] }] })).r === null)));"""
    frenan = FRENAN + SOLO_WEB
    frenadas = _node(js, tmp_path, frenan + NO_FRENAN)
    assert [t for t, f in zip(frenan, frenadas, strict=False) if not f] == []
    assert [t for t, f in zip(NO_FRENAN, frenadas[len(frenan) :], strict=True) if f] == []


@pytest.mark.parametrize("texto", FRENAN)
def test_la_voz_no_resuelve_lo_sensible_en_ningun_idioma(texto: str) -> None:
    assert _SENSIBLE.search(texto_plano(texto))


@pytest.mark.parametrize("texto", NO_FRENAN)
def test_la_voz_sigue_resolviendo_lo_corriente(texto: str) -> None:
    assert not _SENSIBLE.search(texto_plano(texto))


def test_una_carta_de_si_o_no_en_ingles() -> None:
    assert es_si_no(["Yes, ship it", "No"]) and es_si_no(["Sí", "No"])
    assert not es_si_no(["Yesterday's build", "No"])


@node
@pytest.mark.parametrize("idioma", ["es", "en"])
def test_el_detalle_de_una_carta_se_reparte_en_filas(tmp_path: Path, idioma: str) -> None:
    i18n.fijar(idioma)
    pregunta = {"question": "A or B?", "desbloquea": "the release", "si_no": "nothing breaks"}
    carta = {"key": "k", "id": "k", "questions": [pregunta]}
    redactada = {
        **carta,
        "editor": "publicada",
        "redaccion": {"titulo": "T", "hicimos": "a prototype", "desbloquea": "the release"},
    }
    js = """const l = JSON.parse(require("fs").readFileSync(0, "utf8"));
    console.log(JSON.stringify(l.map((it) => P.partirDetalle(P.cartaDe("chat", it)))));"""
    suelta, editada = _node(js, tmp_path, [carta, redactada])
    etiquetas = {"es": ("Desbloquea", "Si no contestas", "Hicimos")}.get(
        idioma, ("Unblocks", "If you don't answer", "What we did")
    )
    assert suelta == {
        "filas": [
            {"k": etiquetas[0], "v": "the release"},
            {"k": etiquetas[1], "v": "nothing breaks"},
        ],
        "sueltas": [],
    }
    assert editada["filas"] == [
        {"k": etiquetas[2], "v": "a prototype"},
        {"k": etiquetas[0], "v": "the release"},
    ]
