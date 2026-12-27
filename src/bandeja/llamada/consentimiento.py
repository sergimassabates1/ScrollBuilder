"""El sí explícito antes de la primera llamada (regla 3 de `CLAUDE.md`, ADR-022 Enm. 9).

La llamada en directo manda a una nube la voz de la persona y el contexto del setup: los nombres
de sus proyectos y, si llama desde una conversación, su título y sus últimos mensajes (que pueden
llevar datos de terceros: correos, nombres). «Nada sale del equipo sin un sí explícito», así que no
basta un aviso: la persona marca una **casilla propia por proveedor**, junto a donde pega su clave
(Integraciones), y la bandeja la guarda. Mientras no esté guardada, ni se emite token (Gemini) ni
ticket (Qwen) ni se prueba la clave: `live.emitir_token`, `live.emitir_ticket_qwen` y las pruebas
de Integraciones llaman a `exigir` antes de tocar la red.

El texto dice qué se envía y a qué región. Si cambia el texto o el destino, sube `VERSION`: el sí
guardado deja de valer y se vuelve a preguntar. La redacción es la del CLO (rutina: es el texto de
un aviso legal de un tratamiento ya decidido) y la revisa él antes de publicar el repo.
"""

from __future__ import annotations

from bandeja import i18n
from bandeja.integraciones import Consentimiento

VERSION = 2

_QUE_SE_ENVIA = (
    "Al llamar se envía a {destino}: tu voz y todo lo que capte el micrófono (también la de quien"
    " hable cerca: avísale antes), lo que le dices y lo que te contesta, y el contexto de la "
    "llamada: los nombres de tus proyectos y vistas, tus preferencias de trato, los últimos "
    "mensajes de la conversación desde la que llamas y lo que la voz consulte durante la llamada "
    "(tareas, cartas del Feed, conversaciones y estado de la app). Puede incluir datos de otras "
    "personas, como nombres o correos. Va con tu clave, desde tu equipo; nosotros no lo "
    "recibimos. La transcripción se guarda en tu equipo; el audio, solo si lo activas (viene "
    "apagado), y se borra a los 30 días. Si quitas el sí o borras la clave, no hay más llamadas y"
    " la que esté en marcha deja de enviar y se corta en unos segundos."
)

REGIONES = {
    "gemini": (
        "Google (API de Gemini): puede procesarlo y guardarlo fuera de la UE. Si estás en el"
        " Espacio Económico Europeo, Suiza o Reino Unido, Google no lo usa para mejorar sus"
        " productos y exige usar el servicio de pago (clave de un proyecto con facturación"
        " activada). Fuera de esas zonas, con el plan gratuito Google sí usa tu voz, el contexto y"
        " las respuestas para mejorar sus productos y pueden leerlos revisores humanos; con"
        " facturación activada, no. Google conserva lo enviado 55 días para detectar abusos. La"
        " voz puede buscar en Google. «Probar» envía los nombres de tus proyectos."
    ),
    "qwen": (
        "Alibaba Cloud (Model Studio, endpoint internacional): los datos se guardan en Singapur y"
        " el procesamiento puede hacerse también en otros países, fuera de la UE. Alibaba declara"
        " que no usa tus datos para entrenar modelos; su aviso de privacidad no dice cuánto tiempo"
        " los guarda."
    ),
    "openrouter-voz": (
        "OpenRouter (EE. UU.) y la empresa del modelo que elijas: fuera de la UE. OpenRouter dice"
        " que no guarda lo dicho salvo que actives su registro (sí guarda datos técnicos de cada"
        " uso, y puede retenerlo para prevenir abusos) y que no entrena con ello. La empresa del"
        " modelo aplica sus propias condiciones: puede guardarlo y algunas entrenan con ello"
        " (míralo en los ajustes de privacidad de OpenRouter)."
    ),
}
DESTINOS = {
    "gemini": "Google (Gemini Live)",
    "qwen": "Alibaba Cloud (Qwen Omni Realtime)",
    "openrouter-voz": "OpenRouter y la empresa del modelo elegido",
}

_FALTA_EL_SI = (
    "Antes de llamar con {0} tienes que dar tu sí a enviarle tu voz y el contexto de la llamada: "
    "marca la casilla en Integraciones, junto a la clave."
)


class SinConsentimiento(PermissionError):
    """La persona no ha dado su sí a mandar su voz y su contexto a este proveedor."""


def consentimiento(proveedor: str, *, previo: bool = False) -> Consentimiento:
    """El `Consentimiento` de la `Integracion` de un proveedor de voz. `previo`: quien ya lo había
    dado antes de que existiera la casilla (la bandeja de su dueño) no vuelve a darlo."""
    return Consentimiento(
        texto=i18n.t(_QUE_SE_ENVIA).format(destino=i18n.t(DESTINOS[proveedor])),
        region=i18n.t(REGIONES[proveedor]),
        version=VERSION,
        previo=previo,
    )


def exigir(proveedor: str, consentido: bool) -> None:
    """No sigue sin el sí: `SinConsentimiento` con un texto que la web enseña tal cual."""
    if consentido is not True:
        raise SinConsentimiento(
            i18n.t(_FALTA_EL_SI).format(i18n.t(DESTINOS.get(proveedor, proveedor)))
        )
