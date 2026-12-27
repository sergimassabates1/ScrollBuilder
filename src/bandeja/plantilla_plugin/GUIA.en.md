# Guide to building this plugin (for Claude)

The person wants a plugin for their Scroll Builder. Edit **this folder**; it is already installed from here, so
every change to `index.html` shows up when it is opened again (“More” → the plugin's name, or “Plugins”).
This guide is not published.

It is not a git working copy: do not create branches, worktrees or commits. When you finish, just say what it does
and where to open it, with no paths or technical words: the person may not be a programmer.

## Files (there are no others: anything else is ignored)
- `bandeja-plugin.json`: `formato` 1 · `id` (do not change it) · `nombre` (name, ≤ 40) · `descripcion`
  (description, ≤ 140) · `version` (`x.y.z`, raise it when publishing changes) · `autor` (author, ≤ 60, published) ·
  `licencia` (license) · `permisos` (permissions) · `escucha` (only if it listens) · `skills` (only if it ships any) ·
  `espacio` (only if it is a space) · `datos` (only if Claude sees what you store). No other keys.
  The key names are in Spanish and must stay exactly like that.
- `index.html`: everything inside (inline CSS and JavaScript, images as `data:`). ≤ 2 MB, UTF-8.
- The icon (below), `README.md`, `LICENSE`.
- `skills/<name>/SKILL.md`, if it ships skills (see “Skills”).

## Name, description and icon (this is what makes someone install it)
- **Name:** ≤ 24 characters, catchy and saying on its own what it does: “Grant Hunter”, “Clear Accounts”,
  “Meeting Recorder”. Neither generic ones (“Finance”, “Utilities”) nor ones that need explaining
  (“Nova”, “FinFlow”) will do.
- **Description:** one sentence of ≤ 70 characters with what the person gets, starting with a verb or
  with the result: “Log an expense in one line and see if you are winning or losing.”
- **Icon:** just one, `icono.svg` (≤ 20 KB, preferred) or `icono.png` (≤ 200 KB, 64 to 1024 px;
  512 recommended). Square, **with its own background color** (it looks the same in light and dark),
  a simple drawing readable at 40 px and with no letters. No other people's logos or characters.
  Always change the template's one (a “+”).

## What a plugin CANNOT do
Connect on its own (no `fetch`, no outside scripts, fonts or images). To search the internet or do
a long job, it asks Claude with `proponer` and Claude leaves the result with
`bandeja plugin entregar`. It also cannot have a server, use
`localStorage` or cookies, open windows or submit forms. There are no files beyond the ones above.

## The bridge: `window.bandeja` (already loaded, returns promises)
| Call | What it does | Permission |
|---|---|---|
| `bandeja.leer()` | what you stored, or `null` | none |
| `bandeja.guardar(obj)` | stores a JSON (≤ 256 KB) | none |
| `bandeja.leerConVersion()` | `{datos, version}`: the same, and which version it is | none |
| `bandeja.guardar(obj, version)` | stores only if nobody changed it since that version; otherwise it fails with `cambiado`: read again and redo the change | none |
| `bandeja.entregas()` | `[{cuando, datos}]`, newest first: what Claude leaves with `bandeja plugin entregar <id> <file.json>` (≤ 256 KB, the last 40) | none |
| `bandeja.medios()` | `[{nombre,tipo,bytes,version}]`: the videos and images Claude leaves with `bandeja plugin medio <id> <files…>` (mp4, webm, png, jpg, webp; ≤ 40 MB each) | none |
| `bandeja.medio(nombre)` | that file as a `Blob`: `video.src = URL.createObjectURL(blob)` | none |
| `bandeja.contexto({sobre, pista, borrador, hilo, proyecto})` | in the chat below, what is being talked about (`sobre`, “Video 3 · Editing”), the gray text of the field (`pista`) and, if it is empty, an already written message (`borrador`) that the person sends. `sobre`, ≤ 120 characters; `borrador`, ≤ 500, and it is shown whole. `hilo` (lowercase, digits and “-”, ≤ 40) separates subjects: each one has its own conversation, project and draft. `proyecto` is the id a new thread starts with; the person sees it and changes it. While the person is typing, the thread does not change until they leave the field. Returns `{borrador}`: whether it was set | `chat.acoplado` |
| `bandeja.alCambiar(fn)` | notifies while Claude progresses in that chat and when it finishes: read `entregas()` and `medios()` again | none |
| `bandeja.enlace(url)` | offers an https link in the top bar; the person opens it | `enlaces.proponer` |
| `bandeja.descargar(nombre)` | offers in the bar to save one of your `medios()` | none |
| `bandeja.subir(nombre, fichero)` | stores a `File` the person picked with your `<input type=file>` and returns `{nombre,tipo,bytes}`. Same types and size as `medios()`; it does not replace: use a new name each time (`ya_existe`, `demasiado`, `no_es_lo_que_dice`) | `medios.subir` |
| `bandeja.redes()` | `{redes:[{id,nombre,letras,cuentas:[{id,usuario,reconectar}]}], publicadas:[{ref,red,estado,url,cuando}]}`: the connected social accounts and what has already gone out from your plugin. Never keys | `redes.publicar` |
| `bandeja.conectarRed(red)` | opens the steps to connect that network; ends when they are closed, with `{cuentas}` | `redes.publicar` |
| `bandeja.publicar({red,cuenta,texto,medio,ref})` | shows the person what is going to be posted, with its cost; posts only if they confirm. `medio`: one of your `medios()`, or nothing. `ref`: your id for that post; the same one is not posted twice on the same account. Returns `{estado,url,cuando}`, with `estado` `publicado`, `cancelado`, `fallido`, `incierto` (the network did not answer), `subiendo` or `enviando` (closed before finishing: check `publicadas`) | `redes.publicar` |
| `bandeja.tareas()` | `[{id,title,status,scope,priority,due}]` | `tareas.leer` |
| `bandeja.gastos()` | `[{id,nombre,cada,mes,eur,nota}]`: the Claude plan (`cada: "mes"`) and each integration's spend by `mes` (month). Estimated | `gastos.leer` |
| `bandeja.avisar({id, en, texto})` | schedules a notification in `en` seconds (≥ 60, up to a year): it fires even if the person is in the chat, and with Scroll Builder closed if they turned on notifications on that device. `id` (lowercase, digits, “-”, “_”): repeating it changes it; `en: null` cancels it. `texto` ≤ 120. Up to 20 pending, at least one minute apart | `avisos.programar` |
| `bandeja.proponer(texto)` | suggests a message for the chat; the person opens it and sends it | `chat.proponer` |
| `bandeja.tema` | `"claro"` (light) or `"oscuro"` (dark). If it changes with your screen open, colors change by themselves, without reloading | none |
| `bandeja.idioma` | the one Scroll Builder is in: `"es"` or `"en"`. Older versions do not have it: use `navigator.language` then | none |

**Chat below your screen** (`chat.acoplado`): Scroll Builder paints it, outside your frame. The person writes and sends; you
only say what it is about with `contexto`, and they read that label. Pair it with a skill that knows how to make the change. Claude sees what
the person has stored, and what was delivered but perhaps not yet added, with `bandeja plugin datos <id>`.

**Posting to social networks** (`redes.publicar`): say which ones in the manifest, `"redes": ["x", "linkedin", "linkedin-pagina"]` (no others for now).
When your plugin is installed, the ones you ask for also show up in “Integrations”. Keys, sign-up and sending belong to Scroll Builder.

If you change `permisos`, the person has to accept them: `bandeja plugin instalar <this folder>`.
Ask only for the ones you use.

## Notifying at a given time (“let me know when…”)
A timer in `index.html` (`setTimeout`) only runs with the screen open: **it is no good for notifying**. Use
`bandeja.avisar` as soon as the time is known. For something that repeats (“a break every 50 minutes”), schedule the
next ones at once (up to 20) and cancel them with `en: null` when stopping. The computer where Scroll Builder runs has to
be on. No alarm sound of its own: it is a notification. It cannot react to what the person does
elsewhere (how long they have been working, what they have open).

## Listening to conversations
With the `chat.escuchar` permission, Claude passes your plugin what the person says in their chats, without them
having to open it. The plugin does not see the conversation: only the data. In the manifest:

```json
"permisos": ["chat.escuchar"],
"escucha": {
  "cuando": "says they have read a book or want to read it",
  "ejemplo": { "libros": [{ "titulo": "Dune", "leido": true }] }
}
```

- `cuando`: one line (≤ 400). Also say how to fill in the fields. The person reads it before installing.
- `ejemplo`: the exact shape (≤ 600). Anything without the same keys and types is rejected. Use a list: empty, it cancels.
- It arrives in `bandeja.entregas()` as `{id, via: "chat", cuando, datos}`. If Claude corrects, it repeats the `id` with another
  `cuando`: keep both so as not to duplicate and to change what you already had. Also keep what was heard: if later
  the person, or Claude with `datos.cambiar`, changed or removed it, a correction must not undo that.
- The last 200 are kept. If you change `escucha`, it has to be installed again.

## Letting Claude see and change what you store
With `datos.ver`, the person asks in the chat (“what do I have tomorrow?”) and Claude looks at your lists. With `datos.cambiar`
(needs the other one) it also adds, changes and removes (“move Ana to 6 pm”). In the manifest:

```json
"permisos": ["datos.ver", "datos.cambiar"],
"datos": {
  "citas": { "que": "their clients' appointments", "ejemplo": { "cliente": "Ana", "fecha": "2026-12-24", "hora": "17:30", "importe": 20 } }
}
```

- Store an object with that list: `{ "citas": [{ "id": "a1", "cliente": "Ana", … }] }`. **Each item has a unique text
  `id`.** Claude does not see what you do not declare in `ejemplo`, and it is kept when the item changes.
- `ejemplo`: 1 to 20 fields with a text, a number or true/false. The type is checked; if the example is a date
  (`2026-12-24`) or a time (`17:30`), it has to be a real one. `que` (≤ 200): also say what an empty field means.
- With `datos.cambiar` you must always save with a version: Claude may change something with your screen open. Read again
  every few seconds and before each change.
- It only works in chats **with no project** (the ones in a plugin's space are like that). If you also listen, there Claude
  writes straight into the list and no delivery arrives.

## Skills: what works in the chat
The screen is for looking and tapping; what is asked by talking goes in a **skill**. Claude uses it only when
it fits, in any chat, and the person can call it by typing “/”. If the plugin does something that is asked
with a sentence (“find me grants”), ship one. In the manifest:

```json
"permisos": ["chat.skills"],
"skills": ["find-grants"]
```

and in `skills/find-grants/SKILL.md`:

```markdown
---
name: find-grants
description: Finds grants for a project. Use it when they ask about grants or funding.
---

What to do, step by step and short. So that the result shows on the plugin's screen, write it in a
JSON and leave it with `bandeja plugin entregar <id> <file.json>`.
```

- 1 to 5 skills; lowercase name with “-”, same as its folder. Up to 40 KB each.
- `description` (≤ 300, one line) decides when Claude uses it: say what it does and **when** to use it.
- The header only has `name` and `description`. One file per skill, no scripts. Commands that run when it
  loads (`!` and backticks) are not allowed, nor “@” outside an email address (it would open a file).
- It works with the permissions of the chat where it is used. With no project, Claude only searches the web and reads
  attachments: make the skill useful there too (if it cannot deliver, let it answer in the chat).
- The person reads the whole skill before installing and the one they accepted is the one that counts: if you change it, install again.

## Space: the whole app becomes the plugin's
For someone who wants to open Scroll Builder and see **their** tool (a schedule, a workshop, a studio). The person
turns it on with “Use its space” and comes back whenever they like with “Back to Scroll Builder”. In the manifest:

```json
"permisos": ["espacio.interfaz", "espacio.instrucciones"],
"espacio": {
  "barra": [
    { "vista": "plugin", "nombre": "Today" },
    { "vista": "chat", "nombre": "Assistant" }
  ],
  "colores": { "claro": { "acento": "#b4451f" }, "oscuro": { "acento": "#f0936b" } },
  "instrucciones": "You are talking to someone who runs a hair salon. Answer briefly and without talking about code."
}
```

- `barra`: 1 to 3 entries, in order; the first is the home one. `vista`: `plugin` (your screen), `chat`, `feed`,
  `directo` or `tareas`. `nombre` ≤ 14 characters. What you leave out stays under “More”: a space reorders, it does not remove.
- `colores` (optional): `acento`, `fondo` and `panel`, in `claro` (light) and `oscuro` (dark). If something is not readable, it is rejected.
- `instrucciones` (optional, ≤ 1500; needs `espacio.instrucciones`): how Claude treats the person in the chats
  opened **inside** the space. The person reads them whole before installing and can remove them from a chat.
- You cannot touch the back button or change other views or plugins. Full example: “My Business”.

## Look
Use the colors already defined: `--bg --panel --line --hover --text --muted --faint --accent
--accent-soft --on-accent --ok --urgent --s-prog --s-q`, and `--font`, `--mono`. They work in light and
dark. 1 px `--line` borders, radius 6 (buttons) or 12 (cards), no shadows. It has to look good
on a 390 px phone. Write without technical jargon.

Paint with `textContent`, not `innerHTML`, everything that comes from tasks or stored data.

## Before calling it done
1. `bandeja plugin comprobar <this folder>` with no errors, warnings or tips.
2. Publishing is the person's decision, from “Plugins” → “Publish” or `bandeja plugin publicar` in their
   terminal (you cannot confirm it). It is public unless they choose private.
