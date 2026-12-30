# Guía de Scroll Builder

[← README](../README.es.md) · [English](guide.md)

Todo lo que no cabe en el README.

## Lejos de la mesa

Lo que funciona hoy, y lo que se prepara una vez:

1. **Deja el ordenador encendido** y con conexión. Claude trabaja ahí, no en el móvil.
2. **Activa el acceso desde fuera** en **Ajustes → Acceso** (en inglés, **Settings → Access**). Para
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

## Primer uso

Una instalación nueva, sin proyectos ni conversaciones, enseña primero la **bienvenida**: busca tus
proyectos sola, analiza el que elijas (antes te dice qué va a enviar a Claude) y propone tres
objetivos. Se puede saltar; para volver a verla, añade `?bienvenida` a la dirección
([detalles](primer-uso.md#la-bienvenida)). Después, **Chat** enseña la guía **Start here** (en español,
**Empieza por aquí**):

1. **Pregunta algo sin proyecto.** Claude solo busca en la web y lee lo que adjuntes. También puede
   [crear un proyecto](#crear-un-proyecto-desde-un-chat) si se lo pides. Como cualquier chat, además
   te dice qué hay en el Feed, te enseña una tarjeta y crea tareas; desde que mira el Feed o una
   tarea, ese chat ya no busca en la web (abre otro para buscar).
2. **Añade una carpeta desde la web** (desde la guía, o con **Ver más → Añadir una carpeta** sobre la caja del chat; **+** crea un proyecto contándolo). Propone tus repos git y admite otras
   carpetas. Claude puede leer y cambiar lo que haya dentro. No hace falta reiniciar.
3. **Conecta el móvil con un QR.** En **Ajustes → Acceso**, activa Tailscale (privado, solo tus
   equipos) o un túnel de Cloudflare, pulsa **Conectar un móvil** y escanea el código. Vale una vez y
   caduca a los 10 minutos. `scrollbuilder movil` lo enseña en la terminal (Linux).
4. **Conecta GitHub** (opcional, se puede saltar). Hace falta para publicar plugins y, cuando lo
   enciendas (ver [Seguridad](#seguridad-y-privacidad)), para que Claude suba código y abra PR. Comprueba cinco cosas y enseña la orden para lo que falte: git y
   [`gh`](https://cli.github.com) instalados, sesión iniciada (`gh auth login`), git capaz de subir
   (`gh auth setup-git`) y tu nombre y correo en git.

`scrollbuilder init` deja además encendidos el Feed de cartas, las integraciones y las imágenes.

### Crear un proyecto desde un chat

En cualquier conversación con Claude, con proyecto o sin él, pídelo con tus palabras: «crea un proyecto
Club de Lectura que haga una web para apuntarse, con el 10 % de la semana». Con el nombre y lo que quieres
basta; el repo de GitHub (uno que ya exista) y el límite son opcionales.

- **Qué hace:** crea la carpeta junto a las de tus otros proyectos (o clona ahí el repo), pone el límite,
  empieza la primera conversación con tu encargo y te deja una tarjeta con **Abrir conversación**.
- **Cuándo pregunta antes:** si es un chat sin proyecto y en él se han leído webs, archivos o tareas. Lo
  leído podría pedir el proyecto por ti, así que ves el encargo entero y no se crea nada hasta que pulsas
  **Crear proyecto**. En un proyecto no pregunta: ahí Claude ya puede trabajar en tu equipo.
- **Cuándo no puede:** en las tareas automáticas, con Codex u OpenCode y en los proyectos con «Solo la
  carpeta del proyecto». Si pides un límite y aún no hay uso con que calcularlo (hace falta haber gastado un
  10 % de esta semana o de la anterior), te lo dice y no crea nada.

### Quitar o recuperar un proyecto desde un chat

Pídelo igual: «quita el proyecto Club de Lectura» o «recupera Club de Lectura». Sale **siempre** una tarjeta,
también dentro de un proyecto, con su nombre y su carpeta: no se hace nada hasta que pulsas **Quitar proyecto**
o **Recuperar proyecto**. Su carpeta, sus chats y sus tareas no se borran.

No se puede quitar el proyecto de la propia conversación (pídelo desde otro chat o hazlo en
**Ajustes → Por proyecto**) ni uno con conversaciones trabajando. Tampoco está en las tareas automáticas,
con Codex u OpenCode ni en los proyectos con «Solo la carpeta del proyecto».

## Qué necesitas

- Linux, macOS o Windows con WSL2 (Windows a secas no está soportado).
- curl. Un Ubuntu de escritorio recién instalado no lo trae: `sudo apt install curl`.
- git, [uv](https://docs.astral.sh/uv/) y [Claude Code](https://code.claude.com/docs/en/overview). Si faltan,
  el instalador se ofrece a ponerlos (hace falta terminal).
- uv descarga Python (3.13 o posterior) si no lo tienes.
- Tu propia cuenta de Claude: un plan de pago o una cuenta de API.

## Tu cuenta y tu plan de Claude

- Scroll Builder no incluye ni modifica Claude Code. Lanza el que hay en tu equipo (puesto por ti, o por el
  instalador oficial de Anthropic si dices que sí al instalar), con tu sesión, y no lee ni guarda tus
  credenciales. **Una instalación por persona**; no compartas la cuenta.
- **Revisa las condiciones de tu plan, sobre todo si es para trabajo**
  ([legal y cumplimiento de Claude Code](https://code.claude.com/docs/en/legal-and-compliance),
  [condiciones de consumo](https://www.anthropic.com/legal/consumer-terms)). Esto no es asesoramiento legal.
- **Anthropic puede cambiar sus condiciones y limitar o suspender tu cuenta sin avisar.**
- **También vale tu clave de API.** Scroll Builder no cambia cómo entra Claude Code. Con `ANTHROPIC_API_KEY`
  definida, Claude Code la usa y **pagas por token**, también en los títulos y el trabajo automático. El
  servicio de fondo no hereda las variables de tu terminal: mira [configuración](configuracion.md).
- Puede **gastar tu límite más deprisa que la terminal** (instrucciones añadidas, títulos automáticos,
  varias conversaciones a la vez, reanudación automática).

## Instalar

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

Comprueba tu sistema, pregunta antes de instalar uv, instala Scroll Builder y ejecuta `scrollbuilder init`, que
pide usuario y contraseña (12 caracteres o más). Si faltan git o Claude Code, se ofrece a instalarlos y pregunta antes (sudo solo para git;
Claude Code con el instalador oficial de Anthropic, sin modificar); la sesión la inicias tú en la página de
Anthropic. Sin terminal o con --no-interactive no instala ninguno y dice qué ejecutar. Repetirlo actualiza Scroll Builder sin tocar tu configuración. Las opciones van
detrás de `sh -s --`: `--voice`, `--no-voice`, `--dry-run`, `--uninstall`, `--help`.

**¿Empezaste en el móvil?** En `https://scrollbuilder.dev/start/` (con la versión nueva publicada) eliges usuario,
idioma y preferencia de IA (Claude, Gemini o Codex), sin proyectos, GitHub ni Tailscale. Al terminar entras directo en la app de tu cuenta,
con ordenador o sin él. Si prefieres instalar ya en un ordenador, usa su opción de enlace para el ordenador: abre
`/start/#pc=CÓDIGO` con esta orden con `--setup=CÓDIGO`, que trae el usuario y el idioma y no crea proyectos.
Nunca lleva una contraseña. Los enlaces antiguos que guardaban proyectos los ofrecen solo si los confirmas.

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
<http://127.0.0.1:8790> (si otro programa usa ese puerto, en el siguiente libre: `init` te lo dice). Si la terminal no encuentra `bandeja`, ejecuta `uv tool update-shell` y abre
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

WSL2 apaga la distro segundos después de cerrar su última ventana, aunque haya servicios de systemd.
`scrollbuilder init` la mantiene encendida dejando abierto un proceso `wsl.exe` mientras Scroll Builder
está en marcha (`bandeja-wsl.service`), así que puedes cerrar la ventana de Ubuntu. Si lo instalaste
antes de esto, ejecuta `scrollbuilder init` otra vez. Después de reiniciar Windows (o de
`wsl --shutdown`), abre Ubuntu una vez: nada lo arranca por ti. Un PC en reposo tampoco contesta. Para
que WSL se apague, para la app: `systemctl --user stop bandeja`. Si `scrollbuilder doctor` dice que no
puede mantenerla encendida, deja la ventana abierta (se puede minimizar).

**Sobre el nombre:** la app es Scroll Builder, antes Bandeja. `scrollbuilder` y `bandeja` son la misma orden. El
paquete, el servicio y las carpetas siguen llamándose `bandeja`, así que las instalaciones que ya existen
siguen funcionando.

## Qué hace y qué no

**Hace:** chats que enseñan en directo el trabajo de `claude -p` y lo reanudan si se corta; preguntas
con botones; tablero de tareas, con una limpieza que propone qué sobra (tú decides); adjuntos y visuales; avisos push; dictado por voz (opcional, en tu
equipo o con el proveedor que elijas); terminal web. En Ajustes › «Comprobaciones» pruebas en tu
ordenador, sin GitHub, que un proyecto sigue funcionando; si está en GitHub, debajo ves, sin poder tocar nada, las ejecuciones de GitHub Actions de cada proyecto y sus runners propios (con `gh` y tu
sesión de GitHub). Trae el Feed de cartas para lo que
espera tu decisión, Gmail, imágenes y un plugin de reuniones: transcribir necesita el extra `voz` y
grabar en el ordenador el audio de una llamada, Linux con PipeWire. Tus propias pestañas y trabajos
son extensiones opcionales. OpenCode puede llevar algunos tipos de tarea en vez de Claude.

Si enciendes el **Asesor** (Ajustes › «Asesor», apagado de serie), tienes una conversación fija a la que
preguntar cómo va todo y qué conviene hacer. Recibe en cada mensaje tus proyectos, objetivos, tareas,
lo que espera respuesta, el reparto y lo gastado; propone repartir la semana, cambiar la prioridad de una
tarea o poner foco en un objetivo, y solo se aplica si lo aceptas. No tiene herramientas que cambien
nada ni acceso a internet. Cada mensaje gasta tu suscripción (se ve en «Consumo»); también puede
escribirte solo, como mucho una vez cada siete días, si lo enciendes.

**Tarjeta gráfica:** con una (Linux; AMD o NVIDIA), `bandeja gpu usar --gb <GB> -- <orden>` pone turno
a los trabajos que la usan: de uno en uno, sin arrancar si no cabe en memoria, y el turno se libera si el
proceso muere. `bandeja gpu estado` dice quién la tiene. Es un turno por equipo, también con varias
tarjetas (cuenta la de más memoria), y solo lo respeta lo que pasa por la orden. El turno se suelta al acabar la orden, aunque deje procesos
en segundo plano. Si hay NVIDIA y `nvidia-smi` no contesta, se espera: no arranca a ciegas.

**Tareas atascadas:** «En directo» enseña las que no van a avanzar solas (sin nadie detrás, fallidas,
bloqueadas por algo cancelado, respondidas y paradas), con el motivo y, casi siempre, un botón. Con las
tareas automáticas encendidas, una sin nadie detrás vuelve sola a la cola (tras 24 h sin señales; 2 h si
su conversación está aquí, ya acabó y la tarea no lleva un latido de las últimas 24 h). Con una
conversación suya en marcha o en cola no se toca.

**No hace:** sustituir a Claude Code (maneja el que tienes instalado), traer un modelo ni una
suscripción, atender a varias personas ni trabajar con tu equipo apagado o suspendido.

## Seguridad y privacidad

Léelo antes de instalar: **esta web deja que Claude ejecute órdenes en tu equipo.**

- **Local de serie.** El servidor escucha solo en `127.0.0.1`. Desde fuera se llega solo si activas
  el acceso remoto o vinculas tu cuenta, y entonces pide tu contraseña o, si la vinculaste, tu cuenta: protege
  esa cuenta con la verificación en dos pasos. Una dirección de Cloudflare está en internet: usa una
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
- **Sin ese ajuste, una sesión puede leer ficheros de tu equipo**, no solo los de tus proyectos. La web deniega a las
  sesiones su propio login, sus claves y su carpeta de secretos, pero esa protección es **de mejor
  esfuerzo**: un programa que la sesión ejecute podría leerlos igual. No la instales junto a datos que
  no puedas permitirte que se filtren.
- **Puedes dejar a Claude ver solo la carpeta del proyecto.** En **Ajustes → Solo la carpeta del
  proyecto → Encendido** (apagado de serie, vale para todos los proyectos y desde la siguiente respuesta).
  - **Qué cierra:** Claude lee, crea y edita ficheros solo en la carpeta del proyecto y lee lo que
    adjuntes (los adjuntos de todos los chats). No tiene terminal, así que no ejecuta programas ni
    git. Lo que no está permitido se deniega, sin preguntar. No se cargan tus ajustes de Claude Code
    ni los del repo, ni ganchos, ni otros conectores (MCP) o plugins. No puede escribir en `.git`.
  - **Qué pierdes:** pasar tests o arrancar la app, subir a GitHub, mover tareas del tablero,
    subagentes y skills. Las tareas automáticas no arrancan, se revisan ni se reanudan («En directo»
    dice por qué). Codex y OpenCode no contestan en ningún chat, tampoco en los chats sin proyecto.
    Si la carpeta del proyecto es tu carpeta personal entera (o la contiene), no se lanza nada.
  - **Qué no cierra:** los chats sin proyecto con Claude siguen como estaban (web, adjuntos y
    [crear un proyecto](#crear-un-proyecto-desde-un-chat) si lo pides).
    Claude Code mantiene legibles algunos ficheros suyos (skills, plugins, agentes y notas de tu carpeta de Claude). Claude sigue buscando y abriendo páginas web, y lo que lee de la carpeta viaja
    a Anthropic como en cualquier chat. Los ficheros que escriba en la carpeta, si luego los ejecutas
    tú, corren con tus permisos. Lo que ya está en una conversación sigue en ella. Una respuesta que
    ya está en marcha acaba como empezó. No es una caja del sistema operativo: son los permisos de
    Claude Code.
  - **Probado en Linux y en macOS 15 (Mac Intel)**, con Claude Code 2.1.358. En Linux, con una sesión
    real (`uv run python tests/real_solo_carpeta.py` la repite con tu cuenta); en Mac, con el mismo
    programa y un guion en lugar del modelo (`uv run python tests/medir_solo_carpeta_sin_sesion.py`,
    sin cuenta ni gasto).
- **GitHub está apagado hasta que lo enciendas.** `scrollbuilder init` escribe esta línea en
  `config.toml`:

  ```toml
  git = { push = false, pr = false, merge = false }
  ```

  Para permitir algo, cámbialo a `true` **en esa línea** y reinicia la web: `push` es `git push`,
  `pr` es crear y comentar PR y `merge` es `gh pr merge` (necesita `pr`). No añadas además una tabla
  `[git]`: la configuración no cargaría. Un proyecto puede tener sus propios valores en
  `[proyectos.<id>.git]`. El push forzado se deniega siempre. Con `pr = true`, además, las sesiones de
  Claude no suben **código directo a la rama principal** (`main`, `master` o la que marque el remoto);
  la documentación sí pasa. Si un proyecto no usa PRs, ponle `pr = false` (o apaga «Abrir PRs» en
  Ajustes → Por proyecto) y subirá a `main` como antes. Es una guarda contra despistes, no una caja
  fuerte: protege también la rama en el remoto. Si la guarda falla, Claude no sube nada hasta que se
  arregle. **Codex y OpenCode van sin esta guarda.**
  **¿Instalaste antes de este cambio?** Si tu `config.toml` no tiene esa línea ni una tabla `[git]`,
  las tres están **encendidas**: añade la línea encima de la primera que empiece por `[`.
  También puedes cambiarlo por proyecto, sin reiniciar, en **Ajustes → Por proyecto**. Con Codex no
  se sube ni se fusiona nada (corre sin red); con OpenCode solo se compara el texto de la orden, así
  que un script o un alias se salta el permiso (y con OpenCode V2 no está comprobado que se aplique).
- **QR del móvil.** Es una llave de un solo uso a tu cuenta: no lo compartas. La sesión que abre
  dura 30 días y no se puede cerrar a distancia; si pierdes el móvil, ejecuta otra vez
  `scrollbuilder usuario <nombre>` y reinicia la web: se cierran todas.
- **Terminal web.** Tras el login, **Más → Terminal** (en inglés, **More → Terminal**) es una shell
  de tu equipo. Por el túnel de
  Cloudflare se rechaza. Para quitarla: `terminal = false` en la configuración.
- **Tus credenciales de Claude** no se leen ni se guardan: la web lanza el comando `claude`.
- **La bienvenida.** Al abrirse mira, solo en tu ordenador, tus carpetas con git y el historial de Claude Code y Codex. Abre esos ficheros solo para sacar la carpeta de trabajo y la fecha: lo que hablaste no se guarda ni se envía a nadie. Al analizar un proyecto, envía a Anthropic (Claude), con tu cuenta, su nombre, el README, los ficheros de descripción (como `package.json`), los asuntos y fechas de los últimos commits, nombres de ficheros, trozos de algunos ficheros de código y los objetivos que ya aceptaste. No incluye `.env` ni ficheros con pinta de guardar claves y, si usas git, tampoco lo que git ignora; intenta tachar claves y correos, pero puede fallar. Se aplican las condiciones y los ajustes de privacidad de tu cuenta de Claude, y gasta de tu plan.
- **Recuento de tokens.** `scrollbuilder coste` lee los registros que Claude Code guarda en tu equipo
  (`~/.claude/projects`), que contienen tus conversaciones. Saca solo los datos técnicos que hacen
  falta para contar: recuentos, modelo, hora, ids de mensaje y de conversación, origen y carpeta del
  proyecto. Lo que escribisteis no se guarda, no se enseña y no se envía.
- **Leer cuánta cuota queda gasta un poco.** El dato llega solo cuando Claude trabaja. Si tiene más de 15 minutos y
  tienes la web a la vista (o las tareas automáticas lo necesitan), Scroll Builder lanza `claude -p --model haiku` con
  la frase «Responde solo: ok», sin herramientas, sin MCP y sin guardar la conversación (Claude Code añade sus propias
  instrucciones y tu configuración global, como en cualquier llamada). Como mucho una vez cada 15 minutos. Sale de tu
  suscripción. Con `ANTHROPIC_API_KEY` no se lanza.
  Se apaga con `leer_cuota = false` en `config.toml` (reinicia después; no hay interruptor en Ajustes). Apagada, el
  dato solo llega cuando Claude trabaja y caduca a los 15 minutos: sin uno reciente los frenos por cuota no pueden
  comprobarse y las tareas automáticas **no arrancan** (lo dicen «En directo» y la ficha). «Parar lo que está en
  marcha al llegar al límite» tampoco actúa con el dato caducado, y lo que se pausó por el límite no sigue solo
  hasta que haya un dato nuevo. En la práctica, solo
  arrancan en los 15 minutos siguientes a que Claude haya trabajado. Lo demás que mira la cuota (limpieza, asesor,
  resúmenes) sigue como si quedara.
- **En qué se va la suscripción.** La vista «Consumo» (en «Más») reparte la cuota de la semana por modelo, proyecto,
  tipo de tarea y tarea, con los mismos recuentos. `scrollbuilder consumo informe` deja una página y un CSV de la
  semana en la carpeta `consumo` de tus datos. El informe de cada lunes viene apagado (`informe_semanal = true` en
  `[ext.consumo]`). Si ya la tenías instalada, añade `"bandeja.consumo_ext:extension"` a `extensiones`.
- **Cuánto trabaja Claude sin preguntarte.** La vista «Autonomía» (en «Más») cuenta las ejecuciones con alguna acción
  bloqueada, las preguntas que te llegan al día y lo que más se bloquea, y lo compara con la semana anterior. No gasta
  suscripción. Si ya lo tenías instalado, añade `"bandeja.autonomia_ext:extension"` a `extensiones`.
- **Telemetría apagada salvo que digas que sí.** Si lo dices, manda un identificador aleatorio, las
  versiones de Scroll Builder, del sistema y de Python, cómo salió cada paso de la instalación, los
  minutos desde que instalaste hasta tu primer chat respondido, las actualizaciones y recuentos
  diarios: que estuvo en marcha, pantallas abiertas, respuestas de Claude, tokens por familia de
  modelo, herramientas usadas, skills de una lista (de serie, ninguna) y lo grande que era el
  contexto al empezar una conversación, y qué plugins de los que vienen con Scroll Builder tienes
  instalados o con tu estrella (los totales son públicos), y cada día los fallos de Scroll Builder: en qué módulo o pantalla propia, el tipo de error y cuántas veces. Nunca lo que escribes o contesta Claude, nombres de proyectos, rutas,
  claves ni usuarios, ni el mensaje o la traza de un fallo. Tu IP no se guarda con los datos. En Ajustes ves el envío exacto y puedes borrar tus
  datos; ahí y en [docs/privacidad.md](privacidad.md) está quién responde de ellos.
- **Estrellas de plugins.** Si pulsas la estrella de un plugin público se envía qué plugin es y una marca
  al azar, aunque la telemetría esté apagada; al abrir «Plugins» se piden los totales. Ver
  [privacidad](privacidad.md#estrellas-de-los-plugins).
- **Otras conexiones.** Claude Code habla con Anthropic. La web sirve sus propias
  tipografías. Lo que actives (voz en la nube, Gmail, imágenes, OpenCode, acceso remoto, avisos push, copia
  en git) manda datos al servicio correspondiente.

¿Has encontrado un fallo de seguridad? Mira [SECURITY.md](../SECURITY.md).

## Dónde están la configuración y los datos

| Qué | Dónde |
|---|---|
| Configuración | `~/.config/bandeja/config.toml` (o `$BANDEJA_CONFIG`) |
| Usuario de la web (contraseña cifrada con hash) y claves | `~/.config/bandeja/` |
| Tablero, adjuntos y visuales | `~/.local/share/bandeja/` |
| Registros de cada ejecución | `~/.local/state/bandeja/` |

Claude Code guarda su historial de sesiones donde siempre.

### Versiones de tus proyectos

Antes y después de cada turno que cambia algo, la app guarda una versión del proyecto en sus datos (`versiones/<proyecto>`), fuera de la carpeta del proyecto: si usa git, no toca sus ramas, índice ni registro, y no sube nada. Para volver, pídeselo a Claude o usa `bandeja versiones volver ayer` (`hoy` lo deshace; `lista` las enseña).

Quedan fuera lo que el proyecto ignora, los ficheros de claves por su nombre (`.env`, `*.pem`…), las dependencias, las bases de datos y lo que pese más de 10 MB. Una clave escrita dentro del código sí se guarda. La copia en otra carpeta está apagada: solo se enciende con tu sí desde la web.

## Actualizar

**Haz antes una copia:** tus datos están en `~/.config/bandeja` y `~/.local/share/bandeja`. Lee también el
[CHANGELOG](../CHANGELOG.md): es una beta y algunas versiones piden que hagas algo.

Vuelve a ejecutar el instalador. Pasa a la última versión publicada y reinicia el servicio:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

`uv tool upgrade bandeja` no basta: el instalador deja fijada una etiqueta de versión y `upgrade` no sale
de ella. Sin arranque automático, reinicia `scrollbuilder serve` a mano.

Qué cambió: [CHANGELOG.md](../CHANGELOG.md). Si has tocado el código, sigue [ACTUALIZAR.md](../ACTUALIZAR.md).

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
