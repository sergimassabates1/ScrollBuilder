# First use, projects and phone

[← README](../README.md) · [Español](primer-uso.md)

## Start on your phone

On the website's `start` page you choose username, language and up to three projects, and create the accounts you are missing (Claude,
GitHub, Tailscale). At the end you save it with your account (30 days) or, without an account, send yourself a link. **Scroll Builder does not work until you do the other half on the
computer:** sign in there with the same account or open the link, copy the command (`… | sh -s -- --setup=CODE`) and set the
password. If you say yes, it creates a folder per project in `~/scrollbuilder` (with `--password-stdin` it does not ask: it creates them); one that already has
files is not touched. Then [connect your phone](#connect-a-phone). The code carries only that data,
unencrypted: do not write anything secret there.

## First use and projects

### The welcome

On a new install with no projects or conversations, the first thing you see is the welcome:

1. **What you already have**: when it opens, it searches by itself for your agents (Claude Code, Codex…) and your projects: your git repos and the folders where you have used Claude Code or Codex (from that history only the folder and the date). The search is done on your computer and its results are not sent to anyone else. Without Claude Code, or without its session signed in, it tells you what to do; you can carry on without it, but there are no goals, and the brand shows up only if your project already has one (logo, colours or lettering).
2. **Select 1 project** from the list, or type the path in **Other folder…**.
3. **The permission**: what is sent to Claude, with your account, and **Analyse**. It uses your plan, counts toward that project's usage and changes nothing in it.
4. **Your brand**: logo, name, colours and what it is. If it has none, Claude proposes one.
5. **Three goals**. Untick or change the ones you want and accept.
6. In the Feed two things are left: your brand (“Yes, that is it” or “Improve it”) and a first step, which you can hand to Claude. They show on the device where you did the welcome.

“Start without a project” skips it. To see it again, add `?bienvenida` to the end of the address. If you reload in the middle of the analysis, it picks up where it was.

### Start here

After the welcome, **Chat** shows “Start here”: ask something (without a project),
add a project, connect your phone, pick your tools (agent, language, voice, images and Gmail; each one can be changed later in
Settings or Integrations), [connect GitHub](#github) and [where your demos run](demos.en.md). These last
three can be skipped one by one. “Not now” hides it on that device.
To see it again, add `?guia` to the end of the Scroll Builder address.

A project is a folder where conversations work: Claude can read it and change it. It is
added from that guide or from **New conversation → Add project…**: Scroll Builder suggests the
git repos in your home folder (up to 4 levels) and with **Other folder…** you type the path of
any other one (git is not needed). It is available right away and is saved as a
`[proyectos.<id>]` table at the end of your `config.toml`, without touching the rest. You cannot add the root, your
whole home folder, hidden or system folders, the `rutas_protegidas`, the `plugin_dir` or Scroll
Builder's own. If it cannot add (JSON config or no file), the web does not offer it. To remove one or rename it, edit `config.toml` and restart. With a JSON
config, or if you embed Scroll Builder without passing `config_ruta` to `servir`, projects are added by hand.
The usage data card appears after your first answer is received, not over the guide.

`scrollbuilder init` creates the config with the **Feed**, **Integrations** and **images** turned on (see
[the Feed](mazo.en.md) and [integrations](integraciones.en.md)). A config that already existed does not change: add the `extensiones` lines if you want them.

## GitHub

It is only needed to publish plugins and for Claude to push code or open pull requests; the step can be
skipped. On a new install, pushing, opening pull requests and merging are off: connecting GitHub does not
turn them on; that is done in the [`git = …` line of `config.toml`](configuracion.en.md#github-what-claude-can-do) (it also explains what happens on earlier installs, without that line). Scroll Builder checks five things and shows the command for whatever is missing, which you run in
your computer's terminal:

| Requirement | Command |
|---|---|
| [git](https://git-scm.com/downloads) installed | depends on your system |
| [GitHub CLI](https://cli.github.com) (`gh`) installed | depends on your system |
| Signed in | `gh auth login --hostname github.com --git-protocol https --web` |
| git can push | `gh auth setup-git` (or `gh` set up over SSH) |
| Name and email for commits | `git config --global user.name "…"` and `user.email "…"` |

## Connect a phone

1. In **Settings → Access**, turn on an outside access (the easiest, Tailscale) and wait for it to
   show as active.
2. Press **Connect a phone** (or, on Linux, run `scrollbuilder movil` in a terminal; it asks for your password) and
   scan the QR with the camera. The phone ends up signed in.

The QR code is a key: it works **only once**, expires after **10 minutes**, creating another one cancels
the previous one, and you must not share it. The QR is generated on your computer (with
[`segno`](https://github.com/heuer/segno), BSD) and a notice appears on the web when a phone connects.
The session is like the login one (30 days) and today it cannot be closed remotely: if you lose the phone,
create the user again (`scrollbuilder usuario <name>`) and restart Scroll Builder: all of them are closed.

## Take a conversation without a project into a project

In a **No project** conversation, in the options menu (next to Send), **Take to a
project…**: you choose a project and a new conversation opens with a summary of what was discussed
(goal, decisions, pending items and links) **written in the box, not sent**. Review it and
send it yourself: it may carry text from web pages, so it goes quoted as material, not as orders. The
summary is made by Haiku without tools; if it fails, the last messages are copied, trimmed, and it
says so. The original conversation does not change; it only links to the new one.
