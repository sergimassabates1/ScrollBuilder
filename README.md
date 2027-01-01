# Scroll Builder <sup><code>Public beta</code></sup>

**English** · [Español](README.es.md)

**All your projects in one feed.**

You have a game, a campaign and an app on the go, with AI working on all of them. One has been stuck
for half an hour, waiting for your "yes". You only find out by opening every chat, one by one.

Scroll Builder puts those questions in one feed. Claude Code does the work and asks when it needs
you. You answer with a tap, from your computer or your phone, and spend your time on what needs your
judgement and your creativity.

[<img src="docs/img/promo.gif" width="360" alt="Promo video: &quot;Make the big calls. Skip the noise.&quot; A phone shows three decisions, from a bakery, a cabin rental and a podcast. Each one is answered with a tap and Claude carries on. &quot;Your attention matters. Get it free. scrollbuilder.dev&quot;">](docs/img/promo.mp4)

<sub>An illustration with made-up companies, not the app. [Watch with sound](docs/img/promo.mp4).</sub>

## Install

You need Linux, macOS or Windows with WSL2, `curl` and your own Claude account (a paid plan, or an API account)
([details](docs/guide.md#requirements)). If `git` or [Claude Code](https://code.claude.com/docs/en/overview)
are missing, the installer offers to install them and waits while you sign in. Read [Security and privacy](#security-and-privacy) first.

**Windows or Mac, with a double click:** [download the installer](https://github.com/sergimassabates1/scrollbuilder/releases/latest)
([what to expect](docs/instalacion.en.md#windows-and-mac-downloads)). Or, with one command:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

It asks for a username and a password and opens the app, which offers to find your projects and, with
Claude, propose goals for one of them. Prefer to read the script first, or install
by hand? [Here is how](docs/guide.md#install). To use it from your phone, your computer stays on at
home and you [turn on remote access](docs/guide.md#away-from-your-desk).

[![The app: questions from three projects in one Feed, one answered with a tap, a new task handed off and followed on a phone, and another question answered from there](docs/img/demo.gif)](docs/img/demo.mp4)

<sub>The real app, with sample data and a stand-in for Claude; waits are shortened.</sub>

## Voice calls (optional)

You can talk to the app to hand out work and answer what it asks. It ships switched off and uses
**your own** Gemini, Qwen or OpenRouter (alpha) key, billed by that provider. With Gemini, in the European
Economic Area, Switzerland and the UK the key's project needs billing turned on.

1. Add `"bandeja.llamada_ext:extension"` to `extensiones` in `~/.config/bandeja/config.toml` and restart.
2. In **Integrations**, paste the key, tick the consent box and save.
3. In the **Feed**, pick the provider in the selector next to **Call** (Gemini by default) and press it.

**What leaves your computer:** during a call, the provider you pick receives your voice and whatever
the microphone picks up, plus the context of the call (project names, recent messages of the
conversation, and the tasks and cards the voice looks up). That can include other people's data.
Nothing is sent without your consent. Scroll Builder does not keep the audio unless you turn that on.
If you withdraw consent or delete the key, the call in progress stops sending and is cut: in under 1 s
with Qwen or OpenRouter, and in 1 or 2 s with Gemini. If the Gemini page cannot reach your computer, it stops sending after 4 s.
[Step by step](docs/voz-y-reunion.en.md#call-talk-to-scroll-builder) ·
[Details, per provider](docs/privacy.md#voice-calls).

## Security and privacy

- **Claude can run commands on your computer without asking each time**, and can read files outside
  your projects. There are rules, but it is **not a sandbox**: do not install it next to data you could
  not afford to leak.
- **It is only open on your computer** until you turn on remote access or link your account. From outside it asks for your password or, if you linked it, your account.
- **Pushing and merging code are off** in a new install, and so is telemetry unless you say yes (it includes counts of which part failed and
  what type of error, never the message).
- **Scroll Builder never opens pull requests:** what Claude changes goes straight to your main branch,
  if you allow pushing, and the usual commands that open one are denied (a rule, not a wall). A repository that only accepts changes through pull requests cannot be
  published to.

Read [the full notes](docs/guide.md#security-and-privacy) before installing.

## Before you start

- **It is a beta:** things will break. Tested on Linux. On macOS the package installs and starts in an automated test, but nobody has used it day to day yet; Windows is only tested on GitHub's machines.
- **It uses your Claude plan**, and can use up its limits faster than the terminal does.
  [Check your plan's terms](docs/guide.md#your-claude-account-and-plan), especially for work.
- On plans with a **5-hour window**, other users measure in controlled tests that headless mode
  (`claude -p`, which this app uses) fills it about **1.5 to 2.5 times as fast** as the terminal for the
  same tokens
  ([claude-code#97074](https://github.com/anthropics/claude-code/issues/97074), open; not confirmed by
  Anthropic, and results on the weekly limit disagree). We have not measured it ourselves.
- **One person, one install.** It only shows the chats you start from Scroll Builder.
- **In English:** the app's screens, the ready-made plugins and the terminal help for installing and
  running it, and the guides. **Still in Spanish:** command and option names, the ids of plugin skills,
  and some error and log messages. Instructions the app sends Claude behind the scenes are partly in
  Spanish too; Claude is told to answer you in English. Plugins other people publish come in their
  author's language.
- **Not affiliated with, endorsed by or supported by Anthropic.**

[Tell us in one minute whether it worked](https://github.com/sergimassabates1/scrollbuilder/issues/new?template=installed.yml) ·
[Report a bug](https://github.com/sergimassabates1/scrollbuilder/issues) · ⭐ [Star the repo](https://github.com/sergimassabates1/scrollbuilder) if you like the idea

## Make it yours with plugins

Your work is not like everyone else's, so the app can change. A plugin adds a screen, teaches Claude
how to do a job, or turns the whole app into your own tool, with its own menu and colours.

- **Use one:** keep your accounts, find competitors, prepare a brand's posts, or run a small business
  with its appointments, clients and cash.
- **Make or change your own:** go to **More → Plugins → Create one** and describe it to Claude in your
  own words. No programming needed.
- **Share it,** or keep it to yourself.

Nobody reviews other people's plugins: check what they ask for before installing.
[How plugins work](docs/extensiones.en.md).

---

[Guide](docs/guide.md) · [Update](docs/guide.md#update) · [Uninstall](docs/guide.md#uninstall) ·
[Changes](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) ·
[MIT license](LICENSE) · [Third parties](TERCEROS.md)

<sub>More guides: [first use](docs/primer-uso.en.md) · [installation](docs/instalacion.en.md) ·
[configuration](docs/configuracion.en.md) · [Feed](docs/mazo.en.md) · [demos](docs/demos.en.md) ·
[reports and goals](docs/reportes-y-objetivos.en.md) · [voice and meetings](docs/voz-y-reunion.en.md) ·
[integrations](docs/integraciones.en.md) · [accounts](docs/cuentas.en.md) · [telemetry](docs/privacy.md) ·
[local images](docs/imagenes-locales.en.md)</sub>
