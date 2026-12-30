# Scroll Builder <sup><code>Beta pública</code></sup>

[English](README.md) · **Español**

**Todos tus proyectos en un solo Feed.**

Tienes un juego, una campaña y una app en marcha, con la IA trabajando en todo a la vez. Una lleva
media hora parada, esperando tu «sí». Solo te enteras si abres los chats uno a uno.

Scroll Builder junta esas preguntas en un solo Feed. Claude Code hace el trabajo y te pregunta cuando
te necesita. Contestas con un toque, desde el ordenador o el móvil, y dedicas tu tiempo a lo que pide
tu criterio y tu creatividad.

[<img src="docs/img/promo.gif" width="360" alt="Vídeo, en inglés: «Make the big calls. Skip the noise.» (decide lo importante, sáltate el ruido). Un móvil enseña tres decisiones, de una panadería, unas cabañas y un pódcast. Cada una se contesta con un toque y Claude sigue. «Your attention matters. Get it free. scrollbuilder.dev»">](docs/img/promo.mp4)

<sub>Es una ilustración con empresas inventadas, no la app. [Verlo con sonido](docs/img/promo.mp4).</sub>

## Instalar

Necesitas Linux, macOS o Windows con WSL2, `curl` y tu propia cuenta de Claude (plan de pago o API) ([detalles](docs/guia.md#qué-necesitas)).
Si faltan `git` o [Claude Code](https://code.claude.com/docs/en/overview), el instalador se ofrece a ponerlos y espera a que inicies sesión. Lee antes [Seguridad y privacidad](#seguridad-y-privacidad).

**En Windows o Mac, con doble clic:** [baja el instalador](https://github.com/sergimassabates1/scrollbuilder/releases/latest)
([qué esperar](docs/instalacion.md#descargables-para-windows-y-mac)). O con un comando:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

Te pide usuario y contraseña y abre la app, que se ofrece a encontrar tus proyectos y, con Claude, a
proponerte objetivos para uno. ¿Prefieres leer antes el script, o instalarla a mano?
[Aquí está cómo](docs/guia.md#instalar). Para usarla desde el móvil, tu ordenador se queda encendido
en casa y [activas el acceso remoto](docs/guia.md#lejos-de-la-mesa).

[![La app: conversaciones de tres proyectos en una sola lista, una pregunta contestada con un botón, un trabajo nuevo y la misma lista en el móvil](docs/img/demo.es.gif)](docs/img/demo.es.mp4)

<sub>La app real, con datos de ejemplo y un sustituto de Claude; las esperas están recortadas.</sub>

## Llamada de voz (opcional)

Puedes hablar con la app para encargar trabajo y contestar lo que te pregunta. Viene apagada y usa
**tu clave** de Gemini, Qwen u OpenRouter (este en alfa), que te cobra el proveedor. Con Gemini, en el
Espacio Económico Europeo, Suiza y Reino Unido hace falta la facturación activada en el proyecto de la clave.

1. Añade `"bandeja.llamada_ext:extension"` a `extensiones` en `~/.config/bandeja/config.toml` y reinicia.
2. En **Integraciones**, pega la clave, marca la casilla de sí y guarda.
3. En el **Feed**, elige el proveedor en el selector junto a **Llamar** (sale Gemini de serie) y púlsalo.

**Qué sale de tu equipo:** al llamar, al proveedor que elijas van tu voz y todo lo que capte el
micrófono, y el contexto de la llamada (nombres de proyectos, mensajes recientes de la conversación,
tareas y cartas que consulte la voz). Puede incluir datos de otras personas. Sin tu sí no se envía
nada, y Scroll Builder no guarda el audio salvo que lo actives. Si quitas el sí o borras la clave, la
llamada en marcha deja de enviar y se corta: en menos de 1 s con Qwen u OpenRouter, y en 1 o 2 s con
Gemini. Si la página de Gemini no puede hablar con tu equipo, deja de enviar a los 4 s. [Pasos](docs/voz-y-reunion.md#llamada-hablar-con-scroll-builder) ·
[qué hace cada proveedor con ello](docs/privacidad.md#llamada-de-voz)

## Seguridad y privacidad

- **Claude puede ejecutar órdenes en tu ordenador sin preguntarte cada vez**, y leer ficheros de fuera
  de tus proyectos. Hay reglas, pero **no es una caja de arena**: no la instales junto a datos que no
  puedas permitirte que se filtren.
- **Solo se abre en tu ordenador** hasta que actives el acceso remoto o vincules tu cuenta. Desde fuera pide tu contraseña o, si la vinculaste, tu cuenta.
- **Subir código y abrir PR vienen apagados** en una instalación nueva, y la telemetría también salvo
  que digas que sí (incluye cuántas veces falla cada parte y el tipo de error, nunca el mensaje).
- **Con «Abrir PRs» encendido, Claude no sube código directo a la rama principal:** lo sube a una rama
  y abre un PR. Si un proyecto no usa PRs, apágalo en **Ajustes → Por proyecto**. Es una guarda contra
  despistes en las sesiones de Claude (Codex y OpenCode van sin ella).

Lee [las notas completas](docs/guia.md#seguridad-y-privacidad) antes de instalar.

## Antes de empezar

- **Es una beta:** habrá cosas que se rompan. Probada en Linux. En macOS el paquete se instala y arranca en una prueba automática, pero nadie la ha usado aún en el día a día; Windows, solo en equipos de GitHub.
- **Gasta tu plan de Claude**, y puede agotar su límite más deprisa que la terminal.
  [Revisa sus condiciones](docs/guia.md#tu-cuenta-y-tu-plan-de-claude), sobre todo para trabajo.
- En planes con **ventana de 5 horas**, otros usuarios miden en pruebas controladas que el modo sin
  terminal (`claude -p`, el que usa esta app) la llena entre **1,5 y 2,5 veces más deprisa** que la
  terminal con los mismos tokens
  ([claude-code#97074](https://github.com/anthropics/claude-code/issues/97074), abierto; Anthropic no lo
  ha confirmado y sobre el límite semanal los resultados se contradicen). No lo hemos medido nosotros.
- **Una persona, una instalación.** Solo salen los chats que empiezas desde Scroll Builder.
- **No está afiliada con Anthropic**, ni respaldada ni mantenida por ella.

[Cuéntanos en un minuto si te ha funcionado](https://github.com/sergimassabates1/scrollbuilder/issues/new?template=installed.yml) ·
[Avisa de un fallo](https://github.com/sergimassabates1/scrollbuilder/issues) · ⭐ [Dale una estrella](https://github.com/sergimassabates1/scrollbuilder) si te gusta la idea

## Hazla tuya con plugins

Tu trabajo no es como el de los demás, así que la app se puede cambiar. Un plugin añade una pantalla,
enseña a Claude a hacer una tarea o convierte la app entera en tu herramienta, con su menú y sus colores.

- **Usa uno hecho:** llevar tus cuentas, encontrar competidores, preparar las publicaciones de una marca
  o llevar un negocio pequeño con sus citas, clientes y caja.
- **Crea o cambia el tuyo:** ve a **Más → Plugins → Crear uno** y descríbeselo a Claude con tus palabras.
  No hace falta saber programar.
- **Compártelo,** o quédatelo para ti.

Nadie revisa los plugins de otras personas: mira qué piden antes de instalarlos.
[Cómo funcionan](docs/extensiones.md).

---

[Guía](docs/guia.md) · [Actualizar](docs/guia.md#actualizar) · [Desinstalar](docs/guia.md#desinstalar) ·
[Cambios](CHANGELOG.md) · [Contribuir](CONTRIBUTING.md) · [Seguridad](SECURITY.md) ·
[Licencia MIT](LICENSE) · [Terceros](TERCEROS.md)

<sub>Más guías: [primer uso](docs/primer-uso.md) · [instalación](docs/instalacion.md) ·
[configuración](docs/configuracion.md) · [Feed](docs/mazo.md) · [demos](docs/demos.md) ·
[reportes y objetivos](docs/reportes-y-objetivos.md) · [voz y reuniones](docs/voz-y-reunion.md) ·
[integraciones](docs/integraciones.md) · [cuentas](docs/cuentas.md) · [telemetría](docs/privacidad.md)</sub>
