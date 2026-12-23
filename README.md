# Scroll Builder <sup><code>Public beta</code></sup>

**English** · [Español](README.es.md)

**Run your projects from one feed: a game, a campaign, a robot, an app.** Claude Code does the work and
asks when it needs you. You decide what matters, from your computer or your phone. It covers the
chats you start from Scroll Builder, not the sessions you open in your own terminal.

*Attention is all you have.*

**You don't have to be at your computer to run your projects.** Out walking in the mountains, you can
talk into your phone and make the call with a tap. Your computer stays on at home
([what it takes](#away-from-your-desk)).

[![Promo video: a hand-drawn lettuce runs five projects from one feed. It tells the AI that a game boss is too cute, approves the scary one, picks a poster, says yes to bigger wheels for a robot and deploys an app. "Attention is all you have."](docs/img/promo.gif)](docs/img/promo.mp4)

<sub>An illustration, not the app. [Watch with sound](docs/img/promo.mp4).</sub>

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

<sub>Linux, macOS or Windows with WSL2, with Claude Code already signed in. Read
[Before you install](#before-you-install) first.</sub>

⭐ If you like the idea, [star the repo](https://github.com/sergimassabates1/scrollbuilder): it helps other people find it.

## Away from your desk

<img src="docs/img/mountain.png" width="480" alt="Illustration: the lettuce walks a mountain path, reading its phone, past a sock shop, a tomato and a carrot; a rocket waits at the top">

<sub>An illustration. The app does not call you or read anything aloud.</sub>

What works today, and what you set up once:

1. **Keep your computer on** and connected. Claude runs there, not on your phone.
2. **Turn on remote access** in **Settings → Acceso** (that screen is still in Spanish). To get in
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

## This is a beta

- **Things will break.** It is an early release.
- **It will change between versions**, sometimes in ways you have to act on. Read the
  [CHANGELOG](CHANGELOG.md) before updating.
- **Make a copy first:** your data lives in `~/.config/bandeja` and `~/.local/share/bandeja`.
- **Tested on Linux.** macOS and WSL2 are supported by the installer but not proven yet.
- **Installed it?** [Tell us in one minute whether it worked or where you got stuck](https://github.com/sergimassabates1/scrollbuilder/issues/new?template=installed.yml) (public, needs a GitHub account).
- **Found a bug?** [Open an issue](https://github.com/sergimassabates1/scrollbuilder/issues) (security problems: [SECURITY.md](SECURITY.md)).

## See the app

[![Scroll Builder demo: conversations from three projects in one inbox, a question answered with a button, a new task started, Claude usage and API spend, and the same inbox on a phone](docs/img/demo.gif)](docs/img/demo.mp4)

<sub>Recorded from the real interface with sample data and a stand-in for Claude; waits are shortened. [Watch in 1080p](docs/img/demo.mp4).</sub>

## Why

- **One list for every project**, grouped into needs you, working and finished.
- **Answer with buttons** when Claude asks something, instead of typing in a terminal.
- **Start work from the browser** in any of your project folders, at your desk or on your phone
  (while your computer is on).
- **Plan and spend in sight:** your Claude 5-hour and weekly usage, and this month's image-API spend
  against the caps you set.
- **Your machine, your session:** self-hosted, MIT licensed, running the Claude Code you installed.

![Scroll Builder on a computer, with a conversation open, and on a phone, with a question waiting for an answer](docs/img/hero.png)

## Before you install

> - **English is partial for now.** New installs start in English on the main screens (sign-in,
>   first use, Feed, Chat, Live, More, Goals and Reports). The usage-data prompt, automatic chat
>   titles, most of Settings, Integrations, Plugins, Demos, Meetings, the terminal, installer messages
>   and the detailed docs are still in Spanish.
> - Independent project. **Not affiliated with, endorsed by or supported by Anthropic.**
> - It does not include or modify Claude Code: it runs **the one you installed**, with your own
>   sign-in, and does not read or store your credentials. **One install per person**; do not share an
>   account.
> - **Check your plan's terms, especially for work use**
>   ([Claude Code legal and compliance](https://code.claude.com/docs/en/legal-and-compliance),
>   [consumer terms](https://www.anthropic.com/legal/consumer-terms)). This is not legal advice.
> - It can **use up your plan limits faster than the terminal does** (extra instructions, automatic
>   titles, several conversations at once, automatic resume).

## Who it is for

One person who already uses Claude Code and wants to start, follow and answer its work without
sitting at the terminal. One instance, one person: it is not a team or hosted service.

## Requirements

- Linux, macOS, or Windows with WSL2 (native Windows is not supported).
- curl, git and [uv](https://docs.astral.sh/uv/) (the installer offers to install uv). A fresh Ubuntu
  desktop has neither curl nor git: `sudo apt install curl git`.
- uv downloads Python (3.13 or newer) if you do not have it.
- [Claude Code](https://code.claude.com/docs/en/overview), signed in with your own account.

## Install

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

It checks your system, asks before installing uv, installs Scroll Builder and runs `scrollbuilder init`, which asks
for a username and a password (12+ characters). No sudo. It does not install Claude Code: if it is
missing or signed out, it tells you what to run. Running it again updates Scroll Builder and leaves your
configuration alone. Options go after `sh -s --`: `--voice`, `--no-voice`, `--dry-run`, `--uninstall`, `--help`.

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
<http://127.0.0.1:8790> if there is a desktop. If your shell cannot find `bandeja`, run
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

**About the name:** the app is Scroll Builder, formerly Bandeja. `scrollbuilder` and `bandeja` are the same
command. The package, service and folders are still called `bandeja`, so existing installs keep
working.

## First use

A new install opens **Chat** with a short guide, **Start here**:

1. **Ask something without a project.** Claude can only search the web and read the files you attach.
2. **Add a folder from the web** (**Add project…**). It suggests your git repositories and accepts
   other folders. Claude can read and change what is inside. No restart needed.
3. **Connect your phone with a QR code.** In **Settings → Acceso** (still in Spanish), turn on
   Tailscale (private to your devices) or a Cloudflare tunnel, press **Conectar un móvil** ("connect a
   phone") and scan the code. It works once and expires after 10 minutes. `scrollbuilder movil` shows it in the terminal (Linux).
4. **Connect GitHub** (optional, skippable). Needed to publish plugins and, once you turn it on (see
   [Security](#security-and-privacy)), to let Claude push code and open pull requests. It checks five things and shows the command for whatever is missing:
   git and [`gh`](https://cli.github.com) installed, signed in (`gh auth login`), git able to push
   (`gh auth setup-git`) and your git name and email.

`scrollbuilder init` also turns on the Feed for pending decisions, integrations and image generation.

## What it does, and what it does not

**It does:** chats that stream the work of `claude -p`, with resume after interruptions; questions
with buttons; a task board; attachments and visuals; push notifications; voice dictation (optional,
on your computer or through a provider you choose); a web terminal. It comes with a Feed
for pending decisions, Gmail, image generation and a Meetings plugin: transcribing needs the `voz`
extra, and capturing the audio of a call on the computer needs Linux with PipeWire. Your own tabs and
jobs are optional extensions. OpenCode can run some task types instead of Claude.

**It does not:** replace Claude Code (it drives the one you installed), include a model or a
subscription, serve several users, or work while your computer is off or asleep.

## Security and privacy

Read this before installing: **this app lets Claude run commands on your computer.**

- **Local by default.** The server listens only on `127.0.0.1`. It is reachable from elsewhere only
  if you turn on remote access, which always requires your password. A Cloudflare address is on the
  public internet, so use a strong password. Login is blocked for 15 minutes after repeated failures.
- **Claude Code runs in `auto` permission mode:** nobody is asked for each action. Allow and deny
  rules apply and Claude Code's classifier decides the rest. By default a session in a project can
  read files, edit inside your project folders, the app data folder and `/tmp`, commit, and run the
  project's tests with `uv run pytest` (which executes project code) without asking. Most other
  commands, such as running a script, are left to Claude Code's classifier. **Pushing, opening and
  merging pull requests are off in a new install.** These rules are best effort, **not a sandbox**: treat it like leaving
  Claude Code working unattended with your user account. `permission_mode` in the configuration can
  be set to `acceptEdits` or `dontAsk`; `bypassPermissions` is not offered.
- **A session can read files on your computer**, not only those in your projects. The app denies
  sessions its own login, keys and secrets folder, but that protection is **best effort**: a program
  a session runs could still read them. Do not install it next to data you could not afford to leak.
- **GitHub is off until you turn it on.** `scrollbuilder init` writes this line to `config.toml`:

  ```toml
  git = { push = false, pr = false, merge = false }
  ```

  To allow something, change it to `true` **on that line** and restart the app: `push` is `git push`,
  `pr` is creating and commenting on pull requests, `merge` is `gh pr merge` (needs `pr`). Do not add
  a `[git]` table as well: the configuration would not load. A project can have its own values under
  `[proyectos.<id>.git]`. With `push = true` Claude can push **to `main` too**, without asking: the app
  does not tell branches apart, so protect that branch on the remote. Force pushes are always denied.
  **Installed before this change?** If your `config.toml` has neither that line nor a `[git]` table,
  all three are **on**: add the line above the first line starting with `[`.
- **Phone QR code.** It is a single-use key to your account: do not share it. The session it opens
  lasts 30 days and cannot be closed remotely; if you lose the phone, run `scrollbuilder usuario <name>`
  again and restart the app, which closes every session.
- **Web terminal.** After login, **More → Terminal** is a real shell on your computer. It is
  refused through the Cloudflare tunnel. To remove it, set `terminal = false` in the configuration.
- **Your Claude credentials** are not read or stored by the app: it launches the `claude` command.
- **Telemetry is off unless you say yes.** If you do, it sends a random identifier, the app,
  operating system and Python versions, the result of the install steps, the minutes from install to
  your first answered chat, version updates, and daily counts: that the app was running, screens
  opened, Claude answers, tokens per model family, tools used, listed skills used (none listed by
  default), how large the context was when a conversation started, and which of the plugins shipped
  with the app you have installed or favorited (the totals are public). Never what you or
  Claude write, project names, paths, keys or usernames. The server does not store your IP. You can
  preview the exact payload and delete your data from Settings; details and who is responsible for
  the data are shown there and in [docs/privacidad.md](docs/privacidad.md).
- **Other network traffic.** Claude Code talks to Anthropic. The web page serves its own
  fonts. Features you turn on (cloud voice, Gmail, images, OpenCode, remote access, push
  notifications, git backup) send data to the services involved.

Found a vulnerability? See [SECURITY.md](SECURITY.md).

## Where your configuration and data live

| What | Where |
|---|---|
| Configuration | `~/.config/bandeja/config.toml` (or `$BANDEJA_CONFIG`) |
| Web user (hashed password) and API keys | `~/.config/bandeja/` |
| Board, attachments and visuals | `~/.local/share/bandeja/` |
| Run logs | `~/.local/state/bandeja/` |

Claude Code keeps its own session history where it always does.

## Update

Run the installer again. It moves to the latest release and restarts the service:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

`uv tool upgrade bandeja` is not enough: the installer pins a release tag and `upgrade` stays on it.
Without autostart, restart `scrollbuilder serve` yourself.

What changed: [CHANGELOG.md](CHANGELOG.md). If you modified the code, follow
[ACTUALIZAR.md](ACTUALIZAR.md).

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

## More documentation (in Spanish)

[First use, projects and phone](docs/primer-uso.md) ·
[Installation](docs/instalacion.md) · [Configuration and terminal](docs/configuracion.md) ·
[Plugins and extensions](docs/extensiones.md) · [Feed](docs/mazo.md) ·
[Project demos](docs/demos.md) · [Reports and goals](docs/reportes-y-objetivos.md) · [Voice and meetings](docs/voz-y-reunion.md) · [Integrations and OpenCode](docs/integraciones.md) ·
[Sign in with an account](docs/cuentas.md) · [Telemetry](docs/privacidad.md)

## Development

```bash
git clone https://github.com/sergimassabates1/scrollbuilder && cd scrollbuilder
uv sync
uv run pytest -q
```

Tests use a fake `claude` and spend no quota. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). No warranty. Third-party code, fonts, dependencies and models:
[TERCEROS.md](TERCEROS.md).
