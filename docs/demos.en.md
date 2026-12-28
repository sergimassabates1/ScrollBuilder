# Demos of your projects

[← README](../README.md) · [Español](demos.md)

“More” → **Demos**: one row per project and one button.

| You see | What it does |
|---|---|
| **Prepare** | Opens a conversation in the project: Claude looks at how it is started and gets the demo ready (a few minutes) |
| **Turn on** | Switches it on. The first time, you see the command that will run beforehand |
| **Open ↗** / **Turn off** | With the demo on. If you do not turn it off, it turns itself off (4 hours by default, from 1 to 24) |
| **Fix with Claude** | If it fails: passes the error to Claude |

You can also ask for it in the chat: “prepare the demo for this project” or “turn on the demo of my website”.

## Where they run

You choose once for all of them (first use, the view itself or **Settings → Demos**), and each project can have its own when you open its row.

- **This computer:** free and private. It opens on `localhost`, so only on the Scroll Builder computer.
- **My server:** a VPS or another Linux computer, over SSH. It uses your usual key (Scroll Builder stores none) and it has to get in without a password: if `ssh user@server` works for you in the terminal, that will do. Its logs stay there, in `~/.bandeja-demos`. If your computer is off when it is time to turn it off, it cuts itself off after 24 hours.
- **A hosting service:** Vercel, Netlify, Fly… The demo is always published; Scroll Builder stores its address and checks that it responds. Claude asks you before publishing, creating an account or spending money.

## What runs and who decides

The command is launched by Scroll Builder, outside the permissions of the conversation that wrote it. That is why a new or changed command **does not run until you see it and press “Turn on”**. From then on Claude can turn that same demo on and off with the `demo_proyecto` tool. What you approve is the command: if it calls a project script inside and that script changes, you are not asked again.

The demo receives the port in `PORT` and does not inherit the keys of the Scroll Builder process or those of systemd (it does get whatever your terminal profile sets). The commands and your server are not included in the backup (`bandeja tablero volcar`).

Without systemd (macOS), if the demo closes on its own and leaves a stray child process, that child does not stop by itself.

On an earlier install, add `"bandeja.demos_ext:extension"` to `extensiones`.
