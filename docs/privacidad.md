# Datos de uso (telemetría)

[← README](../README.es.md) · [English](privacidad.en.md) · La [llamada de voz](#llamada-de-voz) va aparte.

La telemetría está **apagada hasta que digas que sí**. Solo puede mandar datos de uso **sin
contenido**, para saber si Scroll Builder se instala y se actualiza bien, cuánto se usa, cuánto cuesta
cada conversación y qué falla. La primera vez que la usas te pregunta (con «Sí» y «No» del mismo tamaño) y, si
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
| Paso de `scrollbuilder init` | cuál (python, uv, claude, config, usuario, servicio, web, login, otro; «claude» cubre si está instalado y si tiene la sesión iniciada) y si salió bien, con aviso o falló; sin mensajes |
| Fin de `scrollbuilder init` | bien o mal |
| Primer chat | minutos entre terminar la instalación y tu primera respuesta |
| Actualización | versión de antes y de ahora |
| En marcha | que Scroll Builder estuvo encendido ese día |
| Plugins | cuáles de los que vienen con Scroll Builder tienes instalados o con tu estrella (ninguno más); se manda al cambiar y una vez al mes |
| Pantallas del día | cuántas veces abriste cada una (Bandeja, Chat, Ajustes, En directo, Todas); el Feed, los plugins y cualquier otra cuentan juntas como «extension», sin su nombre |
| Uso del día | cuántas respuestas de Claude hubo |
| | tokens (entrada, salida, leídos y escritos en caché) por familia de modelo (Opus, Sonnet, Haiku, otro) |
| | cuántas veces se usó cada herramienta de Claude Code (las de un servidor MCP cuentan como «mcp» y las que no están en la lista, como «otra») |
| | cuántas veces se usaron skills: por su nombre solo las de la lista que enseña el aviso; las demás, como «otra». De serie la lista está vacía |
| | cuánto ocupaba el contexto al empezar cada conversación nueva, en tramos (menos de 20.000 tokens, 20.000-40.000, 40.000-60.000, 60.000-100.000, 100.000 o más) |
| Fallos del día | dónde (un módulo o pantalla propia de Scroll Builder; lo de una extensión o un plugin, como «extension», sin su nombre), de qué tipo (la clase del error, como TypeError; las que no están en la lista, «otro») y cuántas veces, con un tope de 100 por par y 20 pares al día. Sin mensaje, traza, línea, ruta, URL ni texto |
| Respuestas que no llegan | si fue Claude, Codex u otro motor, por qué (no arrancó, se cortó sin respuesta, tardó demasiado, el servicio estaba saturado, no está instalado, no has iniciado sesión o llegaste a tu límite de uso) y cuántas veces. Con los mismos topes que los fallos. Sin mensaje, traza, modelo ni texto |

La lista es cerrada: un evento, un campo o un valor que no esté en ella se rechaza o se cuenta
como «otro», sin guardar el valor.

## Qué no se manda nunca

De un fallo, ni su mensaje ni su traza, línea, ruta o URL. Tampoco lo que escribes o te contesta Claude; los nombres de tus proyectos, conversaciones, skills, plugins o
pantallas propias; rutas, claves, tu usuario o el nombre de tu equipo; nada que identifique tu cuenta de Anthropic u OpenAI (correo,
plan, claves), ni lo que hay dentro de tus sesiones de Claude Code o Codex. Tu IP no se guarda con
los datos.

## Cuándo y dónde

- Con la telemetría activada, los envíos van por HTTPS, aproximadamente cada 15 minutos si hay algo
  pendiente, al servidor que indica `telemetria_responsable.json`. El resumen de un día sale cuando
  el día ha terminado.
- Antes de decidir solo se apuntan **en tu equipo**, sin identificador, los pasos de la instalación,
  el primer chat y las actualizaciones, como mucho 30 días. Si dices que sí, se envían; si dices que
  no, se borran. El uso diario, los plugins y los fallos no se cuentan sin tu sí.
- El estado local está en `telemetria.json`, en la carpeta de datos, legible solo por tu usuario.
- Si la desactivas, el identificador que usaste se queda en ese fichero, solo en tu equipo y solo
  para que puedas pedir su borrado. No se envía nada con él; si vuelves a activarla se crea otro.
- Si cambia lo que se manda o para qué, se te vuelve a preguntar. Hasta que aceptes, lo nuevo no se
  cuenta; lo que ya habías aceptado, sí. Si contestas «No, gracias», se desactiva toda la telemetría.
- En la copia oficial, el encargado es Cloudflare, Inc. (EE. UU.). La base de datos está en la UE, pero
  el envío pasa por su red mundial y puede tratar datos (también la IP) fuera de la UE, incluido EE. UU.,
  con el Marco de Privacidad de Datos UE-EE. UU. y las cláusulas contractuales tipo
  ([acuerdo de tratamiento](https://www.cloudflare.com/cloudflare-customer-dpa/)).

## Para qué, base y plazo

Para detectar y arreglar fallos, ver qué te impide recibir respuesta, medir si Scroll Builder se instala y se actualiza sin ayuda, cuánta gente lo usa, si cada versión
mejora el uso y qué se usa más y cuánto pesa cada conversación, y para enseñar en cada plugin de la
Scroll Builder cuántas instalaciones lo tienen y cuántas le han dado su estrella (**esos totales son
públicos**). No se usa para publicidad, ni se
vende ni se cede, ni se junta con otros datos.

La base es tu consentimiento (RGPD art. 6.1.a). Los eventos se borran del servidor a los 12 meses;
los recuentos sin identificador pueden quedar más tiempo. Si tienes menos de 14 años, no la actives.

## Estrellas de los plugins

Van aparte de la telemetría, la tengas activada o no. Una estrella solo se envía si **tú la pulsas** en
un plugin público. Sin conexión, se guarda en tu equipo y se envía la próxima vez que abras «Plugins»
(igual al quitarla). Va por HTTPS al mismo servidor: qué plugin es (de los que vienen con Scroll Builder
o un repositorio público de GitHub), si la das o la quitas, y una marca al azar, distinta en cada
plugin, para no contarla dos veces y poder quitarla; no es el identificador de la telemetría ni sirve
para juntar tus estrellas.

Con la estrella no se guarda tu IP, tu usuario, la versión ni la fecha (como en cualquier conexión,
Cloudflare trata la IP para recibirla y proteger su servicio). Se publica solo el **total** de cada
plugin. Al abrir «Plugins» la app pide esos totales sin identificarte (interés legítimo en enseñar la
cifra y proteger el servicio, RGPD art. 6.1.f).

La base de la estrella es tu consentimiento (art. 6.1.a): lo das al pulsarla y lo retiras al quitarla.
La fila se borra cuando la retirada llega al servidor; las copias de recuperación del proveedor pueden
conservarla hasta 30 días. Si tienes menos de 14 años, no la des.

Responsable y encargado: los de esta página. «Borrar mis datos» no quita las estrellas: se quitan una a
una. No sabemos quién dio cada una (art. 11): tu marca está en `plugins/estrellas.json`, en tu equipo;
si borras ese fichero ya no sabremos cuál es la tuya. Para ejercer otros derechos, escríbenos indicando
la marca.

## Tus derechos

- **«Ver lo que enviaré»** enseña el JSON exacto del próximo envío; lo ya enviado queda a la vista.
- **«Borrar mis datos»** retira tu consentimiento y pide al servidor que borre todo lo de tu
  identificador (de todos, si desactivaste y volviste a activar). Cada uno se borra de tu equipo
  cuando el servidor lo confirma; si no responde, se reintenta. Desactivar no pide el borrado.
- Si en tu equipo no queda ningún identificador (nunca activaste, ya se borró o desactivaste con
  una versión anterior, que no lo guardaba), no se puede pedir el borrado y la app te lo dice. Los
  eventos se borran igualmente del servidor a los 12 meses.
- Puedes acceder, rectificar o limitar el tratamiento escribiendo al contacto de Scroll Builder, y
  reclamar ante la Agencia Española de Protección de Datos ([aepd.es](https://www.aepd.es)).

## Sin servidor configurado

Una copia de Scroll Builder con `telemetria_responsable.json` sin responsable o sin servidor no pregunta
ni envía nada, hagas lo que hagas en Ajustes.

Código: `src/bandeja/telemetria.py` (la lista cerrada es `EVENTOS`); pruebas:
`tests/test_telemetria.py`. Las otras conexiones de Scroll Builder (Anthropic y lo que actives) están en la [guía](guia.md#seguridad-y-privacidad).

## Llamada de voz

Nada de esto es telemetría: **no lo recibimos**. La llamada solo existe si pones **tu clave** de un proveedor
(Gemini Live, Qwen Omni u OpenRouter) en **Integraciones** y marcas, para cada uno, la casilla de sí que hay junto a la
clave. Sin ese sí no se conecta. Puedes quitarlo, o borrar la clave, en cualquier momento y desde cualquier
pestaña o aparato: no hay más llamadas y la que esté en marcha se corta. Cambiar la clave también la corta. Con Qwen y OpenRouter, que pasan por tu
equipo, no sale nada más y se cierra en menos de 1 s. Con Gemini la página habla directo con Google: pregunta a tu
equipo cada segundo y cuelga en 1 o 2 s; si no puede preguntarle, deja de enviar a los 4 s y después cuelga.
Lo que ya se haya enviado lo trata el proveedor según sus condiciones (tabla de abajo).

**Qué se envía al proveedor al llamar**, desde tu equipo y con tu clave: tu voz y todo lo que capte el
micrófono (también la de quien hable cerca: avísale antes), lo que dices y lo que te contesta, y el contexto
de la llamada: los nombres de tus proyectos y pantallas, tus preferencias de trato, los últimos mensajes de
la conversación desde la que llamas y lo que la voz consulte (tareas, cartas del Feed, conversaciones y
estado de la app). Puede incluir datos de otras personas, como nombres o correos.

| Proveedor | Dónde se procesa y qué hace con ello |
|---|---|
| Google (Gemini Live) | Puede procesarlo y guardarlo fuera de la UE, 55 días para detectar abusos. En el Espacio Económico Europeo, Suiza y Reino Unido exige facturación activada y no lo usa para mejorar sus productos. Fuera de esas zonas, con el plan gratuito sí lo usa y pueden leerlo revisores humanos. La voz puede buscar en Google |
| Alibaba Cloud (Qwen Omni) | Datos guardados en Singapur; el procesamiento puede hacerse en otros países, fuera de la UE. Declara que no los usa para entrenar; su aviso no dice cuánto tiempo los guarda |
| OpenRouter y la empresa del modelo que elijas | Fuera de la UE. Lo que guarda cada uno depende de sus condiciones y de los ajustes de privacidad de tu cuenta de OpenRouter |

El texto exacto de cada casilla, el que vale, es el que enseña la app.

**Qué queda en tu equipo:** la transcripción y lo que se hizo en cada llamada («Reuniones» → «Llamadas»). El
audio solo se guarda si lo activas (`[ext.llamada] guardar_audio`, apagado de serie) y se borra a los 30 días.

