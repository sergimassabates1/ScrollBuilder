# Scroll Builder guide

[← README](../README.md) · [Español](guia.md)

Everything that does not fit in the README.

## Away from your desk

What works today, and what you set up once:

1. **Keep your computer on** and connected. Claude runs there, not on your phone.
2. **Turn on remote access** in **Settings → Access**. To get in
   from away from home, use Tailscale, installed on the computer and the phone, or a Cloudflare tunnel
   with your own domain. A temporary Cloudflare address can take several
   minutes to start answering, switches off when the app restarts, and you have to turn it on again
   at the computer. All of them give you HTTPS, which the browser requires to
   use the microphone.
3. **Set up dictation.** Pick one:
   - **On your computer** (free, the audio stays on your machines): the installer asks; if you said
     no, [add it later](#install). The first time you dictate it downloads a 490 MB model; it runs on the CPU, uses about 1.5 GB of memory while you dictate and handles Spanish and English.
   - **A cloud service** with your own API key (Groq, OpenRouter, OpenAI or a compatible one). The
     app asks the first time you dictate. Your audio goes to that service, which may charge you.
4. **Talk and decide.** Tap the microphone, speak, send. When Claude asks something, tap an answer.

Nothing is read aloud: you read the replies on the screen.

## First use

A new install, with no projects or chats yet, first shows a **welcome screen**: it finds your projects
by itself, analyses the one you pick (it tells you first what it will send to Claude) and proposes three
goals. You can skip it; add `?bienvenida` to the address to see it again ([details](primer-uso.en.md#the-welcome)).
After it, **Chat** shows a short guide, **Start here**:

1. **Ask something without a project.** Claude can only search the web and read the files you attach. It
   can also [create a project](#create-a-project-from-a-chat) if you ask.
2. **Add a folder from the web** (from the guide, or with **See more → Add a folder** above the chat box; **+** creates a project by talking about it). It suggests your git repositories and accepts
   other folders. Claude can read and change what is inside. No restart needed.
3. **Connect your phone with a QR code.** In **Settings → Access**, turn on
   Tailscale (private to your devices) or a Cloudflare tunnel, press **Connect a phone** and scan the code. It works once and expires after 10 minutes. `scrollbuilder movil` shows it in the terminal (Linux).
4. **Connect GitHub** (optional, skippable). Needed to publish plugins and, once you turn it on (see
   [Security](#security-and-privacy)), to let Claude push code and open pull requests. It checks five things and shows the command for whatever is missing:
   git and [`gh`](https://cli.github.com) installed, signed in (`gh auth login`), git able to push
   (`gh auth setup-git`) and your git name and email.

`scrollbuilder init` also turns on the Feed for pending decisions, integrations and image generation.

### Create a project from a chat

In any conversation with Claude, with or without a project, ask in your own words: “create a project called
Book Club that builds a sign-up website, with 10% of the week”. The name and what you want are enough; the
GitHub repository (one that already exists) and the limit are optional.

- **What it does:** creates the folder next to your other projects (or clones the repository there), sets the
  limit, starts the first conversation with your request and leaves you a card with **Open conversation**.
- **When it asks first:** in a chat with no project where websites, files or tasks have been read. What was
  read could ask for the project on your behalf, so you see the full request and nothing is created until you
  press **Create project**. Inside a project it does not ask: Claude can already work on your computer there.
- **When it cannot:** in automatic tasks, with Codex or OpenCode, and in projects set to “Project folder
  only”. If you ask for a limit and there is not enough usage to work it out (it takes 10% of
  this week or the previous one), it tells you and creates nothing.

### Remove or restore a project from a chat

Ask the same way: “remove the Book Club project” or “restore Book Club”. A card **always** appears, inside a
project too, with its name and folder: nothing is done until you press **Remove project** or **Restore
project**. Its folder, chats and tasks are not deleted.

You cannot remove the project of the conversation itself (ask from another chat or do it in
**Settings → By project**) or one with conversations working. It is not available in automatic tasks, with
Codex or OpenCode, or in projects set to “Project folder only”.

## Requirements

- Linux, macOS, or Windows with WSL2 (native Windows is not supported).
- curl. A fresh Ubuntu desktop does not have it: `sudo apt install curl`.
- git, [uv](https://docs.astral.sh/uv/) and [Claude Code](https://code.claude.com/docs/en/overview). If they are
  missing, the installer offers to install them (it needs a terminal).
- uv downloads Python (3.13 or newer) if you do not have it.
- Your own Claude account: a paid plan, or an API account.

## Your Claude account and plan

- Scroll Builder does not include or modify Claude Code. It runs the one installed on your computer (by you,
  or by Anthropic's official installer if you say yes during setup), with your own sign-in, and does not read
  or store your credentials. **One install per person**; do not share an account.
- **Check your plan's terms, especially for work use**
  ([Claude Code legal and compliance](https://code.claude.com/docs/en/legal-and-compliance),
  [consumer terms](https://www.anthropic.com/legal/consumer-terms)). This is not legal advice.
- **Anthropic can change its terms and limit or suspend your account without notice.**
- **API keys work too.** Scroll Builder does not change how Claude Code signs in. With `ANTHROPIC_API_KEY`
  set, Claude Code uses it and **you pay per token**, including titles and automatic work. The background
  service does not inherit your terminal's variables: see [configuration](configuracion.en.md).
- It can **use up your plan limits faster than the terminal does** (extra instructions, automatic
  titles, several conversations at once, automatic resume).

## Install

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

It checks your system, asks before installing uv, installs Scroll Builder and runs `scrollbuilder init`, which asks
for a username and a password (12+ characters). If git or Claude Code are missing, it offers to install them and asks first (sudo only for git;
Claude Code with Anthropic's official installer, unmodified); you sign in yourself on Anthropic's page.
Without a terminal or with --no-interactive it installs neither and tells you what to run. Running it again updates Scroll Builder and leaves your
configuration alone. Options go after `sh -s --`: `--voice`, `--no-voice`, `--dry-run`, `--uninstall`, `--help`.

**Started on your phone?** At `https://scrollbuilder.dev/start/` (once the new version is published) you choose a
username, language and AI preference (Claude, Gemini or Codex), with no projects, GitHub or Tailscale. You finish by going straight into your account
app, with or without a computer. If you would rather install on a computer right away, its computer-link option
opens `/start/#pc=CODE` with this command and `--setup=CODE`, bringing username and language and creating no
projects. Never a password. Older links that saved projects only offer them if you confirm.

**Prefer to read it first?** Download it, read it, then run it:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh -o scrollbuilder-install.sh
less scrollbuilder-install.sh
sh scrollbuilder-install.sh
```

**By hand, with uv:**

```bash
uv tool install git+https://github.com/sergimassabates1/scrollbuilder
claude auth login    # skip it if Claude Code is already signed in
scrollbuilder init
```

`scrollbuilder init` checks the requirements, creates the configuration and your web user, installs
autostart (systemd user service on Linux and WSL2, launchd on macOS) and opens
<http://127.0.0.1:8790> if there is a desktop (if another program uses that port, it takes the next free one
and `init` tells you). If your shell cannot find `bandeja`, run
`uv tool update-shell` and open a new terminal. `scrollbuilder doctor` tells you what is wrong and how to
fix it.

To add on-device dictation to an install made with the script (about 400 MB more, plus the model):

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh -s -- --voice
```

By hand, with uv:

```bash
uv tool install "bandeja[voz] @ git+https://github.com/sergimassabates1/scrollbuilder"
```

WSL2 needs systemd for autostart: add `[boot]` and `systemd=true` to `/etc/wsl.conf`, then run
`wsl --shutdown` from Windows. Without it (or in a container), Scroll Builder is installed all the same:
start it by hand with `scrollbuilder serve`.

WSL2 shuts a distro down seconds after its last window closes, even with systemd services running.
`scrollbuilder init` keeps it on by leaving a `wsl.exe` process open while Scroll Builder runs
(`bandeja-wsl.service`), so you can close the Ubuntu window. If you installed it before this, run
`scrollbuilder init` again. After restarting Windows (or `wsl --shutdown`), open Ubuntu once: nothing
starts it for you. A PC that sleeps does not answer either. To let WSL shut down, stop the app:
`systemctl --user stop bandeja`. If `scrollbuilder doctor` says it cannot keep it on, leave the
window open (minimized is fine).

**About the name:** the app is Scroll Builder, formerly Bandeja. `scrollbuilder` and `bandeja` are the same
command. The package, service and folders are still called `bandeja`, so existing installs keep
working.

## What it does, and what it does not

**It does:** chats that stream the work of `claude -p`, with resume after interruptions; questions
with buttons; a task board, with a cleanup that suggests what is surplus (you decide); attachments and visuals; push notifications; voice dictation (optional,
on your computer or through a provider you choose); a web terminal. In Settings › “Checks” you test on
your own computer, without GitHub, that a project still works; if it is on GitHub, below it shows, view only, its GitHub Actions runs and self-hosted runners (using `gh` and
your GitHub session). It comes with a Feed
for pending decisions, Gmail, image generation and a Meetings plugin: transcribing needs the `voz`
extra, and capturing the audio of a call on the computer needs Linux with PipeWire. Your own tabs and
jobs are optional extensions. OpenCode can run some task types instead of Claude.

If you turn on the **Advisor** (Settings › “Advisor”, off by default), you get a pinned chat where you
can ask how everything is going and what's worth doing. With each message it receives your projects,
goals, tasks, what is waiting for an answer, the split and what has been spent; it proposes how to split
the week, a task's priority or a focus on a goal, and nothing is applied unless you accept it. It has no
tools that change anything and no internet access. Each message uses your subscription (shown in
“Usage”); it can also write to you on its own, at most once every seven days, if you turn that on.

**Graphics card:** with one (Linux; AMD or NVIDIA), `bandeja gpu usar --gb <GB> -- <command>` makes the
jobs that use it take turns: one at a time, not starting when it does not fit in memory, and the turn is
freed if the process dies. `bandeja gpu estado` shows who has it. There is one turn per machine, even with
several cards (the one with the most memory counts), and only what goes through the command respects it. The turn is freed when the command ends, even if it
leaves background processes. With an NVIDIA card, if `nvidia-smi` does not answer it waits: it never
starts blind.

**Stuck tasks:** Live shows the ones that will not move on their own (nobody behind them, failed, blocked
by something cancelled, answered and still stopped), with the reason and, in most cases, a button. With
automatic tasks on, a task with nobody behind it goes back to the queue on its own (after 24 h with no
sign of life; 2 h if its conversation is here, has ended and the task has no heartbeat from the last
24 h). While one of its conversations is running or queued it is left alone.

**It does not:** replace Claude Code (it drives the one you installed), include a model or a
subscription, serve several users, or work while your computer is off or asleep.

## Security and privacy

Read this before installing: **this app lets Claude run commands on your computer.**

- **Local by default.** The server listens only on `127.0.0.1`. It is reachable from elsewhere only
  if you turn on remote access or link your account, and then it asks for your password or, if you linked it,
  your account: protect that account with two-step verification. A Cloudflare address is on the
  public internet, so use a strong password. Login is blocked for 15 minutes after repeated failures.
- **Claude Code runs in `auto` permission mode:** nobody is asked for each action. Allow and deny
  rules apply and Claude Code's classifier decides the rest. By default a session in a project can
  read files, edit inside your project folders, the app data folder and `/tmp`, commit, and run the
  project's tests with `uv run pytest` (which executes project code) without asking. Most other
  commands, such as running a script, are left to Claude Code's classifier. **Pushing, opening and
  merging pull requests are off in a new install.** These rules are best effort, **not a sandbox**: treat it like leaving
  Claude Code working unattended with your user account. `permission_mode` in the configuration can
  be set to `acceptEdits` or `dontAsk`; `bypassPermissions` is not offered.
- **Without that setting, a session can read files on your computer**, not only those in your projects. The app denies
  sessions its own login, keys and secrets folder, but that protection is **best effort**: a program
  a session runs could still read them. Do not install it next to data you could not afford to leak.
- **You can let Claude see only the project folder.** In **Settings → Project folder only → On**
  (off by default; applies to every project from the next reply).
  - **What it closes:** Claude reads, creates and edits files only in the project folder, and reads
    what you attach (attachments from all chats). It has no terminal, so it runs no programs and no
    git. Anything not allowed is denied without asking. Your Claude Code settings and the repo's are
    not loaded, nor hooks, other connectors (MCP) or plugins. It cannot write to `.git`.
  - **What you lose:** running tests or the app, pushing to GitHub, moving board tasks, subagents and
    skills. Automatic tasks do not start, get reviewed or resume (Settings says why). Codex and
    OpenCode do not answer in any chat, including chats with no project. If the project folder is
    your whole home folder (or contains it), nothing is launched.
  - **What it does not close:** chats with no project stay as they were with Claude (web,
    attachments and [creating a project](#create-a-project-from-a-chat) if you ask). Claude Code keeps some of its own files readable (skills, plugins, agents and notes in your Claude folder). Claude still searches and opens web pages, and what it reads in the
    folder goes to Anthropic as in any chat. Files it writes in the folder run with your permissions
    if you run them later. What is already in a conversation stays in it. A reply already running
    finishes as it started. This is not an operating-system sandbox: it is Claude Code's permissions.
  - **Tested on Linux and macOS 15 (Intel Mac)**, with Claude Code 2.1.358. On Linux, with a real
    session (`uv run python tests/real_solo_carpeta.py` repeats it with your account); on Mac, with
    the same program and a script standing in for the model
    (`uv run python tests/medir_solo_carpeta_sin_sesion.py`, no account and no usage).
- **GitHub is off until you turn it on.** `scrollbuilder init` writes this line to `config.toml`:

  ```toml
  git = { push = false, pr = false, merge = false }
  ```

  To allow something, change it to `true` **on that line** and restart the app: `push` is `git push`,
  `pr` is creating and commenting on pull requests, `merge` is `gh pr merge` (needs `pr`). Do not add
  a `[git]` table as well: the configuration would not load. A project can have its own values under
  `[proyectos.<id>.git]`. Force pushes are always denied. With `pr = true`, Claude sessions also do not
  push **code straight to the main branch** (`main`, `master` or the one the remote marks); docs still
  go through. If a project does not use PRs, set `pr = false` (or turn off “Open PRs” in Settings → By
  project) and it pushes to `main` as before. It guards against slips, it is not a vault: protect the
  branch on the remote too. If the guard fails, Claude pushes nothing until it is fixed. **Codex and
  OpenCode run without this guard.**
  Only docs, images, audio, video, PDF, `.csv`, `.tsv` and `.jsonl` go straight there: anything the
  guard does not recognise counts as code, and so do `CLAUDE.md`, `AGENTS.md`, `GEMINI.md` and
  `SKILL.md`, which give agents their instructions. If your website is generated from `.md` files,
  those changes go through and may be published without a pull request. The first push of a branch
  that does not exist on the remote goes through whole, and so does a push when your local copy of
  the remote branch is missing (until you `git fetch`).
  **Not covered:** `rm -rf`, `git clean`, git inside a script or `make`, `curl` against the API,
  `gh api …/pulls/N/merge` and the PowerShell tool.
  **Installed before this change?** If your `config.toml` has neither that line nor a `[git]` table,
  all three are **on**: add the line above the first line starting with `[`.
  You can also change it per project, without restarting, in **Settings → By project**. With Codex
  nothing gets pushed or merged (it runs with no network); with OpenCode only the text of the command
  is compared, so a script or an alias gets around the permission (and with OpenCode V2 it is not verified that it applies).
- **Phone QR code.** It is a single-use key to your account: do not share it. The session it opens
  lasts 30 days and cannot be closed remotely; if you lose the phone, run `scrollbuilder usuario <name>`
  again and restart the app, which closes every session.
- **Web terminal.** After login, **More → Terminal** is a real shell on your computer. It is
  refused through the Cloudflare tunnel. To remove it, set `terminal = false` in the configuration.
- **Your Claude credentials** are not read or stored by the app: it launches the `claude` command.
- **The welcome screen.** When it opens it looks, only on your computer, at your git folders and at your Claude Code and Codex history. It opens those files only to get the working folder and the date: what you talked about is not stored or sent to anyone. When it analyses a project, it sends Anthropic (Claude), with your account, its name, the README, description files (such as `package.json`), the subjects and dates of recent commits, file names, parts of some code files and the goals you have already accepted. It leaves out `.env` and files that look like they hold keys and, if you use git, anything git ignores; it tries to blank out keys and emails, but it can miss some. Your Claude account's terms and privacy settings apply, and it uses your plan.
- **Token counting.** `scrollbuilder coste` reads the logs Claude Code keeps on your computer
  (`~/.claude/projects`), which contain your conversations. It takes only the technical data needed
  to count: token counts, model, time, message and conversation ids, origin and project folder. What
  you and Claude wrote is not stored, shown or sent.
- **Reading how much quota is left uses a little of it.** The figure arrives when Claude works. If it is older than 15
  minutes and you have the web app in view (or automatic tasks need it), Scroll Builder runs `claude -p --model haiku`
  with the phrase “Responde solo: ok” (“just answer ok”), with no tools, no MCP and no saved conversation (Claude Code
  adds its own instructions and your global settings, as in any call). At most once every 15 minutes. It comes out of
  your subscription. With `ANTHROPIC_API_KEY` set it does not run.
  Turn it off with `leer_cuota = false` in `config.toml` (then restart; there is no switch in Settings). With it off,
  the figure only arrives when Claude works and goes stale after 15 minutes: without a recent one the quota limits
  cannot be checked and automatic tasks **do not start** (Settings and the task say so). “Stop what’s running when
  you hit the limit” does not act on a stale figure either, and anything paused by the limit does not resume on its
  own until there is a new figure. In practice they only start
  in the 15 minutes after Claude has worked. Other things that look at the quota (cleanup, advisor, summaries) carry
  on as if there were some left.
- **Where your subscription goes.** The “Usage” view (under “More”) splits the week's quota by model, project, task
  type and task, from the same counts. `scrollbuilder consumo informe` writes a page and a CSV for the week into the
  `consumo` folder of your data. The Monday report is off by default (`informe_semanal = true` under
  `[ext.consumo]`). If you already had it installed, add `"bandeja.consumo_ext:extension"` to `extensiones`.
- **How much Claude works without asking you.** The “Autonomy” view (under “More”) counts the runs with a blocked action,
  the questions you get per day and what gets blocked most, and compares it with the week before. It doesn't use your
  subscription. If you already had it installed, add `"bandeja.autonomia_ext:extension"` to `extensiones`.
- **Telemetry is off unless you say yes.** If you do, it sends a random identifier, the app,
  operating system and Python versions, the result of the install steps, the minutes from install to
  your first answered chat, version updates, and daily counts: that the app was running, screens
  opened, Claude answers, tokens per model family, tools used, listed skills used (none listed by
  default), how large the context was when a conversation started, and which of the plugins shipped
  with the app you have installed or starred (the totals are public), and each day Scroll Builder's failures: which of its own modules or screens, the type of error and how many times. Never what you or
  Claude write, project names, paths, keys or usernames, or the message or traceback of a failure. Your IP address is not stored with the data. You can
  preview the exact payload and delete your data from Settings; details and who is responsible for
  the data are shown there and in [docs/privacy.md](privacy.md).
- **Plugin stars.** If you star a public plugin, which plugin it is and a random tag are sent, even with
  telemetry off; opening “Plugins” fetches the totals. See
  [privacy](privacy.md#plugin-stars).
- **Other network traffic.** Claude Code talks to Anthropic. The web page serves its own
  fonts. Features you turn on (cloud voice, Gmail, images, OpenCode, remote access, push
  notifications, git backup) send data to the services involved.

Found a vulnerability? See [SECURITY.md](../SECURITY.md).

## Where your configuration and data live

| What | Where |
|---|---|
| Configuration | `~/.config/bandeja/config.toml` (or `$BANDEJA_CONFIG`) |
| Web user (hashed password) and API keys | `~/.config/bandeja/` |
| Board, attachments and visuals | `~/.local/share/bandeja/` |
| Run logs | `~/.local/state/bandeja/` |

Claude Code keeps its own session history where it always does.

### Versions of your projects

Before and after every turn that changes something, the app saves a version of the project in its data (`versiones/<project>`), outside the project folder: if it uses git, its branches, index and log are untouched and nothing is pushed. To go back, ask Claude or run `bandeja versiones volver ayer` (yesterday; `hoy` undoes it; `lista` lists them).

Left out: whatever the project ignores, key files by name (`.env`, `*.pem`…), dependencies, databases and anything over 10 MB. A key written inside your code is saved. Copying to another folder is off: it only turns on with your yes from the web.

## Update

**Make a copy first:** your data lives in `~/.config/bandeja` and `~/.local/share/bandeja`. Read the
[CHANGELOG](../CHANGELOG.md) too: this is a beta, and some versions need you to do something.

Run the installer again. It moves to the latest release and restarts the service:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

`uv tool upgrade bandeja` is not enough: the installer pins a release tag and `upgrade` stays on it.
Without autostart, restart `scrollbuilder serve` yourself.

What changed: [CHANGELOG.md](../CHANGELOG.md). If you modified the code, follow
[ACTUALIZAR.md](../ACTUALIZAR.md).

## Uninstall

If you turned on remote access, turn it off first in Settings. Then:

```bash
# Linux and WSL2
systemctl --user disable --now bandeja
rm ~/.config/systemd/user/bandeja.service
systemctl --user daemon-reload
# macOS
launchctl bootout gui/$(id -u)/com.bandeja.serve
rm ~/Library/LaunchAgents/com.bandeja.serve.plist
# both
uv tool uninstall bandeja
```

Your configuration and data stay in the folders above; delete them yourself if you want them gone.
