# Scroll Builder <sup><code>Beta pública</code></sup>

[English](README.md) · **Español**

**Lleva tus proyectos desde un solo Feed: un juego, una campaña, un robot, una app.** Claude Code hace el
trabajo y te pregunta cuando te necesita. Tú decides lo que importa, desde el ordenador o el móvil. Cuenta
con las conversaciones que empiezas en Scroll Builder, no con las sesiones que abras en tu terminal.

*Attention is all you have.* (Tu atención es todo lo que tienes.)

**No hace falta estar delante del ordenador para llevar tus proyectos.** Puedes ir andando por la
montaña, dictar al móvil y decidir con un toque. El ordenador se queda encendido en casa
([qué hace falta](#lejos-de-la-mesa)).

[![Vídeo promocional: una lechuga dibujada a mano lleva cinco proyectos desde un solo Feed. Le dice a la IA que el jefe final de un juego es demasiado mono, aprueba el que da miedo, elige un póster, dice que sí a unas ruedas más grandes para un robot y despliega una app. «Attention is all you have.»](docs/img/promo.gif)](docs/img/promo.mp4)

<sub>Una ilustración, no la app. En inglés. [Verlo con sonido](docs/img/promo.mp4).</sub>

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

<sub>Linux, macOS o Windows con WSL2, con la sesión de Claude Code ya iniciada. Lee antes
[Antes de instalarlo](#antes-de-instalarlo).</sub>

⭐ Si te gusta la idea, [dale una estrella al repo](https://github.com/sergimassabates1/scrollbuilder): ayuda a que otras personas lo encuentren.

## Lejos de la mesa

<img src="docs/img/mountain.png" width="480" alt="Ilustración: la lechuga camina por un sendero de montaña leyendo el móvil, junto a una tienda de calcetines, un tomate y una zanahoria; en la cima espera un cohete">

<sub>Una ilustración. La app no te llama ni te lee nada en voz alta.</sub>

Lo que funciona hoy, y lo que se prepara una vez:

1. **Deja el ordenador encendido** y con conexión. Claude trabaja ahí, no en el móvil.
2. **Activa el acceso desde fuera** en **Ajustes → Acceso** (en inglés, **Settings → Acceso**). Para
   salir de casa usa Tailscale, instalado en el ordenador y en el móvil, o un túnel de Cloudflare con
   tu dominio. La dirección de prueba de Cloudflare puede tardar varios
   minutos en responder, se apaga al reiniciar la app y hay que volver a activarla en el ordenador. Todos dan HTTPS, que el navegador exige para usar el micrófono.
3. **Prepara el dictado.** Una de dos:
   - **En tu equipo** (gratis, el audio no sale de tus aparatos): el instalador te lo pregunta; si
     dijiste que no, [añádelo después](#instalar). La primera vez que dictas descarga un modelo de 490 MB; usa el procesador, unos 1,5 GB de memoria mientras dictas, y entiende español e inglés.
   - **Un servicio en la nube** con tu propia clave (Groq, OpenRouter, OpenAI u otro compatible). La
     app lo pregunta la primera vez que dictas. Tu audio va a ese servicio, que puede cobrarte.
4. **Habla y decide.** Toca el micrófono, habla y envía. Cuando Claude pregunte, toca una respuesta.

No te lee nada en voz alta: las respuestas se leen en la pantalla.

## Esto es una beta

- **Habrá cosas que se rompan.** Es una versión temprana.
- **Cambiará entre versiones**, a veces de forma que tendrás que hacer algo. Lee el
  [CHANGELOG](CHANGELOG.md) antes de actualizar.
- **Haz copia antes:** tus datos están en `~/.config/bandeja` y `~/.local/share/bandeja`.
- **Probado en Linux.** El instalador admite macOS y WSL2, pero ahí aún no está probado.
- **¿Lo has instalado?** [Cuenta en un minuto si funcionó o dónde te atascaste](https://github.com/sergimassabates1/scrollbuilder/issues/new?template=installed.yml) (es público y pide cuenta de GitHub).
- **¿Un fallo?** [Abre una incidencia](https://github.com/sergimassabates1/scrollbuilder/issues) (si es de seguridad: [SECURITY.md](SECURITY.md)).

## La app

[![Demo de Scroll Builder: conversaciones de tres proyectos en una sola lista, una pregunta contestada con un botón, un trabajo nuevo, el uso de Claude y el gasto en APIs, y la misma bandeja en el móvil](docs/img/demo.es.gif)](docs/img/demo.es.mp4)

<sub>Grabada sobre la interfaz real, con datos de ejemplo y un sustituto de Claude; las esperas están recortadas. [Verla en 1080p](docs/img/demo.es.mp4).</sub>

## Por qué

- **Una sola lista para todos tus proyectos**, agrupada en «Te necesita», «Trabajando» y «Terminado».
- **Contestas con botones** cuando Claude pregunta, sin escribir en una terminal.
- **Pones trabajo en marcha desde el navegador** en cualquiera de tus carpetas, en el ordenador o en
  el móvil (con el ordenador encendido).
- **Tu plan y tu gasto a la vista:** el uso de Claude de 5 horas y semanal, y el gasto del mes en APIs
  de imagen frente a los topes que pongas.
- **Tu equipo, tu sesión:** alojada por ti, con licencia MIT, y usando el Claude Code que instalaste.

![Scroll Builder en el ordenador, con una conversación abierta, y en el móvil, con una pregunta por contestar](docs/img/hero.png)

## Antes de instalarlo

> - **El inglés está a medias.** Las instalaciones nuevas nacen en inglés en las pantallas
>   principales (entrada, primer uso, Feed, Chat, En directo, Más, Objetivos y Reportes). La tarjeta
>   de datos de uso, los títulos automáticos de las conversaciones, otras pantallas, los mensajes del
>   instalador y la documentación detallada siguen en español.
> - Proyecto independiente. **No está afiliado con Anthropic**, ni respaldado ni mantenido por ella.
> - No incluye ni modifica Claude Code: lanza **el que tú instalaste**, con tu sesión, y no lee ni
>   guarda tus credenciales. **Una instalación por persona**; no compartas la cuenta.
> - **Revisa las condiciones de tu plan, sobre todo si es para trabajo**
>   ([legal y cumplimiento de Claude Code](https://code.claude.com/docs/en/legal-and-compliance),
>   [condiciones de consumo](https://www.anthropic.com/legal/consumer-terms)). Esto no es
>   asesoramiento legal.
> - Puede **gastar tu límite más deprisa que la terminal** (instrucciones añadidas, títulos
>   automáticos, varias conversaciones a la vez, reanudación automática).

## Para quién es

Para una persona que ya usa Claude Code y quiere encargarle trabajo, seguirlo y contestarle sin
estar delante de la terminal. Una instancia, una persona: no es un servicio de equipo ni alojado.

## Qué necesitas

- Linux, macOS o Windows con WSL2 (Windows a secas no está soportado).
- curl, git y [uv](https://docs.astral.sh/uv/) (el instalador ofrece instalar uv). Un Ubuntu de
  escritorio recién instalado no trae curl ni git: `sudo apt install curl git`.
- uv descarga Python (3.13 o posterior) si no lo tienes.
- [Claude Code](https://code.claude.com/docs/en/overview) con la sesión iniciada con tu cuenta.

## Instalar

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

Comprueba tu sistema, pregunta antes de instalar uv, instala Scroll Builder y ejecuta `scrollbuilder init`, que
pide usuario y contraseña (12 caracteres o más). Sin sudo. No instala Claude Code: si falta o no tiene
sesión, dice qué ejecutar. Repetirlo actualiza Scroll Builder sin tocar tu configuración. Las opciones van
detrás de `sh -s --`: `--voice`, `--no-voice`, `--dry-run`, `--uninstall`, `--help`.

**¿Prefieres leerlo antes?** Descárgalo, léelo y ejecútalo:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh -o scrollbuilder-install.sh
less scrollbuilder-install.sh
sh scrollbuilder-install.sh
```

**A mano, con uv:**

```bash
uv tool install git+https://github.com/sergimassabates1/scrollbuilder
claude auth login    # sáltalo si Claude Code ya tiene la sesión iniciada
scrollbuilder init
```

`scrollbuilder init` comprueba los requisitos, crea la configuración y tu usuario de la web, instala el
arranque automático (systemd de usuario en Linux y WSL2, launchd en macOS) y, si hay escritorio, abre
<http://127.0.0.1:8790>. Si la terminal no encuentra `bandeja`, ejecuta `uv tool update-shell` y abre
una nueva. `scrollbuilder doctor` dice qué falla y cómo arreglarlo.

Para añadir el dictado en tu equipo si instalaste con el script (unos 400 MB más, aparte del modelo):

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh -s -- --voice
```

A mano, con uv:

```bash
uv tool install "bandeja[voz] @ git+https://github.com/sergimassabates1/scrollbuilder"
```

En WSL2 el arranque automático necesita systemd: añade `[boot]` y `systemd=true` a `/etc/wsl.conf` y
ejecuta `wsl --shutdown` desde Windows. Sin él (o en un contenedor) queda instalado igual: arráncalo a
mano con `scrollbuilder serve`.

**Sobre el nombre:** la app es Scroll Builder, antes Bandeja. `scrollbuilder` y `bandeja` son la misma orden. El
paquete, el servicio y las carpetas siguen llamándose `bandeja`, así que las instalaciones que ya existen
siguen funcionando.

## Primer uso

Una instalación nueva abre **Chat** con la guía **Start here** (en español, **Empieza por aquí**):

1. **Pregunta algo sin proyecto.** Claude solo busca en la web y lee lo que adjuntes.
2. **Añade una carpeta desde la web** (**Add project…**, en español **Añadir proyecto…**). Propone tus repos git y admite otras
   carpetas. Claude puede leer y cambiar lo que haya dentro. No hace falta reiniciar.
3. **Conecta el móvil con un QR.** En **Ajustes → Acceso**, activa Tailscale (privado, solo tus
   equipos) o un túnel de Cloudflare, pulsa **Conectar un móvil** y escanea el código. Vale una vez y
   caduca a los 10 minutos. `scrollbuilder movil` lo enseña en la terminal (Linux).
4. **Conecta GitHub** (opcional, se puede saltar). Hace falta para publicar plugins y, cuando lo
   enciendas (ver [Seguridad](#seguridad-y-privacidad)), para que Claude suba código y abra PR. Comprueba cinco cosas y enseña la orden para lo que falte: git y
   [`gh`](https://cli.github.com) instalados, sesión iniciada (`gh auth login`), git capaz de subir
   (`gh auth setup-git`) y tu nombre y correo en git.

`scrollbuilder init` deja además encendidos el Feed de cartas, las integraciones y las imágenes.

## Qué hace y qué no

**Hace:** chats que enseñan en directo el trabajo de `claude -p` y lo reanudan si se corta; preguntas
con botones; tablero de tareas; adjuntos y visuales; avisos push; dictado por voz (opcional, en tu
equipo o con el proveedor que elijas); terminal web. Trae el Feed de cartas para lo que
espera tu decisión, Gmail, imágenes y un plugin de reuniones: transcribir necesita el extra `voz` y
grabar en el ordenador el audio de una llamada, Linux con PipeWire. Tus propias pestañas y trabajos
son extensiones opcionales. OpenCode puede llevar algunos tipos de tarea en vez de Claude.

**No hace:** sustituir a Claude Code (maneja el que tienes instalado), traer un modelo ni una
suscripción, atender a varias personas ni trabajar con tu equipo apagado o suspendido.

## Seguridad y privacidad

Léelo antes de instalar: **esta web deja que Claude ejecute órdenes en tu equipo.**

- **Local de serie.** El servidor escucha solo en `127.0.0.1`. Desde fuera se llega solo si activas
  el acceso remoto, que siempre pide contraseña. Una dirección de Cloudflare está en internet: usa una
  contraseña fuerte. Tras varios fallos, el login se bloquea 15 minutos.
- **Claude Code corre con el modo de permisos `auto`:** no se pide permiso para cada acción. Hay
  reglas que permiten y deniegan, y el clasificador de Claude Code decide el resto. De serie, una
  sesión en un proyecto puede leer ficheros, editar en tus carpetas de proyecto, en la carpeta de
  datos y en `/tmp`, hacer commits y pasar los tests con `uv run pytest` (que ejecuta código del
  proyecto) sin preguntar. Casi todas las demás órdenes, como ejecutar un script, las decide el
  clasificador de Claude Code. **Subir, abrir y
  fusionar PR viene apagado en una instalación nueva.** Las reglas hacen lo que pueden, **no son
  una caja de arena**: es como dejar a Claude Code trabajando solo con tu usuario. En la configuración,
  `permission_mode` admite `acceptEdits` o `dontAsk`; no hay `bypassPermissions`.
- **Una sesión puede leer ficheros de tu equipo**, no solo los de tus proyectos. La web deniega a las
  sesiones su propio login, sus claves y su carpeta de secretos, pero esa protección es **de mejor
  esfuerzo**: un programa que la sesión ejecute podría leerlos igual. No la instales junto a datos que
  no puedas permitirte que se filtren.
- **GitHub está apagado hasta que lo enciendas.** `scrollbuilder init` escribe esta línea en
  `config.toml`:

  ```toml
  git = { push = false, pr = false, merge = false }
  ```

  Para permitir algo, cámbialo a `true` **en esa línea** y reinicia la web: `push` es `git push`,
  `pr` es crear y comentar PR y `merge` es `gh pr merge` (necesita `pr`). No añadas además una tabla
  `[git]`: la configuración no cargaría. Un proyecto puede tener sus propios valores en
  `[proyectos.<id>.git]`. Con `push = true` Claude puede subir **también a `main`**, sin preguntar: la
  web no distingue ramas, así que protege esa rama en el remoto. El push forzado se deniega siempre.
  **¿Instalaste antes de este cambio?** Si tu `config.toml` no tiene esa línea ni una tabla `[git]`,
  las tres están **encendidas**: añade la línea encima de la primera que empiece por `[`.
- **QR del móvil.** Es una llave de un solo uso a tu cuenta: no lo compartas. La sesión que abre
  dura 30 días y no se puede cerrar a distancia; si pierdes el móvil, ejecuta otra vez
  `scrollbuilder usuario <nombre>` y reinicia la web: se cierran todas.
- **Terminal web.** Tras el login, **Más → Terminal** (en inglés, **More → Terminal**) es una shell
  de tu equipo. Por el túnel de
  Cloudflare se rechaza. Para quitarla: `terminal = false` en la configuración.
- **Tus credenciales de Claude** no se leen ni se guardan: la web lanza el comando `claude`.
- **Telemetría apagada salvo que digas que sí.** Si lo dices, manda un identificador aleatorio, las
  versiones de Scroll Builder, del sistema y de Python, cómo salió cada paso de la instalación, los
  minutos desde que instalaste hasta tu primer chat respondido, las actualizaciones y recuentos
  diarios: que estuvo en marcha, pantallas abiertas, respuestas de Claude, tokens por familia de
  modelo, herramientas usadas, skills de una lista (de serie, ninguna) y lo grande que era el
  contexto al empezar una conversación, y qué plugins de los que vienen con Scroll Builder tienes
  instalados o en favoritos (los totales son públicos). Nunca lo que escribes o contesta Claude, nombres de proyectos, rutas,
  claves ni usuarios. El servidor no guarda tu IP. En Ajustes ves el envío exacto y puedes borrar tus
  datos; ahí y en [docs/privacidad.md](docs/privacidad.md) está quién responde de ellos.
- **Otras conexiones.** Claude Code habla con Anthropic. La web sirve sus propias
  tipografías. Lo que actives (voz en la nube, Gmail, imágenes, OpenCode, acceso remoto, avisos push, copia
  en git) manda datos al servicio correspondiente.

¿Has encontrado un fallo de seguridad? Mira [SECURITY.md](SECURITY.md).

## Dónde están la configuración y los datos

| Qué | Dónde |
|---|---|
| Configuración | `~/.config/bandeja/config.toml` (o `$BANDEJA_CONFIG`) |
| Usuario de la web (contraseña cifrada con hash) y claves | `~/.config/bandeja/` |
| Tablero, adjuntos y visuales | `~/.local/share/bandeja/` |
| Registros de cada ejecución | `~/.local/state/bandeja/` |

Claude Code guarda su historial de sesiones donde siempre.

## Actualizar

Vuelve a ejecutar el instalador. Pasa a la última versión publicada y reinicia el servicio:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

`uv tool upgrade bandeja` no basta: el instalador deja fijada una etiqueta de versión y `upgrade` no sale
de ella. Sin arranque automático, reinicia `scrollbuilder serve` a mano.

Qué cambió: [CHANGELOG.md](CHANGELOG.md). Si has tocado el código, sigue [ACTUALIZAR.md](ACTUALIZAR.md).

## Desinstalar

Si activaste el acceso remoto, apágalo antes en Ajustes. Después:

```bash
# Linux y WSL2
systemctl --user disable --now bandeja
rm ~/.config/systemd/user/bandeja.service
systemctl --user daemon-reload
# macOS
launchctl bootout gui/$(id -u)/com.bandeja.serve
rm ~/Library/LaunchAgents/com.bandeja.serve.plist
# en los dos
uv tool uninstall bandeja
```

Tu configuración y tus datos se quedan en las carpetas de arriba; bórralos tú si no los quieres.

## Más documentación

[Primer uso, proyectos y móvil](docs/primer-uso.md) ·
[Instalación](docs/instalacion.md) · [Configuración y terminal](docs/configuracion.md) ·
[Plugins y extensiones](docs/extensiones.md) · [El Feed](docs/mazo.md) · [Voz y reuniones](docs/voz-y-reunion.md) ·
[Demos de tus proyectos](docs/demos.md) · [Reportes y objetivos](docs/reportes-y-objetivos.md) ·
[Integraciones y OpenCode](docs/integraciones.md) · [Entrar con tu cuenta](docs/cuentas.md) · [Telemetría](docs/privacidad.md)

## Desarrollo

```bash
git clone https://github.com/sergimassabates1/scrollbuilder && cd scrollbuilder
uv sync
uv run pytest -q
```

Los tests usan un `claude` falso y no gastan cuota. Ver [CONTRIBUTING.md](CONTRIBUTING.md).

## Licencia

[MIT](LICENSE). Sin garantía. Código, fuentes, dependencias y modelos de terceros:
[TERCEROS.md](TERCEROS.md).
