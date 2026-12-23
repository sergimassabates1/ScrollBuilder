# Configuración, terminal y tablero

[← README](../README.es.md)

## Configuración

Tras editar el fichero, reinicia Scroll Builder (`systemctl --user restart bandeja`; en macOS,
`launchctl kickstart -k gui/$(id -u)/com.bandeja.serve`).

`~/.config/bandeja/config.toml` (o la ruta de `$BANDEJA_CONFIG`). Todo es opcional:

```toml
port = 8790
idioma = "es"                        # "es" (si falta) o "en"; `init` escribe "en" en instalaciones nuevas; también en Ajustes → Idioma
hosts = ["127.0.0.1", "localhost"]   # añade aquí el nombre de fuera (Tailscale, túnel)
plugin_dir = "~/mi-plugin"           # se pasa a `claude --plugin-dir`; sin él, tus plugins
claude_settings = "~/mi-plugin/.claude/settings.json"  # opcional: ajustes de Claude Code para todos los proyectos (de sus permisos, solo las `deny`)
sesion_base = true                   # opcional: las conversaciones nuevas copian una ya preparada
data_dir = "~/.local/share/bandeja"  # store, adjuntos y visuales
add_dirs = ["~/proyectos/_worktrees"]
max_runs_simultaneos = 3             # runs de `claude` a la vez (por defecto 3); el resto, en cola
chat_models = ["opus", "sonnet", "haiku"]
respaldo_repo = "~/bandeja-respaldo" # opcional: vuelca el store aquí y hace git push
opencode_claves = "~/.config/bandeja/secretos/opencode.json"  # opcional: claves de OpenCode
# Codex no lleva clave aquí: `codex login` en la terminal (ver docs/integraciones.md). Para ofrecer
# un modelo suyo al empezar una conversación, añade "codex/<modelo>" a `chat_models`.
extensiones = ["mi_paquete.bandeja_ext:extension"]  # las de `bandeja init` y las tuyas
voz = "local"                        # opcional: proveedor de voz de serie (local, groq…)
claves_path = "~/.config/bandeja/secretos/claves.json"
terminal = true                      # pestaña «Terminal» (por defecto sí); false la quita
gpu_no_congelar = ["mi-demo"]        # opcional: servicios que el dictado nunca congela (ver abajo)

[proyectos.web]
repo = "~/proyectos/web"
name = "Mi web"
```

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

Para encender algo, cambia a `true` **en esa línea** y reinicia: `push` es `git push` (también a
`main`), `pr` es crear y comentar PR y `merge` es `gh pr merge` (necesita `pr`). No añadas además una
tabla `[git]`: la clave quedaría repetida y la config no cargaría. Para un solo proyecto (lo que no
diga, lo hereda), al final del fichero:

```toml
[proyectos.mi-proyecto.git]
push = true
```

**Instalaciones anteriores:** sin esa línea ni una tabla `[git]` (o sin fichero), las tres están
**encendidas**. Para apagarlas, añade la línea encima de la primera que empiece por `[` (debajo se
tomaría como parte de esa tabla). Si ya tienes una tabla `[git]`, cambia sus valores ahí.

No hay interruptores en la web. El push forzado y borrar ramas remotas se deniegan siempre. Son
reglas de mejor esfuerzo, no una caja de arena.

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

## Tablero desde la terminal

`bandeja tablero get|list|query|set|update|delete|batch` lee y escribe el store como lo hacen las
sesiones (cada escritura sobre un documento existente lleva `--if-version`; código 3 = conflicto).
