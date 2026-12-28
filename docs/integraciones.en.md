# Integrations, images, Gmail, Codex and OpenCode

[← README](../README.md) · [Español](integraciones.md)

## Integrations and Gmail

With the `bandeja.integraciones_ext:extension` extension (`extensiones = [...]` in the config), the **Integrations** tab stores the keys and accounts you add: **OpenCode** (Zen and Go), **Gmail** and, if another extension provides them, voice providers (image ones come with `bandeja.imagen_ext`, below) with their monthly cap in euros. The keys go to a JSON with 0600 permissions in a 0700 secrets folder (by default the one of `opencode_claves`; `[ext.integraciones] ruta = "…"` changes it and `prohibidas = ["~/repo"]` keeps it from landing inside a repo); the web only sees the last 4 characters and Claude sessions are denied reading that folder.

**Concept images.** With `bandeja.imagen_ext:extension` (together with the Integrations one) sessions gain `imaginar`: it generates 1 to 4 images at once (one per prompt, or variants of a prompt) with **OpenRouter**, **fal**, **OpenAI** or **a server of yours** ([images on your computer](imagenes-locales.en.md): free and with no key required), and leaves them as cards in Scroll Builder; if you give it an image as reference, it edits it instead of starting from scratch. You add a provider in Integrations (paste its key, choose model and monthly cap, 30 € by default) and activate it; the cost of each call is logged in `<data>/imagenes/AAAA-MM.jsonl` (`[ext.imagen] registro = "…"` changes it). The cap is checked **before** calling and sessions cannot edit that log. PNGs go to `/tmp/bandeja-imagen/<day>` (`BANDEJA_IMAGEN_SALIDA` changes it).

**Gmail** is connected with your email and a Google **App password** (two-step verification and <https://myaccount.google.com/apppasswords>; no Google Cloud). Sessions gain three tools: `correo_buscar` and `correo_leer` (read only: they mark nothing as read; what is read is third-party content and carries a warning) and `correo_enviar`, which **does not send**: it leaves the draft waiting for your “Send” button on the Gmail card (up to 10, they expire after 7 days; only what you saw goes out, checked against the text's fingerprint). Known limit: the app password gives Google access to the whole mailbox, and a session that runs code could reach the key file (the path denial is best effort).

To add your own paid providers, an extension declares `Extension.integraciones = lambda n: [Integracion(...)]` (models, cap, how to measure spend and how to test the key; see `integraciones.py`).

## Models on your computer (Atomic Chat, Ollama)

They take no key and are not added: Scroll Builder asks `http://127.0.0.1:1337/v1` (Atomic Chat) and
`http://127.0.0.1:11434/v1` (Ollama) which models they serve. Another address: `BANDEJA_ATOMIC_URL` or
`BANDEJA_OLLAMA_URL`. They run with `opencode`, so the model has to know how to use tools; with
Ollama raise the context (`OLLAMA_CONTEXT_LENGTH=32000`). Embedding models and Ollama's `cloud`
ones are not listed.

## Codex as the engine for some runs

With your ChatGPT subscription, through OpenAI's official CLI (`npm i -g @openai/codex`, or the
path in `$BANDEJA_CODEX_BIN`). You connect it in the computer's terminal with `codex login`; Scroll Builder
asks for no key, does not read or copy `~/.codex/auth.json` and removes `OPENAI_API_KEY` from the environment so
you are not charged per use.

- **Where it works.** Only in “Conversation” and “Text summaries”: the other types have to
  deliver (commit, internet or board) and neither Settings nor the server lets you assign them to Codex.
- **How to choose it.** In Settings → Models, as primary or as secondary (“If it runs out”) for the
  task; at the top, for both at once. With Claude as primary and Codex as secondary, new
  conversations start with Codex when Claude reaches its limit. The names are given by the
  CLI itself (`model/list`); “Default model” (`codex/default`) uses the one the CLI ships with. When signed
  in, “Codex” is also a group in the chat's model selector.
- **Limit.** If your plan's limit runs out, its models are set aside until it renews.
  - If the model had not done anything, the same message moves on its own to the next one on the list.
  - If it had already answered or touched something and the next one does not share its history, the run stops, says
    so and offers “Continue with …”, which tells the next one what has been done (it does not repeat the message).
  - A conversation is not left without a way out: the next message uses the next free model on the
    list and, if none is left, Claude, with what has already been discussed.
- **Permissions.** Its commands write only in the project folder and in a temporary one of the
  run (not in `/tmp`), with no network and no approvals. It is denied reading Codex's credential and config,
  Scroll Builder's secrets, its database and whatever extensions or `claude_settings` deny with `Read(…)`.
  It does not load your `~/.codex/config.toml`, your rules, plugins or connectors.
- **Stop** also kills the commands Codex launches separately, and deletes the empty `.git`,
  `.codex` and `.agents` folders its sandbox may leave in the project.

**Limits compared with Claude.** A Codex run:

- cannot ask questions with buttons, show visuals or use the other Scroll Builder
  tools (`mcp__bandeja__*`), or ask you for permissions; hooks, skills and your plugin do not run either;
- cannot do `git commit` (the sandbox leaves `.git` read only), `push`, `gh` or anything with network
  from its commands, or write to the board with `bandeja tablero`;
- reads `AGENTS.md` (or `CLAUDE.md` if there is none), not Claude's memory;
- is no good for conversations about a task it has to deliver.

**No project.** A “No project” conversation runs with Codex if you choose it when creating it or if it is the
first on the “Conversation” list; otherwise, with Claude. As with Claude, it only reads the chat's
attachments (plus the system minimum, the CLI itself and the `sin-proyecto` folder): it does not see your home
folder. It writes nowhere, does not use the internet and does not load the `AGENTS.md` or the
configuration of any project. The CLI does load your personal `~/.codex/AGENTS.md`:
there is no way to turn that off.

**No Claude.** If Claude Code is not installed or not signed in and Codex is, the error says so and,
if the conversation had no answers yet, offers “Continue with Codex”.

## OpenCode as the engine for some runs

In Settings you can give each task type a **list of OpenCode models** (Zen or Go, in order):
that type runs with `opencode run` instead of `claude`, with the first model that is not used up; if
one runs out or fails, it carries on with the next in the same session. Without a list, the type runs with
Claude (there is no default proposal). You need `opencode` installed (`npm i -g opencode-ai`, or the
path in `$BANDEJA_OPENCODE_BIN`) and, except for Zen's free models, a key:

- The keys live in a 0600 JSON outside any repo, `~/.config/bandeja/secretos/opencode.json`
  (or `opencode_claves` in the config; format `{"proveedores": {"opencode-go": {"clave": "…"}}}`).
  They are saved and tested through `PUT /api/opencode/claves/<provider>` and
  `POST /api/opencode/probar/<provider>`; they never go back to the web.
- `opencode` runs with its own state (`~/.local/state/bandeja/opencode`): it does not touch your `opencode`
  login, and the model does not see the keys or Scroll Builder's data (neither in variables nor in
  linked folders). A `bash` by the model still runs as your user: use it with your own repos.
- It works in the project folder and in the same extra folders as Claude (`add_dirs`, your other projects, the temporary ones), except those that hold Scroll Builder's data or keys, and it reads the chat's attachments. Everything else is denied to it, and it carries on without it. These rules (`external_directory` and reading `*.env`) take precedence over those in the project's `opencode.json`: to open another folder, add it to `add_dirs`. It also does not open loose files from your personal Claude skills.
- An OpenCode run does not have Scroll Builder's skills or tools (`preguntar`, `mostrar`).
