# Sign in with your account

[← README](../README.md) · [Español](cuentas.md)

A Scroll Builder belongs to one person and lives on their computer. The account lets you **get into yours from any
device** (with Google, GitHub or a code by email, only the methods the service has turned on) and see your computers
and setup preferences, whether or not you have a computer linked.

Sign-in points **by default to the official service on the Scroll Builder domain**, `https://app.scrollbuilder.dev`. To
change it or turn it off, write `cuentas_url` **at the top of `config.toml`, above the first line starting with `[`**
(if you put it at the end, under `[proyectos...]`, startup rejects it) and **restart Scroll Builder**
(`systemctl --user restart bandeja` on Linux; on a Mac, `launchctl kickstart -k gui/$(id -u)/com.bandeja.serve`):

```toml
cuentas_url = "https://accounts.my-domain.example"  # or "" to use no accounts
```

A custom address has the form `https://domain` (no port, path or trailing `/`), except `http://127.0.0.1:port` for
local tests. If your `config.toml` already had `cuentas_url` (even `""`), it is kept when you update. If your account
uses the service's built-in access (`PROXY_CORREO`), the service sends you to its administration address when you try
to link.

**While the computer is not linked, the app does not contact the service on its own or in the background.** Before
linking it only answers the Settings screen locally. When you press “Link this computer” one request goes out to open
the permission screen (it carries this computer's name and address, and your IP as in any connection). **After
linking**, the app also checks in the background, at most once an hour (or once a day if the service does not offer
that access), whether the web access is near its usage limit; it sends no projects or conversations in that check.

You can also create the account from your phone, at [scrollbuilder.dev](https://scrollbuilder.dev): you go into
`app.scrollbuilder.dev`, which is the empty app asking you to connect a computer until one is linked.

## Link your computer
1. Settings → **Account** → “Link this computer” and sign in with your account.
2. If your accounts service opens tunnels, that is it: within a minute you will see your “From outside” address. No need for
   Tailscale or any setup (Scroll Builder downloads `cloudflared` if it is missing). If not, turn on an access in
   Settings → Access.
3. On your phone, open your Scroll Builder's address and press “Sign in with my account”, or open the service's list of computers.

On a **new device** your account is enough. Whoever gets in here uses your computer, so protect your email, Google or
GitHub with two-step verification. If you also want the Scroll Builder password to be asked for, just once per device,
turn it on in Settings → Account (if you linked when it came turned on, it stays as it was, even if you remove the computer and link it again).

Signing out forgets the device and takes you to sign out of your account in that browser too (do it if the computer is not yours), and changing the password forgets all of them. The username and password always keep working.

## What leaves your computer
From a computer, when you link: its name, its address and when it is linked and last used (pressing “Link”, before you
give permission, opens an attempt that expires after 10 minutes). From the browser, when you create the account: your
email, when you created it and last used it and, depending on the sign-in method that is on (Google, GitHub if enabled,
or a code by email if enabled), the identifier that provider gives. If you prepare data on your phone, the service
keeps the install package (username, language and AI preference; projects and sentence only in old links) for 30 days,
and your AI provider and document manager preferences as account preferences until you change them, delete the account
or leave it unused for 24 months. **Never** API keys, tokens, passwords, the content of your projects, your
conversations, files or your Claude sign-in. With the automatic tunnel, also, the traffic between your phone and your
computer goes through Cloudflare, which decrypts it to deliver it. “Remove from my account” deletes the computer from
the service, and on the service's website you can delete the whole account.

Removing a computer stops sign-in with the account, but does not close open sessions (they last up to 30 days). To
close them all, change the password with `scrollbuilder usuario <name>` and restart Scroll Builder.

## Several people
Each person, their own Scroll Builder, their own Claude subscription and their own account. Two accounts do not share a Scroll Builder: whoever gets in
can run commands on the computer, and Anthropic's terms do not allow lending your Claude sign-in.
