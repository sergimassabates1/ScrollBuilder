# Integraciones, imágenes, Gmail, Codex y OpenCode

[← README](../README.es.md) · [English](integraciones.en.md)

## Integraciones y Gmail

Con la extensión `bandeja.integraciones_ext:extension` (`extensiones = [...]` en la config), la pestaña **Integraciones** guarda las claves y cuentas que das de alta: **OpenCode** (Zen y Go), **Gmail** y, si otra extensión los aporta, proveedores de voz (los de imágenes los trae `bandeja.imagen_ext`, abajo) con su tope mensual en euros. Las claves van a un JSON con permiso 0600 en una carpeta 0700 de secretos (por defecto el de `opencode_claves`; `[ext.integraciones] ruta = "…"` lo cambia y `prohibidas = ["~/repo"]` evita que caiga dentro de un repo); la web solo ve los 4 últimos caracteres y las sesiones de Claude tienen denegado leer esa carpeta.

**Imágenes concepto.** Con `bandeja.imagen_ext:extension` (junto a la de Integraciones) las sesiones ganan `imaginar`: genera de 1 a 4 imágenes a la vez (una por dirección, o variantes de un prompt) con **OpenRouter**, **fal**, **OpenAI** o **un servidor tuyo** ([imágenes en tu equipo](imagenes-locales.md): gratis y sin clave obligatoria), y las deja como tarjetas en Scroll Builder; si le pasas una imagen como referencia, la edita en vez de empezar de cero. Das de alta un proveedor en Integraciones (pegas su clave, eliges modelo y tope mensual, de serie 30 €) y lo activas; el gasto de cada llamada se anota en `<datos>/imagenes/AAAA-MM.jsonl` (`[ext.imagen] registro = "…"` lo cambia). El tope se juzga **antes** de llamar y las sesiones no pueden editar ese registro. Los PNG van a `/tmp/bandeja-imagen/<día>` (`BANDEJA_IMAGEN_SALIDA` lo cambia).

**Gmail** se conecta con tu correo y una **contraseña de aplicación** de Google (verificación en dos pasos y <https://myaccount.google.com/apppasswords>; sin Google Cloud). Las sesiones ganan tres herramientas: `correo_buscar` y `correo_leer` (solo lectura: no marcan nada como leído; lo leído es contenido de terceros y lleva un aviso) y `correo_enviar`, que **no envía**: deja el borrador esperando tu botón «Enviar» en la tarjeta de Gmail (hasta 10, caducan a los 7 días; solo sale lo que viste, con la huella del texto). Límite conocido: la contraseña de aplicación da a Google acceso a todo el buzón, y una sesión que ejecute código podría llegar al fichero de claves (la denegación de rutas es de mejor esfuerzo).

Para dar de alta tus propios proveedores de pago, una extensión declara `Extension.integraciones = lambda n: [Integracion(...)]` (modelos, tope, cómo medir el gasto y cómo probar la clave; ver `integraciones.py`).

## Modelos en tu equipo (Atomic Chat, Ollama)

No llevan clave ni se dan de alta: Scroll Builder pregunta a `http://127.0.0.1:1337/v1` (Atomic Chat) y
`http://127.0.0.1:11434/v1` (Ollama) qué modelos sirven. Otra dirección: `BANDEJA_ATOMIC_URL` o
`BANDEJA_OLLAMA_URL`. Corren con `opencode`, así que el modelo tiene que saber usar herramientas; con
Ollama sube el contexto (`OLLAMA_CONTEXT_LENGTH=32000`). No salen los de embeddings ni los `cloud`
de Ollama.

## Codex como motor de algunos runs

Con tu suscripción de ChatGPT, a través del CLI oficial de OpenAI (`npm i -g @openai/codex`, o la
ruta en `$BANDEJA_CODEX_BIN`). Se conecta en la terminal del PC con `codex login`; la bandeja no
pide ninguna clave, no lee ni copia `~/.codex/auth.json` y quita `OPENAI_API_KEY` del entorno para
que no se cobre por uso.

- **Dónde vale.** Solo en «Conversación» y «Resumen de textos»: los demás tipos tienen que
  entregar (commit, internet o tablero) y ni Ajustes ni el servidor dejan asignarlos a Codex.
- **Cómo se elige.** En Ajustes → Modelos, como principal o como secundaria («Si se agota») de la
  tarea; arriba, para las dos a la vez. Con Claude de principal y Codex de secundaria, las
  conversaciones nuevas empiezan con Codex cuando Claude llega a su límite. Los nombres los da el
  propio CLI (`model/list`); «Modelo por defecto» (`codex/default`) usa el que traiga el CLI. Con
  sesión, «Codex» es además un grupo del selector de modelo del chat.
- **Límite.** Si se agota el de tu plan, se apartan sus modelos hasta que se renueve.
  - Si el modelo no había hecho nada, el mismo mensaje pasa solo al siguiente de la lista.
  - Si ya había contestado o tocado algo y el siguiente no comparte su historial, el run para, lo
    dice y ofrece «Seguir con …», que le cuenta al siguiente lo ya hecho (no repite el mensaje).
  - Una conversación no se queda sin salida: el siguiente mensaje usa el siguiente modelo libre de
    la lista y, si no queda ninguno, Claude, con lo ya hablado.
- **Permisos.** Sus comandos escriben solo en la carpeta del proyecto y en un temporal propio del
  run (no en `/tmp`), sin red y sin aprobaciones. Tienen denegado leer la credencial y la config de
  Codex, los secretos de la bandeja, su base de datos y lo que las extensiones o `claude_settings` niegan con `Read(…)`.
  No carga tu `~/.codex/config.toml`, ni tus reglas, plugins o conectores.
- **Parar** mata también los comandos que Codex lanza aparte, y borra las carpetas vacías `.git`,
  `.codex` y `.agents` que su sandbox pueda dejar en el proyecto.

**Límites frente a Claude.** Un run de Codex:

- no puede hacer preguntas con botones, enseñar visuales ni usar las demás herramientas de la
  bandeja (`mcp__bandeja__*`), ni pedirte permisos; tampoco corren hooks, skills ni tu plugin;
- no puede hacer `git commit` (la sandbox deja `.git` en solo lectura), `push`, `gh` ni nada con red
  desde sus comandos, ni escribir en el tablero con `bandeja tablero`;
- lee `AGENTS.md` (o `CLAUDE.md` si no hay), no la memoria de Claude;
- no vale para conversaciones sobre una tarea que tenga que entregar.

**Sin proyecto.** Una conversación «Sin proyecto» corre con Codex si lo eliges al crearla o si es el
primero de la lista de «Conversación»; si no, con Claude. Como con Claude, solo lee los adjuntos del
chat (además de lo mínimo del sistema, el propio CLI y la carpeta `sin-proyecto`): tu carpeta
personal no la ve. No escribe en ningún sitio, no usa internet y no carga el `AGENTS.md` ni la
configuración de ningún proyecto. Tu `~/.codex/AGENTS.md`
personal sí lo carga el CLI: no hay forma de apagarlo.

**Sin Claude.** Si Claude Code no está instalado o no tiene sesión y Codex sí, el error lo dice y,
si la conversación aún no tenía respuestas, ofrece «Seguir con Codex».

## OpenCode como motor de algunos runs

En Ajustes puedes dar a cada tipo de tarea una **lista de modelos de OpenCode** (Zen o Go, en orden):
ese tipo corre con `opencode run` en vez de `claude`, con el primer modelo que no esté agotado; si
uno se agota o falla, sigue con el siguiente en la misma sesión. Sin lista, el tipo corre con
Claude (no hay propuesta de serie). Hace falta `opencode` instalado (`npm i -g opencode-ai`, o la
ruta en `$BANDEJA_OPENCODE_BIN`) y, salvo para los modelos gratis de Zen, una clave:

- Las claves viven en un JSON 0600 fuera de cualquier repo, `~/.config/bandeja/secretos/opencode.json`
  (o `opencode_claves` en la config; formato `{"proveedores": {"opencode-go": {"clave": "…"}}}`).
  Se guardan y se prueban desde `PUT /api/opencode/claves/<proveedor>` y
  `POST /api/opencode/probar/<proveedor>`; nunca vuelven a la web.
- `opencode` corre con su propio estado (`~/.local/state/bandeja/opencode`): no toca tu login de
  `opencode`, y el modelo no ve las claves ni los datos de Scroll Builder (ni en variables ni en
  carpetas enlazadas). Un `bash` del modelo sigue corriendo con tu usuario: úsalo con repos tuyos.
- Trabaja en la carpeta del proyecto y en las mismas carpetas extra que Claude (`add_dirs`, tus otros
  proyectos, los temporales), salvo las que contengan los datos o las claves de Scroll Builder, y lee
  los adjuntos del chat. Lo demás se le niega, y sigue sin ello. Estas reglas (`external_directory` y
  la lectura de `*.env`) mandan sobre las del `opencode.json` del proyecto: para abrir otra carpeta,
  añádela a `add_dirs`. Tampoco abre los ficheros sueltos de tus skills personales de Claude.
- Un run de OpenCode no tiene las skills ni las herramientas de Scroll Builder (`preguntar`, `mostrar`).
