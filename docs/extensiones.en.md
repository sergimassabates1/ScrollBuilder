# Extensions and making it yours

[← README](../README.md) · [Español](extensiones.md)

## Plugin or extension

| | Plugin | Extension |
|---|---|---|
| What it is | A view in an `index.html` file and, optionally, skills for the chat | A Python package |
| Sharing | Yes: published and installed from Scroll Builder | By hand |
| What it can do | What it declares and the person accepts; no internet | Everything your user can do |

**Start with a plugin.** You only need an extension to add routes, scheduled jobs or providers.

### Create and publish a plugin

```bash
scrollbuilder plugin nuevo gastos      # creates the folder with an example that already works
scrollbuilder plugin comprobar gastos  # says what is missing
scrollbuilder plugin publicar gastos   # public; with --privado, only for you
```

Or on the web: “More” → “Plugins” → “Create one”, and you ask Claude for it.

- The plugin appears under “More” and can be pinned to the bar, like any view.
- `bandeja-plugin.json` states the name, the license (MIT by default) and the permissions: `tareas.leer` (see your
  tasks), `chat.proponer` (suggest a message for the chat, which you open and send), `chat.escuchar` (Claude passes it
  what you say about its own subject; the plugin does not see the conversation) and `gastos.leer` (your Claude plan and the spend of your
  integrations). Saving its own data needs no permission.
- **Skills:** with the `chat.skills` permission, the plugin ships `skills/<name>/SKILL.md` (the Claude Code format) and Claude
  uses them in your chats, with or without a project, when they are relevant or when you type “/”. Before installing, you read each one in full;
  the one you accepted is the one that counts. They do not work in conversations with OpenCode.
- **Data:** with `datos.ver`, Claude looks at what the plugin stores when you ask about it; with `datos.cambiar`, it also
  changes it when you tell it to. Only in chats without a project and only the lists you accepted. With Codex, not for now: it does not receive the plugins' rules or the space's instructions.
- **Space:** a plugin can change the menu, the home screen, the colours (`espacio.interfaz`) and how Claude treats you
  in the chats you open inside it (`espacio.instrucciones`). See “Spaces”.
- Inside the page you have `bandeja.tareas()`, `bandeja.leer()`, `bandeja.guardar(datos)` and
  `bandeja.proponer(texto)`.
- It is published to **your GitHub account**, with [`gh`](https://cli.github.com/) signed in. First you see the list of
  files, and it is not published if there are keys, email addresses or paths from your computer.

- Each public version creates a GitHub release (`v1.0.0`) with a small file, `bandeja-plugin-instalado.txt`: it is
  the one that counts installs. Bump `version` in the manifest when you publish changes.

### Installs and stars

- **Installs:** when you install a plugin for the first time, Scroll Builder downloads that file and GitHub adds one. Updating does not
  add one. Nothing of yours is sent; the publisher only sees the total. It is indicative: anyone can download it by hand.
- **Stars:** they add up in Scroll Builder and no GitHub account is needed. The ones with yours appear first. When you press it,
  which plugin it is and a random tag are sent, without your name; when you remove it, the star is deleted. Offline, it is saved and sent later. The
  star on a plugin of yours that is not published does not leave your computer. The total is indicative. More in [privacy](privacy.md#plugin-stars).

### Install someone else's

At the top of “Plugins” you get the **recommended of the week**, which come with Scroll Builder. A plugin does not go out to the internet: if
it needs Claude to work for it, it suggests a message and Claude leaves the result with
`scrollbuilder plugin entregar <id> <file.json>`; the plugin reads it with `bandeja.entregas()`.

“More” → “Plugins”: search the catalogue (the public GitHub repositories named `bandeja-plugin-…` or tagged with that topic) or paste an address.
You see what it will be able to do before installing. **Nobody reviews plugins:** their screen runs isolated and without internet, but
it gives permission to read your tasks only if you trust its author. A **skill** is more delicate: it is instructions for Claude,
which works with the permissions of your chat. Read it first. You keep the version you saw until you update it.

### Spaces: make Scroll Builder your own tool

A plugin with a space turns the app into something else: “My Business”, which is among the recommended, turns it into a diary with
appointments, clients and cash. Installing it changes nothing; you turn it on with **“Use its space”**, and only on that device.

- **Going back:** “Back to Scroll Builder”, at the bottom of the bar. Everything is as it was, with your other plugins.
- **If something goes wrong:** open the app adding `/#normal` to the address. If the space's screen freezes, the next time
  it opens without it.
- **Uninstalling it** also takes you back to the usual. Its data is kept unless you choose to delete it.
- **What it cannot do:** remove views (they stay under “More”), cover the back button, or change other plugins or your data.
- **Its instructions** are text for Claude, which works with the permissions of your chat: read them first, like a skill. They only
  apply in the chats you open inside it; the chat label shows them and lets you remove them. They do not work with OpenCode.

## Extensions

An extension adds things without touching the core: API routes, web tabs, collections
that the web refreshes, scheduler jobs, providers (voice, images…), rules for the
prompt of each session and environment variables of each run. It is a Python module with an
`Extension` object (or a `(cfg) -> Extension` function):

```python
from pathlib import Path
from starlette.responses import JSONResponse
from starlette.routing import Route
from bandeja.extensiones import Extension, Nucleo, Trabajo, Vista


def rutas(n: Nucleo):
    @n.protegido(False)  # con login; True si además escribe (pide CSRF)
    async def hola(request):
        return JSONResponse({"hola": len(n.store.list("tasks"))})

    return [Route("/api/hola", hola)]


async def cada_hora(n: Nucleo, ahora) -> bool:
    return False  # True si hizo algo


extension = Extension(
    nombre="hola",
    rutas=rutas,
    vistas=[Vista(id="hola", nombre="Hola", script="hola.js")],
    estaticos=Path(__file__).parent / "web",  # se sirve en /ext/hola/
    trabajos=[Trabajo("saludo", cada_hora, cada_minutos=60)],
    reglas=["Responde siempre en español."],
)
```

The view (`web/hola.js`) registers itself on the web:

```js
BandejaExt.vista("hola", {
  montar(donde) { BandejaExt.api("/api/hola").then((r) => { donde.textContent = `Tareas: ${r.hola}`; }); },
});
```

If your extension already launches board tasks its own way, declare it with `Extension(lanza_tareas=True)`:
the built-in [automatic tasks](configuracion.en.md#automatic-tasks) do not run and their controls in “Live”
does not appear. And if it already fills in the branch and PR of the tasks, `Extension(sigue_git=True)` turns off the built-in
[GitHub reading](configuracion.en.md#the-task-shows-its-branch-and-its-pr) and its closing rule.

### Where your view shows up

- **Under “More”**, the view finder (Ctrl K or Ctrl Shift P): it is always there, with nothing to do. On the
  desktop it opens in a reduced panel; on a phone, full screen.
- **In the sidebar**, full screen, if you pin it with the pin (saved on that
  device). To have it pinned from the start: `Vista(..., fijada=True)`. Each person
  can remove it.
- **Inside “Live”**, with `BandejaExt.seccion("directo", { id, titulo, resumen, montar })`. With `titulo`
  it shows as a folded line and is mounted when opened. `resumen()` returns the short text of that
  line; call `BandejaExt.resumen(id)` when it changes to repaint it. With `orden` lower than 20 it goes on top, always visible: only for controls.

- **As a section of “Meetings”**, with `BandejaExt.seccion("reunion", { id, titulo, registro })`:
  its own log with the same search, a list by day and a reading view. `registro` takes `coleccion`
  (the store one: if it changes, it reloads), `buscar`, `listar()`, `leer(id)`, `pintar` and, if you want to search inside, `encontrar(texto)`; the full
  example is that of the meetings themselves, in `reunion_web/reunion.js`.
- **Under “Plugins”, as a built-in plugin**, with `Vista(..., plugin="What it does, in one sentence")`: the
  person sees it under “Installed” and can turn it off (its routes remain; the view disappears).
- **In no menu**, with `Vista(..., interna=True)`: a page of yours, for maintenance, that only
  opens by its address (`/#id`). Hidden is not protected: anyone signed in can open it.

If your extension already turns on a demo its own way, provide it with `Extension(demos=lambda n: [...])`
(`bandeja.demos.DemoPropia`) and it will show in [Demos](demos.en.md), in its project's row. One more step in
“Start here” is added with `BandejaExt.primerPaso({id, titulo, listo, hecho, cuerpo})`, and a
Settings tab with `SBAJ.anadir({id, nombre, nodo, montar})`.

“Live” comes with “Waiting for you” and “Working now” built in. To adjust them to your team, use
`Extension(directo=Directo(...))`: `yo` (the name the person appears as when a task is theirs),
`por_que` (your own “why it does not start”, if you launch tasks your own way), `toca` (when a reminder
enters “Waiting for you”) and `mandos` (`Mandos`: how to stop, resume and pause with your launcher, for “Automode” and “Paused”; with `lanza_tareas` and without them, they do not appear). What you do not give stays as the built-in version.

In Settings › “By project” (visual identity and git) you add data with `Extension(ajustes_proyecto=AjustesProyecto(...))`: `detalle(nucleo, id, ficha, detalle)` adds keys to `GET /api/proyectos/<id>`, `fila(nucleo, id, ficha)` to each project in the list, and `solo_tablero=True` leaves out the projects with no sheet on the board. The blocks go on the web with `SBPP.bloque({ id, orden, pintar(ctx) })` (identity is at 20 and GitHub at 40) and their texts are changed in `SBPP.textos`. No screen yet: `POST /api/proyectos/nuevo` `{nombre, origen: "cero"|"empezado", tipo: "empresa"|"personal", unidoA?, idea?, madre?, carpeta?}` creates the whole project, `GET /api/proyectos/<id>` returns `origen`, `tipo`, `idea` and `unidoA`, and `PUT /api/proyectos/<id>/ficha` `{if_version, cambios}` corrects them.

Settings › “Checks” has “On this computer” (`bandeja.comprobar`) at the top and below it reads the GitHub Actions of each project's repo and only looks. On the web, `SBCI.bloque({ id, orden, pintar(ctx) })` adds a block (runners go at 10, the current-status one at 20 and the workflows at 50; with the same `id` it replaces the built-in one, and with `nodo` it stays fixed at the top) and `SBCI.textos` changes the texts. If your installation reads its own data, `Extension(sirve_ci=True)` removes the built-in route and you provide your own `GET /api/ci`, which can start from `bandeja.ci.leer`.

**Cancelling a task** is also built in. `directo.yo` is also the name that signs the cancellation
(without it, “you”), and `Extension(al_cancelar=cancelar.Reglas(soltar=...))` changes how the task that gets closed is written, so that it releases in the same transaction something it had taken.

`BandejaExt.hablarDe({campo, id, scope, titulo, cabecera, vacio, ruta})` opens (or reopens) the conversation tied to
something of yours (`session.data[campo]`); the first message goes to your `ruta` (`{texto, adjuntos}` → `{session, run}`), which
creates the session, sets that field and adds the context.

For views that appear or disappear without reloading: `BandejaExt.anadirVista(…)` and `BandejaExt.quitarVista(id)`; `BandejaExt.borrador(texto)` opens a
chat with the text filled in, without sending it.

Make it fit: the panel is up to 980 px wide and the phone, 390.

An extension's own settings go in `[ext.<nombre>]` in the config and are read with
`nucleo.ajustes("<nombre>")`.

## Make it yours and keep it up to date

Scroll Builder is a **starting point**: you can change it and still receive new improvements.
- **Your stuff lives outside the core** and an update does not touch it: the configuration
  (`~/.config/bandeja/config.toml`), your data (`~/.local/share/bandeja`) and your additions as
  **extensions** (tabs, voice or image providers, rules for Claude, scheduled jobs). Ask
  your Claude to “add X” and it will use the `adaptar-bandeja` skill.
- **If you want to change the core**, fork or clone it, install it in editable mode
  (`uv tool install --editable .`) and work on your own branch; `main` only follows the official repository.
- **What is local and what is not:** dictation, meetings and listening run on your computer (`bandeja[voz]`,
  `bandeja[reunion]`) or with a cloud provider you choose (Groq, OpenRouter, OpenAI or another; Settings →
  Voice). The keys stay on your computer.
- **Updating:** each version comes with `CHANGELOG.md` (what changes and what to check) and `ACTUALIZAR.md`, the
  brief you give your Claude to merge the new version with your branch, check that everything passes and
  leave the restart to you. `bandeja --version` says which one you have.
