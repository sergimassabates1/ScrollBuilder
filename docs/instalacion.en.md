# Installation in detail

[← README](../README.md) · [Español](instalacion.md)

## Try it without installing

Starts a temporary copy on a free port of `127.0.0.1` and opens the browser already inside (there is no
password to make up). The link (`/entrar`) carries no secret: it only lets one browser of your same user on the computer in, once.

```bash
uvx --from git+https://github.com/sergimassabates1/scrollbuilder scrollbuilder try
# without uv:
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh -s -- --try
```

- It uses your Claude Code session (you need `claude` installed and signed in) and spends your plan or your API credit.
- Its config and data go to a temporary folder. **Ctrl+C** (or closing the terminal) stops whatever its
  conversations left running and deletes it. It does not install a service or touch
  `~/.config/bandeja` or an installation you already have, and its conversations are not allowed to read
  the secrets of either. On closing, if something could not be deleted, it says where it is.
- A fixed notice in the app reminds you: “Trial: closing it deletes chats, tasks and goals. The
  files of your projects stay.” Whatever was created in a chat without a project is also deleted (on
  closing it says how many files there were).
- Without uv, `--try` downloads a temporary copy of uv and Python and deletes it on exit. With `uvx`, uv keeps
  its cache as usual.
- What stays: the history that Claude Code keeps of the conversations (`~/.claude`) and the changes
  the agents make to your files.
- There is no access from outside (or from the phone), no demos, and no local dictation (`--voice` does not apply).
- If the main process is killed by force (`kill -9`), the server shuts down by itself and deletes the
  folder. If both are killed, `scrollbuilder-try-*` stays in the system temporary directory.
- Tested on Linux. On Mac and WSL2, not.
- `--no-abrir` does not open the browser; `--port` chooses the port. Pressing Enter opens the link again.
- On WSL2, or on a Mac without `lsof`, it cannot tell whose the connection is: the browser is not opened and
  the terminal shows a one-use link to copy.
- `/entrar` trusts the connection: if you share a proxy of yours on this computer with another person (for
  example `ssh -D`), whatever comes in through it counts as yours. Do not share it while you try.
- A link clicked from another website does not get in: paste it in the browser's address bar.

## `.deb` package (Ubuntu and Debian)

[Download the `.deb`](https://github.com/sergimassabates1/scrollbuilder/releases/latest/download/Scroll-Builder-linux.deb).
If your system does not open it: `sudo apt install ./Scroll-Builder-linux.deb`, in the folder where it is. You do not
have to download another one with each version: the first time it installs the latest.

To check that it downloaded in full, also download
[`SHA256SUMS`](https://github.com/sergimassabates1/scrollbuilder/releases/latest/download/SHA256SUMS) to the
same folder and run `sha256sum -c --ignore-missing SHA256SUMS` in it: it must say
`Scroll-Builder-linux.deb: OK`. It detects a broken download; it is not
a signature. If you do not want to trust the release, build it yourself from its tag and compare the checksum.

Opened from the menu, it finds Claude Code on the PATH, in `~/.local/bin` and in nvm (the newest node version
that has it), without running your `.bashrc`.

`deb/build.sh` generates `dist/scrollbuilder_<version>_all.deb` and `dist/SHA256SUMS` (reproducible: same commit,
same bytes). It adds “Scroll Builder” to the applications menu. It does not carry the program: the first time it
opens a terminal and runs the usual `install.sh` (for your user, without sudo): the one of the latest version,
checked against its checksum, or the one in the package if it cannot download it; after that it starts
what is installed and opens the app. Removing the package (`sudo apt remove scrollbuilder`) removes only the icon;
the program is removed with `install.sh --uninstall`.

## Windows and Mac downloads

In the [latest release](https://github.com/sergimassabates1/scrollbuilder/releases/latest): `ScrollBuilder-Setup.exe`
(Windows) and `Scroll-Builder-mac.dmg` (Intel or Apple chip Macs). When you open them, a single window (no terminal) installs
whatever is missing, asks you to sign in to Claude in your browser and creates your account, with Google or with a username and a password.

- **They are not signed, so the system warns you.** Windows: “More info” → “Run anyway”. Mac: close the warning, open
  System Settings → Privacy & Security and click “Open Anyway”.
- **Windows:** if you do not have Ubuntu (WSL2), Windows installs it, asks for permission and may ask you to restart; it
  continues by itself when you come back. The installer creates the Ubuntu user, without a password (for `sudo`: `wsl -u root`).
- **Mac:** drag Scroll Builder to Applications and open it. If Apple's developer tools are missing, it opens their
  installer and waits for you to finish.
- Afterwards, the same icon opens the app. Uninstalling the `.exe`, or moving the Mac app to the Trash, removes
  only the shortcut: the program is removed with `install.sh --uninstall` (on Windows, inside Ubuntu).
- **The ones you can download today are the previous ones and still open a terminal:** the ones with a window will be published once they are tried.
- The windows are new and **have not been tried on a Windows PC or a Mac yet**. **Neither have:** the installer putting Ubuntu, Claude Code or Apple's tools, the Windows restart, the real sign in and daily
  use. [Tell us what breaks](https://github.com/sergimassabates1/scrollbuilder/issues).

## Installing it
Requirements: Linux, macOS or Windows with WSL2, curl and your own Claude account (a paid plan or API).
[uv](https://docs.astral.sh/uv/) (it downloads Python 3.13 or newer if you do not have it), git and
[Claude Code](https://code.claude.com/docs/en/overview) are needed too: if they are missing, the installer
offers to install them (with a terminal).

**With one command** (checks everything, installs and configures):

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

What `install.sh` does, in order: checks the system (Linux, macOS or WSL2) and git; if git is missing, it
explains it, asks and installs it (on Linux with `sudo`, which asks for your computer password; on macOS it
opens Apple's window and waits); if uv is missing,
it asks and uses Astral's official installer (without a terminal, it stops and gives the command); installs with
`uv tool install` the latest published `vX.Y.Z` tag, or `main` if there is none; and runs
`scrollbuilder init`. If Claude Code is missing,
it asks and runs Anthropic's official installer (`claude.ai/install.sh`, unmodified); then it asks you
to sign in yourself on Anthropic's page and carries on by itself (with your own account: paid plan or API). Scroll
Builder never sees or stores your credentials. `sudo` is only used for git. Without a terminal (or with
`--no-interactive`) it asks nothing and installs none of that: it installs the program and says what is left. Running it again updates: it keeps the extras (`voz`, `reunion`), does not touch
config, user or service, and only restarts. If you installed with `--with`, `--editable` or from
a folder, it runs `uv tool upgrade` and, if you are still on an old tag, says so and gives the command. If it cannot
read the tags, it warns that it is installing `main`.

If there is already another program called `bandeja` (another uv tool, a Scroll Builder installed from another
repository, an executable of your own in `~/.local/bin` or a service with that name), it stops without touching anything and
says what to do. `--uninstall` first turns off Tailscale access and the Cloudflare tunnel; if it cannot,
it removes nothing and gives the command to turn them off.

| Option or variable | What for |
|---|---|
| `sh -s -- --try` | Try it once without installing |
| `sh -s -- --dry-run` | See what it would do, without changing anything |
| `sh -s -- --uninstall` | Turn off remote access and remove the service and the program; your data stays |
| `sh -s -- --no-interactive` | Ask nothing (scripts) |
| `BANDEJA_VERSION=v0.4.0` | Install that tag |
| `BANDEJA_ORIGEN=<folder or .whl>` | Install from a local copy |

**By hand, with uv:**

```bash
uv tool install git+https://github.com/sergimassabates1/scrollbuilder
scrollbuilder init                         # asks for username and password (12 characters or more)
```

With voice dictation on your computer:

```bash
uv tool install "bandeja[voz] @ git+https://github.com/sergimassabates1/scrollbuilder"
```

To separate voices in meetings, `bandeja[reunion]` in the same format. If your terminal cannot
find `bandeja`, run `uv tool update-shell` and open a new terminal.

**From a clone** (to change the code), inside the cloned folder:

```bash
uv tool install .                    # or, to change it: uv tool install --editable .
uv tool install '.[voz]'             # with voice dictation
```

**From a file, without GitHub or git.** If you have been given the file `bandeja-<version>-py3-none-any.whl`
(about 400 KB), you do not need the repository:

```bash
uv tool install ./bandeja-<version>-py3-none-any.whl     # with voice: uv tool install './bandeja-<version>-py3-none-any.whl[voz]'
scrollbuilder doctor                                       # says what is missing (claude, sign-in, user…) and how to fix it
scrollbuilder init
```

To update, install the new file with
`uv tool install --force ./bandeja-<new version>-py3-none-any.whl`; your config and data
(`~/.config/bandeja`, `~/.local/share/bandeja`) are not touched. To remove it: `uv tool uninstall bandeja`.
The file is generated with `uv build` in the repository folder (it leaves the `.whl` and the `.tar.gz` in `dist/`).

`scrollbuilder init` checks Python, `uv` and the `claude` sign-in, creates the config and the user,
installs autostart (systemd user service on Linux and WSL, launchd on Mac) and opens
http://127.0.0.1:8790. It does not touch your Claude credentials. If something fails, it says so and how to fix it;
`scrollbuilder doctor` repeats the checks whenever you want. If another program is already using port 8790 when you
install for the first time, `init` picks the next free port, writes it to `port` in your `config.toml` and says so: use
that address instead of the one for 8790. In that case it also writes its own `cookie`, so that entering here does not
sign out another app on `127.0.0.1`. A config that already exists is not changed. If the other app is stopped
exactly when you install, `init` keeps 8790 and that app will not be able to start: install with the other one running. With two apps on the
computer, be careful with access from outside: turning on Tailscale publishes on port 443 without checking whether something was already there, and turning it off turns that off too.
When uninstalling, only the Tailscale entries that point to the port written in your `config.toml` are turned off; if that
file cannot be read, nothing is turned off and it says so. If the server of another person or of another installation
answers on your port, it does not give the green light: it says “another server is using port …” and shows
who is listening. `scrollbuilder doctor --informe` prints the same without personal paths, users, emails,
tokens or computer name, to paste into an issue.

Without a terminal (a script or an agent): `printf '%s\n' "$CONTRASENA" | bandeja init --no-interactivo
--usuario <name> --password-stdin`. Options: `--no-servicio` (no autostart) and
`--no-abrir` (no browser). To change the password: `scrollbuilder usuario <name>`
(`--password-stdin` reads it from standard input).

Without user systemd (containers, WSL without enabling it), `init` warns, finishes fine (code 0) and says
to start with `scrollbuilder serve`. The browser only opens if there is a desktop (not over SSH).

- **WSL** needs systemd: add `[boot]` and `systemd=true` to `/etc/wsl.conf`, run
  `wsl --shutdown` from Windows and open WSL again.
- **Safari** does not keep `Secure` cookies over `http://127.0.0.1`: Scroll Builder sends them without `Secure`
  only when you come in through 127.0.0.1 or localhost; through any other name (tunnel, Tailscale) they carry it.
- Logs: `journalctl --user -u bandeja` on Linux; `~/.local/state/bandeja/bandeja.log` on Mac.
- To try it without installing anything permanent: `scrollbuilder try` (above).

## Connect your phone (or get in from outside)

By default Scroll Builder only opens on the computer itself. In **Settings → Access** there are two ways to
reach it from elsewhere, and both ask for username and password (or your account, if you linked it):

- **Tailscale** (recommended for personal use): install Tailscale on the computer and the phone with the
  same account and press “Turn on Tailscale”. The address is private: only your devices can open it.
- **Cloudflare**: a tunnel with your own domain (needs `cloudflared`) or a temporary
  `trycloudflare.com` address, which switches off when the app restarts (you have to turn it on again on the computer). These are internet addresses: anyone who
  knows them reaches the login screen. The Terminal tab does not open this way.

## Update

Run the installer again. It moves to the latest published version and restarts the service:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

`uv tool upgrade bandeja` is not enough: the installer pins a version tag and `upgrade` does not leave
it. Without autostart, restart `scrollbuilder serve` by hand.

If you work from a clone, follow [ACTUALIZAR.md](../ACTUALIZAR.md).

### Updating on its own (Linux and WSL)

With the systemd automatic start, Scroll Builder can update itself. It asks once (a card in the chat, and
**Settings › Updates**); GitHub and PyPI see your computer's IP address. Nothing happens without a yes.

- Each new version is installed next to the current one, with the exact dependencies of `uv.lock`, and
  started against a copy of your data with no scheduler, no runs and no notifications (no subscription use). The trial checks
  that the new and the current version both start with that data; it does not read your tasks and conversations one
  by one.
- Then it switches and restarts. If the new one does not answer with its version, or tasks or chats are
  missing, it goes back on its own, says so and does not try that version again. Your data is never restored.
- It waits while a terminal, a call or dictation is open. Conversations in progress keep running.
- Only releases signed with a key listed in `src/bandeja/firmantes` are installed. Until there is one, the
  card does not appear.
- Developers of the app can follow `main` instead, chosen on their computer only:
  `scrollbuilder actualizar canal main`, then `scrollbuilder actualizar activar`. A commit is installed only
  if GitHub's CI passed on it or, when GitHub did not run it, `ci-local.sh --publicar` passed on that same code
  (the “Fusionado con CI local” note the repository owner leaves on that merge's PR counts too).
  If the tip of `main` does not meet this, the newest commit that does is installed, among the 20 above the
  installed one; never an older one.
  If you have `gh` signed in, the checks are read with your account (GitHub sees it); without it, with no
  account, and GitHub only allows 60 requests an hour.
- **Turning it off** stops looking for versions and stays on the one that is running; it does not go back.
- It is not a sandbox: whoever runs as your user can change these files.
- Before reinstalling by hand with `uv tool install` (to move to a clone, say), run
  `scrollbuilder actualizar soltar`: otherwise the version the updater installed keeps running, even if you
  repeat `scrollbuilder init`. The installer already does it.

Without systemd, or with your own packages in the install, update by running the installer.

**On a Mac this is untested and off by default:** it asks nothing and you update by running the installer. The
same updater is built on launchd (a LaunchAgent, `com.bandeja.actualizar`, looks every 10 minutes), but it has
only been tested against a simulated launchd. To try it, with the automatic start in place:
`scrollbuilder actualizar mac si`, then `scrollbuilder actualizar activar`; `scrollbuilder actualizar mac no`
turns it off. On a Mac it also waits while a conversation is answering, because restarting would cut it off.

## Uninstall

If you turned on access through Tailscale or Cloudflare, turn it off first in Settings → Access. Then:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh -s -- --uninstall
```

Or by hand:

```bash
# Linux and WSL
systemctl --user disable --now bandeja
rm ~/.config/systemd/user/bandeja.service
systemctl --user daemon-reload
# macOS
scrollbuilder actualizar soltar   # only if you tried updating on its own
launchctl bootout gui/$(id -u)/com.bandeja.serve
rm ~/Library/LaunchAgents/com.bandeja.serve.plist
# both
uv tool uninstall bandeja
```

Your configuration and data stay in `~/.config/bandeja`, `~/.local/share/bandeja` and
`~/.local/state/bandeja`; delete them by hand if you no longer want them. `scrollbuilder init` also turns on
systemd “linger” (so your services start without you logging in): if nothing else uses it,
`loginctl disable-linger`.
