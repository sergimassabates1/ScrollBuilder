# Configuración, terminal y tablero

[← README](../README.es.md) · [English](configuracion.en.md)

## Configuración

Tras editar el fichero, reinicia Scroll Builder (`systemctl --user restart bandeja`; en macOS,
`launchctl kickstart -k gui/$(id -u)/com.bandeja.serve`).

`~/.config/bandeja/config.toml` (o la ruta de `$BANDEJA_CONFIG`). Todo es opcional:

```toml
port = 8790
idioma = "es"                        # "es" (si falta) o "en"; `init` escribe "en" en instalaciones nuevas; también en Ajustes → Modelos → Idioma
hosts = ["127.0.0.1", "localhost"]   # añade aquí el nombre de fuera (Tailscale, túnel)
plugin_dir = "~/mi-plugin"           # se pasa a `claude --plugin-dir`; sin él, tus plugins
claude_settings = "~/mi-plugin/.claude/settings.json"  # opcional: ajustes de Claude Code para todos los proyectos (de sus permisos, solo las `deny`)
sesion_base = true                   # opcional: las conversaciones nuevas copian una ya preparada
data_dir = "~/.local/share/bandeja"  # store, adjuntos y visuales
add_dirs = ["~/proyectos/_worktrees"]
max_runs_simultaneos = 3             # runs de `claude` a la vez (por defecto 3); el resto, en cola
quitar_claves_api = false            # true: quita las claves de API de Anthropic del entorno de `claude` (ver abajo)
chat_models = ["opus", "sonnet", "haiku"]
respaldo_repo = "~/bandeja-respaldo" # opcional: vuelca el store aquí y hace git push
opencode_claves = "~/.config/bandeja/secretos/opencode.json"  # opcional: claves de OpenCode
# Codex no lleva clave aquí: `codex login` en la terminal (ver docs/integraciones.md). Para ofrecer
# un modelo suyo al empezar una conversación, añade "codex/<modelo>" a `chat_models`.
extensiones = ["mi_paquete.bandeja_ext:extension"]  # las de `bandeja init` y las tuyas
voz = "local"                        # opcional: proveedor de voz de serie (local, groq…)
claves_path = "~/.config/bandeja/secretos/claves.json"
terminal = true                      # pestaña «Terminal» (por defecto sí); false la quita
leer_cuota = true                    # llamada mínima a Haiku que lee la cuota; false: sin dato reciente no arranca nada solo
gpu_no_congelar = ["mi-demo"]        # opcional: servicios que el dictado nunca congela (ver abajo)

[proyectos.web]
repo = "~/proyectos/web"
name = "Mi web"
```

Scroll Builder no toca cómo entra Claude Code: usa tu sesión o tu clave de API, como en la terminal.
El servicio de fondo (systemd o launchd) no hereda las variables de tu terminal: si entras con clave,
ponla en el bloque `env` de `~/.claude/settings.json` (o usa `apiKeyHelper`), que Claude Code lee él
mismo, o arranca `scrollbuilder serve` desde esa terminal. Con una clave de API **pagas por token**;
si tienes una definida pero quieres gastar solo de tu suscripción, pon `quitar_claves_api = true` en
`config.toml`, encima de la primera línea que empiece por `[` (al final del fichero caería dentro del último
proyecto y la app no arrancaría). Solo quita las variables de entorno: una clave puesta en
`~/.claude/settings.json` (o dada por `apiKeyHelper`) no la quita; bórrala de ese fichero.

`sesion_base` (por defecto `false`) hace que, cuando se repiten lanzamientos iguales en menos de una
hora, Scroll Builder prepare una sesión base y las siguientes nazcan copiándola
(`claude --resume <base> --fork-session`): escriben mucha menos caché al arrancar. La base se renueva
cada 55 minutos, así que un cambio en tu `CLAUDE.md` puede tardar eso en llegar.

`max_runs_simultaneos` (por defecto **3**, mínimo 1) limita cuántos `claude` corren a la vez en toda
Scroll Builder: los chats y trabajos programados que pasen del tope quedan en cola (`queued`) hasta que
sale uno. Es para que el uso siga siendo el de una persona con su suscripción y no gaste tu límite semanal de golpe.

`gpu_no_congelar` (o `BANDEJA_OIDO_NO_CONGELAR=mi-demo,otro` en el entorno del servicio; las dos
se suman) lista los servicios o procesos que atienden a alguien, como el servidor de una demo o un
modelo local, y que el dictado no debe parar nunca cuando se queda con la GPU
(`BANDEJA_OIDO_CEDER_GPU=on`, apagado por defecto). Son patrones (regex) sobre el nombre de la unidad
de systemd o del proceso. Scroll Builder solo protege de serie lo del sistema (Ollama, él mismo, el
túnel y el escritorio): lo tuyo lo declaras tú.

## GitHub: lo que Claude puede hacer

`bandeja init` crea la config con las tres apagadas, en una sola línea:

```toml
git = { push = false, pr = false, merge = false }  # `remote = "origin"` es el remoto al que se sube
```

Para encender algo, cambia a `true` **en esa línea** y reinicia: `push` es `git push` (a `main` con
código solo si `pr` está apagado), `pr` es crear y comentar PR y `merge` es `gh pr merge` (necesita `pr`). No añadas además una
tabla `[git]`: la clave quedaría repetida y la config no cargaría. Para un solo proyecto (lo que no
diga, lo hereda), al final del fichero:

```toml
[proyectos.mi-proyecto.git]
push = true
```

**Instalaciones anteriores:** sin esa línea ni una tabla `[git]` (o sin fichero), las tres están
**encendidas**. Para apagarlas, añade la línea encima de la primera que empiece por `[` (debajo se
tomaría como parte de esa tabla). Si ya tienes una tabla `[git]`, cambia sus valores ahí.

**Guardas de git.** Cada sesión de Claude lleva dos, además de las reglas. Paran las formas
disfrazadas de forzar o borrar en el remoto y de quitar worktrees o ramas a la fuerza y, **con
`pr = true`, el código subido directo a la rama principal** (`main`, `master` o la que marque el
remoto). Directo solo suben documentación, imágenes, audio, vídeo, PDF, `.csv`, `.tsv` y
`.jsonl`: lo que la guarda no reconoce cuenta como código, y `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`
y `SKILL.md` también, porque dan órdenes a los agentes. Si tu web se genera a partir de `.md`, esos
cambios pasan y pueden publicarse sin PR. El primer push de una rama que no existe en el remoto pasa
entero, y también si falta tu copia local de la rama remota (hasta hacer `git fetch`). Si un proyecto no usa PRs, apaga «Abrir PRs». Son contra despistes: no ven `rm -rf`, `curl`, `gh api …/pulls/N/merge`, PowerShell,
`git clean` ni git dentro de un script. Si la guarda de push falla, no sale ningún push hasta que se
arregle; si falla la de limpieza, no se quita nada a la fuerza. **Codex y OpenCode van sin ellas.**

**Desde la web:** en **Ajustes → Por proyecto** eliges, proyecto a proyecto, subir ramas, abrir PRs,
fusionarlos y el remoto. Vale desde el siguiente run, sin reiniciar, y manda sobre el fichero (la web
no lo escribe: lo guarda en el tablero). Claude no puede cambiarlo con `bandeja tablero`.

El push forzado y borrar ramas remotas se deniegan siempre. Son reglas de mejor esfuerzo, no una caja
de arena, y no valen igual en todos los motores:

- **Claude:** lo que no permites se deniega; una orden escrita de otra forma la decide su clasificador.
- **Codex:** corre sin red, así que no sube ni fusiona nada, digas lo que digas.
- **OpenCode:** se deniegan las mismas órdenes, comparando solo su texto. Un script, un alias o la
  configuración de OpenCode del propio proyecto pueden saltárselas. Comprobado con OpenCode 1.x: con
  la V2 no está comprobado que las reglas se apliquen.

## Tareas automáticas

En **Ajustes → Modelos → Tareas automáticas**, apagadas de serie. Por cada proyecto encendido, Claude
trabaja solo las tareas listas (con responsable de IA, sin bloqueos ni preguntas abiertas) y otra
conversación revisa cada entrega. Gasta tu suscripción.

Solo hace las tareas cuyo responsable es Claude: en la ficha de una tarea tuya, **Que la haga Claude** (y **La hago yo** para
recuperarla mientras no esté en marcha). Si la paraste tú, la ficha dice «En pausa: la paraste tú»; si
quedó en marcha sin nadie ni entrega, «Nadie la está trabajando ahora». En las dos, **Que siga Claude** o
**La hago yo** con un toque. Una tarea sin `owner` es tuya. Las personales y los
recordatorios no se dan.

- **Todas / Solo lo prioritario**, en cada proyecto encendido: con lo segundo solo empiezan solas las
  urgentes y las altas, y las que hacen falta para llegar a ellas (de serie, todas).
- A la vez: 1 (de serie), 2 o 3, contando las revisiones.
- **Qué va primero:** en cada proyecto, la de más prioridad; a igualdad, la de fecha límite más cercana
  (sin fecha, detrás) y luego la más antigua. Las que fallaron la última vez van detrás de todas. Para
  apartar o forzar un tema, «Dejar parado», «No tocar» y «Trabajar solo en».
- **Modelo:** el de Ajustes para ese tipo de tarea. En la ficha de una tarea de Claude puedes fijar otro
  para ella («Automático» vuelve a Ajustes); vale para el trabajo, no para la revisión.
- **Si una tarea falla, reintentar con Opus** (apagado de serie; 1, 3 o 5 veces por semana como mucho):
  si el último intento acabó sin entregar, se quedó sin turnos o presupuesto, o la revisión la devolvió,
  y le tocaba Haiku o Sonnet, el siguiente va con Opus, que gasta bastante más. Una sola subida por
  tarea (para otra, fija Opus en su ficha). Pararla, un reinicio, un límite de uso, un error de Claude o
  reabrirla no cuentan. Con un modelo fijado en la ficha o Opus sin cuota, no sube.
- Si el modelo de una tarea está sin cuota, esa espera (su ficha lo dice) y arranca la siguiente.
- No arranca nada al llegar al 50, 70 (de serie) o 90 % de tu límite semanal, con la ventana de 5 h
  agotada ni sin un dato de uso reciente. Siempre con Claude, no con Codex ni OpenCode.
- **Reparto entre proyectos** (con dos o más encendidos): el porcentaje de cada uno. El siguiente hueco
  es del que va más atrasado en gasto de la semana (solo cuentan las tareas automáticas y sus revisiones).
  Sin elegir, a partes iguales. Si a uno no le queda nada listo, su parte la usan los demás; con 0 % no
  arranca nada suyo, y uno recién encendido se lleva una parte igual. El 0 % vale siempre: si al apagar
  otro se quedan todos los encendidos a 0 %, no arranca nada y Ajustes lo dice. Con un solo proyecto
  encendido el reparto no se aplica. «Preguntármelo cada semana» (apagado
  de serie) saca una carta en el Feed para validarlo o cambiarlo; no gasta suscripción.
- **Por qué no pasa nada:** Ajustes lista, por proyecto, las tareas que no arrancan y su motivo; «En
  directo» dice el freno o, sin ninguna lista, cuántas hay de cada causa; la ficha de una entrega sin
  revisar dice por qué («Sin revisar. …»).
- **Repartir el límite en la semana** (apagado de serie): encendido, tampoco arranca nada si ya llevas
  gastada la parte del límite que toca a esa altura de la semana (el primer día, una séptima parte).
  Necesita saber cuándo se renueva tu semana; sin esa fecha no arranca nada.
- 3 intentos de trabajo por tarea y 3 revisiones por trabajo; al llegar, te pregunta. Contestes lo
  que contestes, la tarea queda como tuya (no hay más intentos sin que se la vuelvas a dar) y se abre
  una cuenta nueva. Cuenta toda conversación que llegó a trabajar, falle por lo que falle. La
  que no llegó no gasta intento: sin sesión de Claude no hay tope y por otra causa, a la décima, te
  pregunta.
- Tras un intento fallido, la tarea espera 10 minutos y va detrás de las demás.
- Si falla la instalación (sin sesión, sin Claude, límite de uso o error del núcleo), no arranca nada
  durante 15, 30 y hasta 60 minutos, hasta que algo acabe bien. Ajustes dice por qué está parado.
- Nada se queda «en marcha» sin nadie: a los 10 minutos vuelve a la cola. Si después del último run
  automático la retoma otro (un chat, una terminal), se respeta mientras su latido tenga menos de
  24 horas.
- Si escribes en una conversación de la tarea («Hablar de esta tarea», la haya abierto quien la haya
  abierto), es tuya: durante 24 horas desde tu último mensaje contestado no se devuelve ni se lanza
  otra encima, salvo que se la vuelvas a dar o que haya una entrega que revisar. Si paras tu mensaje,
  queda en pausa hasta que se la vuelvas a dar. Lo tuyo no gasta intentos. Contestar con un botón
  lo que te preguntó no cuenta: eso es seguir.
- Una tarea automática no puede dar tareas a Claude: lo que cree queda para ti. El estado y el
  proyecto solo los cambia en su tarea y en las que ella creó; en las demás lee y anota, sin
  quitarles lo que las hace esperar («Algún día», otras tareas, su fecha de inicio, la pregunta
  para ti o las tareas de un plan), ni volver a arrancar lo que paraste.
- `bandeja tablero` sabe que la orden sale de una tarea automática por la variable `BANDEJA_SESSION`
  y, en Linux con systemd, también por el scope en el que corre, así que quitar la variable no
  basta. En macOS y sin systemd solo cuenta la variable. No es un aislamiento: quien ejecuta código
  en tu equipo puede saltárselo.
- Un veto («No tocar») o un objetivo parado («Dejar parado») puesto mientras Claude trabaja la tarea
  la corta: queda en pausa a medias y la ficha dice por qué. Quita la orden y pulsa **Reanudar** para
  que siga en la misma conversación. No se corta lo ya entregado ni una tarea en la que tienes un
  mensaje en marcha. «Pausar» (un proyecto o todo) no corta nada por sí solo; tras «Pausar todo»,
  **Parar también eso** sí corta las tareas y revisiones automáticas en curso, y **Reanudar todo** las
  retoma.
- Apagar un proyecto no corta lo que está en marcha: termina de revisarlo.
- Cada conversación tiene los mismos permisos que una tuya, incluido lo de GitHub y los «Sí,
  siempre» que hayas dado. En instalaciones antiguas sin la línea `git`, push, PR y merge están
  encendidos: míralo ([arriba](#github-lo-que-claude-puede-hacer)) antes de encenderlas.

## Suscripciones

La cabecera enseña un anillo por cada suscripción conectada; no hay nada que configurar en
`config.toml`.

| Suscripción | Cuándo sale | De dónde sale el % |
|---|---|---|
| Claude | Siempre | El aviso de límites que emite Claude Code |
| OpenCode Go | Con su clave guardada en Ajustes → Modelos | `/go/v1/usage` de OpenCode |
| Codex | Con `codex` instalado y sesión de ChatGPT (con clave de API, no) | `codex app-server`, su CLI oficial |

OpenCode Go y Codex se consultan como mucho cada 5 minutos y solo con la web abierta. Scroll Builder
no lee las credenciales de Codex. Si `codex` no está en el `PATH` del servicio, apunta a él con la
variable `BANDEJA_CODEX_BIN`. Sin dato de un proveedor se dice «sin dato»; no se estima.

La principal (por defecto, Claude) y las ocultas se eligen en el panel del anillo y se guardan en el
store (`config/suscripciones`). Es la que se ve primero y en el gráfico; qué motor corre cada tarea
se elige en Ajustes → Modelos. El histórico de OpenCode Go y Codex (para el gráfico) empieza a
guardarse cuando Scroll Builder los consulta.

## Terminal

La pestaña **Terminal** (en «Más») abre una shell real de tu equipo dentro de la web: hasta 4
terminales a la vez, cada una en tu carpeta de inicio o en el repo de un proyecto, y siguen vivas si
recargas la página o vuelves desde el móvil (en pantallas táctiles salen Esc, Tab, Ctrl y flechas).
Es lo mismo que sentarte en el equipo, así que va detrás del mismo usuario y contraseña que todo lo
demás; si no la quieres, `terminal = false` en la config. Se apagan solas tras 8 h sin uso y al
parar el servidor. Lleva [xterm.js](https://xtermjs.org) (MIT) incluido en `web_terminal/`.

## La tarea enseña su rama y su PR

Con un proyecto cuyo `origin` está en GitHub y `gh` con sesión iniciada, cada 5 minutos se leen la
rama, los PRs y los commits que lleven el código de una tarea (en la rama, el mensaje o el título
del PR) y la ficha enseña en qué punto va. Solo se mira: ni `fetch`, ni push, ni fusión. Para leerlo
ya: `bandeja tablero github`.

Una tarea con un PR sin fusionar no pasa a hecha. Si además dices dónde está la copia que corre en
producción, tampoco hasta que la fusión esté en ella (es un clon del repo que actualiza tu
despliegue):

```toml
[proyectos.mi-proyecto]
repo = "/ruta/al/repo"
name = "Mi proyecto"
despliegue = "/ruta/de/la/copia/en/produccion"
```

Si esa carpeta no existe o es un clon de otro repo, no se tiene en cuenta (lo dice el registro) y
fusionar es el final. Si el proyecto es el propio Scroll Builder instalado desde GitHub, no hace falta
ponerla: se mira la versión instalada.

Sin `gh`, sin sesión o sin red, vale lo último que se leyó; si nunca se leyó, no se bloquea nada.

## Tablero desde la terminal

`bandeja tablero get|list|query|set|update|delete|batch` lee y escribe el store como lo hacen las
sesiones (cada escritura sobre un documento existente lleva `--if-version`; código 3 = conflicto).
