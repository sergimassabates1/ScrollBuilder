# Datos de uso (telemetría)

[← README](../README.es.md)

La telemetría está **apagada hasta que digas que sí**. Solo puede mandar datos de uso **sin
contenido**, para saber si Scroll Builder se instala y se actualiza bien, cuánto se usa y cuánto cuesta
cada conversación. La primera vez que la usas te pregunta (con «Sí» y «No» del mismo tamaño) y, si
dices que no, no vuelve a preguntar. Se cambia en **Ajustes → Privacidad y datos de uso**.

## Quién responde

La persona cuyo nombre y contacto enseña la propia bandeja en la tarjeta de la primera vez y en
**Ajustes → Privacidad y datos de uso**, apartado «Quién responde y quién lo guarda». Allí consta
también quién guarda los datos por su cuenta (encargado del tratamiento). Ambos salen de
`src/bandeja/telemetria_responsable.json`.

## Qué se manda

En cada envío:

- un identificador aleatorio que se crea al activar (no es tu usuario, tu cuenta ni tu equipo);
- la versión de Scroll Builder, tu sistema (Linux, Mac o WSL) y la versión de Python.

Y estos eventos, cada uno con su fecha y hora (UTC, al minuto):

| Evento | Qué lleva |
|---|---|
| Paso de `scrollbuilder init` | cuál (python, uv, claude, config, usuario, servicio, web, login, otro) y si salió bien, con aviso o falló; sin mensajes |
| Fin de `scrollbuilder init` | bien o mal |
| Primer chat | minutos entre terminar la instalación y tu primera respuesta |
| Actualización | versión de antes y de ahora |
| En marcha | que Scroll Builder estuvo encendido ese día |
| Plugins | cuáles de los que vienen con Scroll Builder tienes instalados o en favoritos (ninguno más); se manda al cambiar y una vez al mes |
| Pantallas del día | cuántas veces abriste cada una (Bandeja, Chat, Ajustes, Directo, Todas); una pantalla de una extensión cuenta como «extension», sin su nombre |
| Uso del día | cuántas respuestas de Claude hubo |
| | tokens (entrada, salida, leídos y escritos en caché) por familia de modelo (Opus, Sonnet, Haiku, otro) |
| | cuántas veces se usó cada herramienta de Claude Code (las de un servidor MCP cuentan como «mcp» y las que no están en la lista, como «otra») |
| | cuántas veces se usaron skills: por su nombre solo las de la lista que enseña el aviso; las demás, como «otra». De serie la lista está vacía |
| | cuánto ocupaba el contexto al empezar cada conversación nueva, en tramos (menos de 20.000 tokens, 20.000-40.000, 40.000-60.000, 60.000-100.000, 100.000 o más) |

La lista es cerrada: un evento, un campo o un valor que no esté en ella se rechaza antes de
guardarse.

## Qué no se manda nunca

Lo que escribes o te contesta Claude; los nombres de tus proyectos, conversaciones, skills, plugins o
pantallas propias; rutas, claves, tu usuario o el nombre de tu equipo; nada de tu sesión de Claude
Code ni de tu cuenta de Anthropic. El servidor no guarda tu IP.

## Cuándo y dónde

- Con la telemetría activada, los envíos van por HTTPS, aproximadamente cada 15 minutos si hay algo
  pendiente, al servidor que indica `telemetria_responsable.json`. El resumen de un día sale cuando
  el día ha terminado.
- Antes de decidir solo se apuntan **en tu equipo**, sin identificador, los pasos de la instalación,
  el primer chat y las actualizaciones, como mucho 30 días. Si dices que sí, se envían; si dices que
  no, se borran. El uso diario y los plugins no se cuentan sin tu sí.
- El estado local está en `telemetria.json`, en la carpeta de datos, legible solo por tu usuario.
- Si cambia lo que se manda o para qué, se te vuelve a preguntar. Hasta que aceptes, lo nuevo no se
  cuenta; lo que ya habías aceptado, sí.

## Para qué, base y plazo

Para medir si Scroll Builder se instala y se actualiza sin ayuda, cuánta gente lo usa, si cada versión
mejora el uso y qué se usa más y cuánto pesa cada conversación, y para enseñar en cada plugin de la
Scroll Builder cuántas instalaciones lo tienen y cuántas lo marcaron como favorito (**esos totales son
públicos**). No se usa para publicidad, ni se
vende ni se cede, ni se junta con otros datos.

La base es tu consentimiento (RGPD art. 6.1.a). Los eventos se borran del servidor a los 12 meses;
los recuentos sin identificador pueden quedar más tiempo. Si tienes menos de 14 años, no la actives.

## Tus derechos

- **«Ver lo que enviaré»** enseña el JSON exacto del próximo envío; lo ya enviado queda a la vista.
- **«Borrar mis datos»** retira tu consentimiento y pide al servidor que borre todo lo de tu
  identificador; si no responde, se reintenta.
- Puedes acceder, rectificar o limitar el tratamiento escribiendo al contacto de Scroll Builder, y
  reclamar ante la Agencia Española de Protección de Datos ([aepd.es](https://www.aepd.es)).

## Sin servidor configurado

Una copia de Scroll Builder con `telemetria_responsable.json` sin responsable o sin servidor no pregunta
ni envía nada, hagas lo que hagas en Ajustes.

Código: `src/bandeja/telemetria.py` (la lista cerrada es `EVENTOS`); pruebas:
`tests/test_telemetria.py`. Las otras conexiones de Scroll Builder (Anthropic, tipografías de Google
Fonts y lo que actives) están en el [README](../README.es.md#seguridad-y-privacidad).
