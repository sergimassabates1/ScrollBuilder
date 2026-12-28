# Configuration, terminal and board

[← README](../README.md) · [Español](configuracion.md)

## Configuration

After editing the file, restart Scroll Builder (`systemctl --user restart bandeja`; on macOS,
`launchctl kickstart -k gui/$(id -u)/com.bandeja.serve`).

`~/.config/bandeja/config.toml` (or the path in `$BANDEJA_CONFIG`). Everything is optional:

```toml
port = 8790
idioma = "es"                        # "es" (if missing) or "en"; `init` writes "en" on new installs; also in Settings → Models → Language
hosts = ["127.0.0.1", "localhost"]   # add the outside name here (Tailscale, tunnel)
plugin_dir = "~/mi-plugin"           # passed to `claude --plugin-dir`; without it, your plugins
claude_settings = "~/mi-plugin/.claude/settings.json"  # optional: Claude Code settings for all projects (only their `deny` permissions)
sesion_base = true                   # optional: new conversations copy one already prepared
data_dir = "~/.local/share/bandeja"  # store, attachments and visuals
add_dirs = ["~/proyectos/_worktrees"]
max_runs_simultaneos = 3             # `claude` runs at once (3 by default); the rest wait in line
quitar_claves_api = false            # true: removes the Anthropic API keys from the `claude` environment (see below)
chat_models = ["opus", "sonnet", "haiku"]
respaldo_repo = "~/bandeja-respaldo" # optional: dumps the store here and runs git push
opencode_claves = "~/.config/bandeja/secretos/opencode.json"  # optional: OpenCode keys
# Codex takes no key here: `codex login` in the terminal (see docs/integraciones.en.md). To offer
# one of its models when starting a conversation, add "codex/<model>" to `chat_models`.
extensiones = ["mi_paquete.bandeja_ext:extension"]  # the ones from `bandeja init` and your own
voz = "local"                        # optional: default voice provider (local, groq…)
claves_path = "~/.config/bandeja/secretos/claves.json"
terminal = true                      # “Terminal” tab (on by default); false removes it
leer_cuota = true                    # minimal call to Haiku that reads the quota; false: without a recent figure, nothing starts on its own
gpu_no_congelar = ["mi-demo"]        # optional: services that dictation never freezes (see below)

[proyectos.web]
repo = "~/proyectos/web"
name = "My website"
```

Scroll Builder does not change how Claude Code signs in: it uses your session or your API key, as in the terminal.
The background service (systemd or launchd) does not inherit the variables from your terminal: if you sign in with a key,
put it in the `env` block of `~/.claude/settings.json` (or use `apiKeyHelper`), which Claude Code reads by itself,
or start `scrollbuilder serve` from that terminal. With an API key **you pay per token**;
if you have one defined but want to spend only from your subscription, put `quitar_claves_api = true` in
`config.toml`, above the first line that starts with `[` (at the end of the file it would fall inside the last
project and the app would not start). It only removes the environment variables: a key set in
`~/.claude/settings.json` (or given by `apiKeyHelper`) is not removed; delete it from that file.

`sesion_base` (`false` by default) means that, when identical launches repeat within less than an
hour, Scroll Builder prepares a base session and the following ones start by copying it
(`claude --resume <base> --fork-session`): they write much less cache when starting. The base is renewed
every 55 minutes, so a change to your `CLAUDE.md` can take that long to arrive.

`max_runs_simultaneos` (**3** by default, minimum 1) limits how many `claude` processes run at once across
all of Scroll Builder: chats and scheduled jobs over the limit wait in line (`queued`) until one
finishes. It is there so that usage stays that of one person with their subscription and does not spend your weekly limit all at once.

`gpu_no_congelar` (or `BANDEJA_OIDO_NO_CONGELAR=mi-demo,otro` in the service environment; the two
add up) lists the services or processes that are serving someone, such as a demo server or a
local model, and that dictation must never stop when it takes the GPU
(`BANDEJA_OIDO_CEDER_GPU=on`, off by default). They are patterns (regex) over the name of the systemd
unit or the process. Out of the box Scroll Builder only protects system things (Ollama, itself, the
tunnel and the desktop): you declare yours.

## GitHub: what Claude can do

`bandeja init` creates the config with all three off, on a single line:

```toml
git = { push = false, pr = false, merge = false }  # `remote = "origin"` is the remote that gets pushed to
```

To turn something on, change it to `true` **on that line** and restart: `push` is `git push` (to `main` with
code only if `pr` is off), `pr` is creating and commenting on pull requests and `merge` is `gh pr merge` (needs `pr`). Do not also add a
`[git]` table: the key would be duplicated and the config would not load. For a single project (whatever it does not
say, it inherits), at the end of the file:

```toml
[proyectos.mi-proyecto.git]
push = true
```

**Earlier installs:** without that line or a `[git]` table (or without a file), all three are
**on**. To turn them off, add the line above the first one that starts with `[` (below it, it would
be read as part of that table). If you already have a `[git]` table, change its values there.

**Git guards.** Each Claude session has two, on top of the rules. They stop the disguised forms of forcing or deleting on the remote and of removing worktrees or branches by force and, **with
`pr = true`, code pushed directly to the main branch** (`main`, `master` or whichever the remote marks). Direct pushes only carry documentation, images, audio, video, PDF, `.csv`, `.tsv` and
`.jsonl`: anything the guard does not recognise counts as code, and `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`
and `SKILL.md` count too, because they give orders to agents. If your website is generated from `.md` files, those
changes go through and can be published without a PR. The first push of a branch that does not exist on the remote goes
through whole, and so does a push when your local copy of the remote branch is missing (until you run `git fetch`). If a project does not use PRs, turn off “Open PRs”. They are guards against slips: they do not see `rm -rf`, `curl`, `gh api …/pulls/N/merge`, PowerShell,
`git clean` or git inside a script. If the push guard fails, no push goes out until it is fixed; if the cleanup guard fails, nothing is removed by force. **Codex and OpenCode run without them.**

**From the web:** in **Settings → By project** you choose, project by project, whether to push branches, open PRs,
merge them and the remote. It takes effect from the next run, without restarting, and it overrides the file (the web
does not write it: it saves it on the board). Claude cannot change it with `bandeja tablero`.

The force push and deleting remote branches are always denied. These are best-effort rules, not a sandbox,
and they do not work the same in every engine:

- **Claude:** what you do not allow is denied; an order written in another way is decided by its classifier.
- **Codex:** it runs without network, so it does not push or merge anything, whatever you say.
- **OpenCode:** the same orders are denied, comparing only their text. A script, an alias or the
  OpenCode configuration of the project itself can get around them. Checked with OpenCode 1.x: with
  V2 it is not checked that the rules apply.

## Automatic tasks

In **Settings → Models → Automatic tasks**, off by default. For each project turned on, Claude
works on its own on the ready tasks (with an AI owner, with no blockers or open questions) and another
conversation reviews each delivery. It uses your subscription.

It only does the tasks whose owner is Claude: on the card of one of your tasks, **Give it to Claude** (and **I'll do it myself** to
take it back while it is not in progress). If you stopped it, the card says “Paused: you stopped it”; if it
was left in progress with no one and no delivery, “No one is working on it now”. In both cases, **Let Claude continue** or
**I'll do it myself** with one tap. A task without an `owner` is yours. Personal tasks and
reminders are not handed over.

- **All / Priority only**, in each project turned on: with the second, only the urgent and high-priority ones start on their own, plus those needed to reach them (by default, all).
- At once: 1 (default), 2 or 3, counting reviews.
- **What goes first:** in each project, the one with the highest priority; on a tie, the one with the nearest due date
  (no date goes last), then the oldest. Those that failed the last time go behind all the others. To set a topic aside or push it forward, use **Put on hold**, **Off-limits** and **Work only on**.
- **Model:** the one set in Settings for that kind of task. On the card of a Claude task you can set another
  for it (**Automatic** goes back to Settings); this applies to the work, not to the review.
- **If a task fails, retry with Opus** (off by default; 1, 3 or 5 times a week at most):
  if the last attempt ended without a delivery, ran out of turns or budget, or the review sent it back,
  and it was due Haiku or Sonnet, the next one goes with Opus, which uses quite a lot more. One raise per
  task (for another, set Opus on its card). Stopping it, a restart, a usage limit, a Claude error or reopening it do not count. With a model set on the card or Opus without quota, it does not raise.
- If the model of a task has no quota, that task waits (its card says so) and the next one starts.
- It starts nothing once you reach 50, 70 (default) or 90 % of your weekly limit, with the 5 h window
  used up or without a recent usage figure. Always with Claude, not with Codex or OpenCode.
- **Split between projects** (with two or more turned on): the percentage of each one. The next slot goes to the one that is furthest behind in spending for the week (only automatic tasks and their reviews count).
  Without a choice, equal parts. If one has nothing ready, its share is used by the others; at 0 % nothing of its starts, and one just turned on gets an equal share anyway.
  0 % always applies: if turning off another leaves all the turned-on ones at 0 %, nothing starts and Settings says so. With only one project turned on, the share does not apply. “Ask me every week” (off by default)
  puts a card in the Feed to confirm or change it; it uses no subscription.
- **Why nothing happens:** Settings lists, per project, the tasks that do not start and their reason; “Live” says the brake or, with no list, how many there are of each cause; the card of a delivery not yet reviewed says why (“Not reviewed. …”).
- **Spread the limit over the week** (off by default): when on, it also starts nothing if you have already
  used the share of the limit that corresponds to that point of the week (on the first day, one seventh).
  It needs to know when your week renews; without that date it starts nothing.
- 3 work attempts per task and 3 reviews per piece of work; on reaching them, it asks you. Whatever
  you answer, the task stays yours (there are no more attempts unless you give it back) and a new
  count starts. Every conversation that got to work counts, whatever made it fail. One
  that never got there does not use up an attempt: with no Claude session there is no cap, and for any other cause, on the tenth, it
  asks you.
- After a failed attempt, the task waits 10 minutes and goes behind the others.
- If the installation fails (no session, no Claude, usage limit or a core error), it starts nothing
  for 15, 30 and up to 60 minutes, until something finishes well. Settings says why it is stopped.
- Nothing stays “in progress” with no one on it: after 10 minutes it goes back to the queue. If someone else (a chat, a terminal)
  picks it up after the last automatic run, that is respected as long as its heartbeat is less than
  24 hours old.
- If you write in a conversation of the task (“Talk about this task”, whoever opened
  it), it is yours: for 24 hours from your last answered message it is not handed back and nothing else is launched
  on top of it, unless you give it back or there is a delivery to review. If you stop your message,
  it stays paused until you give it back. Your own work does not use up attempts. Answering what it
  asked you with a button does not count: that is carrying on.
- An automatic task cannot give tasks to Claude: what it creates stays for you. It only changes status and
  project on its own task and on the ones it created; on the rest it reads and takes notes, without removing
  what makes them wait (“Someday”, other tasks, their start date, the question for you or the tasks of a plan), nor starting again what you stopped.
- `bandeja tablero` knows that the order comes from an automatic task through the `BANDEJA_SESSION` variable
  and, on Linux with systemd, also through the scope it runs in, so removing the variable is not
  enough. On macOS and without systemd only the variable counts. It is not isolation: whoever runs code
  on your computer can get around it.
- An “Off-limits” or “Put on hold” set while Claude is working on the task stops it: it is left half-paused and the card says why. Remove the order and press **Resume** so that it carries on in the same conversation. Nothing already delivered is cut, nor a task where you have a
  message in progress. “Pause” (a project or everything) cuts nothing by itself; after **Pause everything**,
  **Stop that too** does cut the automatic tasks and reviews in progress, and **Resume everything** brings them back.
- Turning a project off does not cut what is in progress: it finishes reviewing it.
- Each conversation has the same permissions as one of yours, including the GitHub ones and the “Yes,
  always” answers you have given. On old installs without the `git` line, push, PR and merge are
  on: check it ([above](#github-what-claude-can-do)) before turning these on.

## Subscriptions

The header shows a ring for each connected subscription; there is nothing to configure in
`config.toml`.

| Subscription | When it appears | Where the % comes from |
|---|---|---|
| Claude | Always | The limits notice Claude Code emits |
| OpenCode Go | With its key saved in Settings → Models | OpenCode's `/go/v1/usage` |
| Codex | With `codex` installed and a ChatGPT sign-in (not with an API key) | `codex app-server`, its official CLI |

OpenCode Go and Codex are queried at most every 5 minutes and only with the web open. Scroll Builder
does not read Codex credentials. If `codex` is not on the service's `PATH`, point to it with the
`BANDEJA_CODEX_BIN` variable. With no figure from a provider it says “No data”; it is not estimated.

The primary one (Claude by default) and the hidden ones are chosen in the ring panel and saved in the
store (`config/suscripciones`). It is the one shown first and in the chart; which engine runs each task
is chosen in Settings → Models. OpenCode Go and Codex history (for the chart) starts being
saved when Scroll Builder queries them.

## Terminal

The **Terminal** tab (under “More”) opens a real shell on your computer inside the web: up to 4
terminals at once, each in your home folder or in a project repo, and they stay alive if you
reload the page or come back from your phone (on touch screens you get Esc, Tab, Ctrl and arrows).
It is the same as sitting at the computer, so it is behind the same username and password as everything
else; if you do not want it, `terminal = false` in the config. They shut down on their own after 8 h without use and when
the server stops. It ships [xterm.js](https://xtermjs.org) (MIT) in `web_terminal/`.

## The task shows its branch and its PR

With a project whose `origin` is on GitHub and `gh` signed in, every 5 minutes the branch, the PRs and the commits that carry the code of a task (in the branch, the message or the PR title) are read, and the card shows how far it has got. It only looks: no `fetch`, no push, no merge. To read it now: `bandeja tablero github`.

A task with a PR not yet merged does not move to done. If you also say where the copy that runs in production is, it does not move to done until the merge is in that copy either (it is a clone of the repo that updates your deployment):

```toml
[proyectos.mi-proyecto]
repo = "/ruta/al/repo"
name = "Mi proyecto"
despliegue = "/ruta/de/la/copia/en/produccion"
```

If that folder does not exist or is a clone of another repo, it is ignored (the log says so) and merging is the end. If the project is Scroll Builder itself installed from GitHub, you do not need it: the installed version is checked.

Without `gh`, without a session or without network, the last thing read is used; if nothing was ever read, nothing is blocked.

## Board from the terminal

`bandeja tablero get|list|query|set|update|delete|batch` reads and writes the store the way sessions
do (every write on an existing document takes `--if-version`; code 3 = conflict).
