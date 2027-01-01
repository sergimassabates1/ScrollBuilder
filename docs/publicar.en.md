# Publishing a website

[← Guide](guide.md) · [Español](publicar.md)

Scroll Builder can put a project's website up **just for you**, or **on the internet** in a place you already
have. Claude sets it up; you approve it and publish it with a button. The app builds nothing and creates no
hosting: it copies a folder that is ready. Only file-based websites work (pages, styles, images), not server
programs or databases.

**[First of all: it comes switched off](#switch-it-on)**, you switch it on once.

## Which way to choose

| What you want | Way | What you need to have already |
|---|---|---|
| Only **you** can see it | [Private site](#private-site) | Nothing, just switching it on |
| **Anyone** can see it, and your site is on Cloudflare Pages | [Cloudflare](#on-your-cloudflare) | The Pages project, a key and Node.js on the computer |
| The same, and your site is on a Cloudflare Worker | [Cloudflare](#on-your-cloudflare) (**not tried with a real account**) | The Worker, which must be only a website, a key and Node.js |
| Anyone can see it, and you have your own server | [Your server](#your-server-or-a-folder) | SSH access without a password and a web server already serving that path |
| Your computer already serves websites from a folder | [A folder](#your-server-or-a-folder) | That web server already set up |

If you are not sure, start with the **private site**: it does not leave your computer. Later you can ask Claude
to move it to another way.

## Switch it on

Today “Your websites” is not switched on and there is no button for it. You add one line to a settings file
(Claude cannot do it for you: the app protects that folder from conversations).

1. On the computer where Scroll Builder runs, open `~/.config/bandeja/config.toml` with a text editor (on
   Linux, in a terminal: `nano ~/.config/bandeja/config.toml`; save with Ctrl+O and Enter, leave with Ctrl+X). Copy the file first, in case
   something goes wrong.
2. Find `extensiones = [` and add this line inside the brackets, with its comma:

   ```toml
     "bandeja.publicar_ext:extension",
   ```

3. Save and restart Scroll Builder: `systemctl --user restart bandeja` (on macOS,
   `launchctl kickstart -k gui/$(id -u)/com.bandeja.serve`). If you start it by hand, close it and run
   `scrollbuilder serve` again.
4. In the app, open **More**: **Your websites** is there now.

To switch it off, remove the line and restart. Private sites stop opening; sites already on the internet stay.

## Ask Claude to set it up

For every way.

1. **More › Your websites** and tap your project (it says “Not set up”).
2. Press **Let Claude set it up**. A chat of the project opens with the request already written: “Set up
   publishing for my website with publicar_web.”
3. Before sending it, add where you want it: “private”, or the details of your Cloudflare, server or folder
   (below). Send it. **Never type the Cloudflare key in the chat.**

Claude saves which folder goes out and where. It does not publish or approve: only you do that.

## Private site

It opens in your Scroll Builder, at `/w/<project>/`, only if you have signed in.

1. The **Feed** shows “Your private site is ready”. Press **See it and create the link** (or go in through
   **Your websites**).
2. Check **What’s in it** and press **Create my link**.
3. Press **Open my website ↗**. **Copy** copies the link.

Afterwards:

- **You changed the site:** **Apply the changes**.
- **Go back:** **Go back to the one from …** (or **Go back to the previous one** / **Go back to yesterday's
  version**). To return, **Go back to the latest**. **See details** lists the versions, with **Go back to this
  one**.
- **Open it on your phone:** first switch on access from outside ([how](guide.md#away-from-your-desk)). If it
  says “Only on this computer” under the link, that link does not work on the phone.

**Limits:**

- With your computer off or asleep, it does not open.
- It loads nothing from outside: fonts, libraries and images must be in the folder.
- Forms do not work, nor anything the page requests while in use, and it remembers nothing between visits.
- A page that weighs more than 40 MB with everything in it does not open.
- The site runs isolated: it cannot read your session or your projects. Still, code inside it could send out
  what the site itself holds: do not put code you do not trust in it.

**Taking it down:** there is no button just for this. You can:

- Remove the project: **Settings → By project → Remove project → Yes, remove**. The link stops opening
  (“Nothing here”) and your folder, chats and tasks are not deleted. **Restore** brings it back.
- Or, to keep the project, leave a blank page in the site and press **Apply the changes** (earlier versions
  stay saved on your computer).

## On your Cloudflare

> **Not tried against a real account.** The screens and the steps were tried with a stand-in that imitates
> Cloudflare. Sending to a real account has not been checked, neither on Pages nor on Workers. Make your first
> try with a site you do not care about.

**Before:**

- The **Pages** project or the **Worker** must already exist: the app creates none
  ([how to create a Pages one](https://developers.cloudflare.com/pages/get-started/direct-upload/)). On Pages,
  its production branch must be called `main`. A Worker must be only a website, with no code; if it has code or
  does not exist, nothing goes out.
- [Node.js](https://nodejs.org) must be on the computer. The first time, the app downloads Cloudflare's tool
  (`wrangler`) from npm.
- Tell Claude: whether it is Pages or a Worker, the project name, your
  [account ID](https://developers.cloudflare.com/fundamentals/account/find-account-and-zone-ids/) (32 letters
  and numbers; it is not the key) and your site's address.

**The first time** (in **Your websites**, or with **Review and publish** from the Feed):

1. **Connect your Cloudflare** appears. Press **Open ↗** and create a custom token in Cloudflare (the app calls it a “key”: it is
   the same thing).
2. Give it **only** the permission the screen says, limited to your account:

   | Your site is on | Permission |
   |---|---|
   | Pages | **Account · Cloudflare Pages · Edit** |
   | Workers | **Account · Workers Scripts · Edit** |

3. Paste it in the app (not in the chat) and press **Save the key**.
4. Check **Where to** and **What goes out**, and press **Approve and publish**.

**If it says “Cloudflare didn't accept the key”:** **Change the key**. If you already had a published version,
that button is not shown: go to **See details → Key → Change** and then **Try again**. If you move a site from
Pages to Workers (or back), change the key too: the permission is different.

**The key:**

- It is saved on your computer, in `~/.config/bandeja/secretos/claves.json`, a file only your user can read.
  The app only shows you its last 4 characters. It is used to talk to Cloudflare and nothing else. The app
  stops Claude conversations from opening that folder, but it is not a wall: a program running on your computer
  could read it.
- **To remove it:** delete or revoke it **in Cloudflare** (on your tokens page): that way it stops working. The
  app has no button to delete it; so that it is not kept either, **See details → Key → Change**, type any word
  (for example `deleted`) and **Save the key**. Removing the project does not delete it.

## Your server or a folder

Tell Claude:

- **A folder on this computer:** the path your web server already shows and the site's address.
- **Server:** also how you get into it (`user@server.example.com`). It must be Linux and let you in over SSH
  without typing a password.

The path **cannot be an existing folder with files**: the app does not replace what it did not put there. It
creates a link there and keeps the versions next to it, in `<path>.versiones`.

Then: **Review and publish** in the Feed → check **Where to** and **What goes out** → **Approve and publish**.

Tried: the folder, on a Linux computer. The server, only with a stand-in for SSH: **not tried against a real
server**.

## Publish, go back and take down (on the internet)

- **Publish changes:** **Publish the changes**. “Published” appears once the address answers with the new
  version. The app builds nothing: if a program generates your site, ask Claude to generate it first.
- **It asks you again** (“Look at it again”) if the destination or the folder changes, or a new file type or
  something that looks like personal data appears.
- **Go back:** **Go back to the previous one**, **Go back to the one from …** or **See details → Go back to
  this one**. The last 5 versions are kept, and you can only go back to those sent to the same destination.
- **Withdraw approval** (**See details → Withdraw**) makes the app ask you again before publishing. **It does
  not take the site off the internet.**
- **Taking a site off the internet:** delete the project or the Worker in Cloudflare, or the files on your
  server. The app does not do it. Publishing a “closed” page on top changes what is shown, but Cloudflare and
  the server may keep the earlier versions. What has already been seen or copied cannot be taken back.

## What leaves your computer

| Way | What goes | Where |
|---|---|---|
| Private site | The site, only when you open it from another device | To that device, through the access you switched on (with a Cloudflare tunnel, it goes through Cloudflare) |
| Cloudflare | The published folder and your key | To Cloudflare. `wrangler` is downloaded from npm and may send Cloudflare its own usage statistics |
| Server | The published folder | To your server |
| Folder | The app sends nothing; your web server shows it | To whoever visits the site |

- On the internet, **anyone can see everything in the folder**. The app adds a file,
  `version-publicada.txt`, to know which version is answering.
- Not sent: hidden files (except `.well-known`), `.git` or `node_modules`. A `.env`, a key file, a database or
  server code **stop the publication** (“Can't publish”). So do more than 2000 files or 100 MB.
- If it sees email addresses, phone numbers, Spanish ID numbers or bank accounts, it shows them to you first.
  **It is a help, not a guarantee:** it does not look inside images, PDFs or compressed files. Check what you
  are about to publish yourself; if it holds other people's data, you are responsible for it.
- While setting the site up, Claude works with the project files as in any chat ([privacy](privacy.md)).
- Copies of the versions stay on your computer, in `~/.local/share/bandeja/publicaciones/`.

## What has been tried

Walked through on 2 January 2027 on a separate install, with made-up data, on Linux and in a phone-sized
browser:

| What | How |
|---|---|
| Switching it on, private site, folder, going back, new file type warning, `.env` block, withdrawing approval, removing and restoring the project | Tried |
| Server over SSH, Cloudflare Pages and Workers | Only with stand-ins: **not tried against a real server or account** |
| Claude setting the site up from the chat | The button opens the request; the setup was simulated without using Claude |
| macOS and a real phone | Not in this walk-through |
